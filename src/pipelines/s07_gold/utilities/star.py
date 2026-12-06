"""Star schema logic of s07: dimensions with inferred and Unknown members, and the order line facts.

Kept out of the pipeline files so it runs, unchanged, in unit tests on local Spark.

Late-arriving dimensions: an order can reference an outlet the ERP has not sent yet (s05 gets it a
day later). The outlet dimension then carries an *inferred member* for it (attributes "Unknown",
`is_inferred`), keyed exactly like the outlet's first real version will be: hash(outlet_id,
1900-01-01). When the outlet arrives, the materialized view recomputes and the real version takes
over that key, so the fact rows already pointing at it need no update. Facts whose business key
is NULL or matches no version point at the *Unknown member* (key -1).
"""

from __future__ import annotations

from collections.abc import Mapping

from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F
from pyspark.sql.types import StringType

from utilities.keys import UNKNOWN_KEY, hash_key

# Validity bounds of SCD type 2 versions. The first version of every outlet is valid from EARLIEST,
# not from its first recorded change, so facts dated before that change (history loaded later than
# the orders) still find a version. Strings, read as timestamps in the session time zone.
EARLIEST = "1900-01-01 00:00:00"
OPEN_END = "9999-12-31 00:00:00"
UNKNOWN = "Unknown"

OUTLET_ATTRIBUTES = ("outlet_name", "channel", "country_code", "customer_id")
PRODUCT_ATTRIBUTES = ("product_name", "brand", "category", "pack", "pack_volume_l", "abv_percent")


def timestamp(text: str) -> Column:
    return F.lit(text).cast("timestamp")


def _with_members(
    dimension: DataFrame, referenced: DataFrame, id_column: str, defaults: Mapping[str, Column]
) -> DataFrame:
    """`dimension` plus one inferred member per id that `referenced` has and it lacks, plus the Unknown member.

    Member rows take `defaults` where given, "Unknown" for other text attributes and NULL otherwise.
    """
    missing = (
        referenced.select(id_column)
        .where(F.col(id_column).isNotNull())
        .distinct()
        .join(dimension.select(id_column).distinct(), id_column, "left_anti")
    )
    id_type = dimension.schema[id_column].dataType
    unknown = dimension.sparkSession.range(1).select(F.lit(None).cast(id_type).alias(id_column))

    def value(field) -> Column:
        if field.name == id_column:
            column = F.col(id_column)
        elif field.name in defaults:
            column = defaults[field.name]
        elif isinstance(field.dataType, StringType):
            column = F.lit(UNKNOWN)
        else:
            column = F.lit(None)
        return column.cast(field.dataType).alias(field.name)

    members = missing.unionByName(unknown).select(*[value(field) for field in dimension.schema])
    return dimension.unionByName(members)


def dim_outlet(history: DataFrame, order_lines: DataFrame) -> DataFrame:
    """One row per outlet version (SCD type 2 from s05_outlets_history), keyed by hash(outlet_id, valid_from)."""
    first = F.row_number().over(Window.partitionBy("outlet_id").orderBy("__START_AT")) == 1
    versions = history.select(
        "outlet_id",
        *OUTLET_ATTRIBUTES,
        F.when(first, timestamp(EARLIEST)).otherwise(F.col("__START_AT")).alias("valid_from"),
        F.coalesce(F.col("__END_AT"), timestamp(OPEN_END)).alias("valid_to"),
        F.col("__END_AT").isNull().alias("is_current"),
        F.lit(False).alias("is_inferred"),
    )
    defaults = {
        "valid_from": timestamp(EARLIEST),
        "valid_to": timestamp(OPEN_END),
        "is_current": F.lit(True),
        "is_inferred": F.lit(True),
    }
    rows = _with_members(versions, order_lines, "outlet_id", defaults)
    key = F.when(F.col("outlet_id").isNull(), F.lit(UNKNOWN_KEY).cast("bigint")).otherwise(
        hash_key("outlet_id", "valid_from")
    )
    return rows.select(key.alias("outlet_key"), *rows.columns)


def dim_product(history: DataFrame, order_lines: DataFrame) -> DataFrame:
    """One row per SKU with its latest attributes (type 1 over s05_products_history), keyed by hash(sku).

    Delisted SKUs stay (`is_active` false): facts still reference them. As-of questions about
    product attributes read the history table in silver.
    """
    latest = F.row_number().over(Window.partitionBy("sku").orderBy(F.col("__START_AT").desc()))
    products = (
        history.withColumn("_latest", latest)
        .where(F.col("_latest") == 1)
        .select(
            "sku",
            *PRODUCT_ATTRIBUTES,
            F.col("__END_AT").isNull().alias("is_active"),
            F.lit(False).alias("is_inferred"),
        )
    )
    rows = _with_members(products, order_lines, "sku", {"is_active": F.lit(True), "is_inferred": F.lit(True)})
    return rows.select(hash_key("sku").alias("product_key"), *rows.columns)


def order_line_facts(order_lines: DataFrame, dim_outlet: DataFrame, dim_product: DataFrame) -> DataFrame:
    """Order lines with dimension keys: the outlet version valid at the start of the order day.

    Order lines carry a date, not a time, so an outlet change during the day applies from the next day.
    """
    lines = order_lines.alias("l")
    outlets = dim_outlet.where(F.col("outlet_id").isNotNull()).alias("o")
    products = dim_product.where(F.col("sku").isNotNull()).alias("p")
    day_start = F.col("l.order_date").cast("timestamp")
    unknown = F.lit(UNKNOWN_KEY).cast("bigint")
    joined = lines.join(
        outlets,
        (F.col("l.outlet_id") == F.col("o.outlet_id"))
        & (day_start >= F.col("o.valid_from"))
        & (day_start < F.col("o.valid_to")),
        "left",
    ).join(products, F.col("l.sku") == F.col("p.sku"), "left")
    return joined.select(
        "l.order_id",
        "l.line_number",
        F.date_format("l.order_date", "yyyyMMdd").cast("int").alias("date_key"),
        F.coalesce(F.col("o.outlet_key"), unknown).alias("outlet_key"),
        F.coalesce(F.col("p.product_key"), unknown).alias("product_key"),
        "l.order_date",
        "l.quantity_cases",
        # Hectolitres: the volume measure of the beverage industry (cases x litres per case / 100).
        F.round(F.col("l.quantity_cases") * F.col("p.pack_volume_l") / 100, 6).alias("volume_hl"),
        "l.net_amount",
        "l.currency",
        "l.promotion_code",
        "l.modified_at",
    )

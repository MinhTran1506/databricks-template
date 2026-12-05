"""Silver: orders cleansed and conformed, one row per order_id.

AUTO CDC keeps the latest version of each key from the append-only bronze stream (SCD type 1).
Versions are ordered by the source's own `updated_at` (then by the landing file's
modification time), never by load time: a late or replayed older file cannot overwrite a newer
version. Rows whose `updated_at` is NULL are dropped (they cannot be ordered).
"""

from pyspark import pipelines as dp
from pyspark.sql import functions as F

from orders_lib.transformations import standardize_columns

KEY_COLUMN = spark.conf.get("key_column")  # noqa: F821
BRONZE_SCHEMA = spark.conf.get("bronze_schema")  # noqa: F821
SEQUENCE_COLUMN = spark.conf.get("sequence_column")  # noqa: F821


@dp.temporary_view(name="orders_changes")
def changes():
    """Bronze rows with standardized columns: the input of the AUTO CDC flow."""
    rows = standardize_columns(spark.readStream.table(f"{BRONZE_SCHEMA}.orders"))  # noqa: F821
    return rows.where(F.col(SEQUENCE_COLUMN).isNotNull())


dp.create_streaming_table(
    name="orders",
    comment="orders: latest version per order_id, cleansed (silver).",
    expect_all_or_drop={"has_key": f"{KEY_COLUMN} IS NOT NULL"},
    # Automatic liquid clustering: Databricks picks and adapts the clustering keys to the queries.
    cluster_by_auto=True,
)

dp.create_auto_cdc_flow(
    target="orders",
    source="orders_changes",
    keys=[KEY_COLUMN],
    sequence_by=F.struct(SEQUENCE_COLUMN, "_source_file_modified_at"),
    stored_as_scd_type=1,
)

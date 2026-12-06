"""Typed orders from the raw API records kept in bronze.

Bronze stores each API record as delivered (one JSON string, `record`), so a field the API adds is
never lost and silver can be rebuilt from bronze after a parsing change (full refresh of the silver
table only). Silver reads the fields it knows: unknown fields stay in `record`, malformed JSON
gives a row without a key, which the silver feed drops and counts (expectation `has_order_id`).
"""

from __future__ import annotations

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F

# The API's order resource. Timestamps are ISO-8601 with an offset; from_json converts them to
# instants (stored as TIMESTAMP, shown in the session time zone).
ORDER_FIELDS = (
    "id STRING, outlet_id STRING, status STRING, currency STRING, total_amount DECIMAL(12,2), "
    "created_at TIMESTAMP, updated_at TIMESTAMP"
)


def _text(column: Column) -> Column:
    return F.nullif(F.trim(column), F.lit(""))


def parse_orders(bronze: DataFrame) -> DataFrame:
    """One typed row per record: business columns first, then every bronze column (raw record, audit)."""
    order = F.from_json(F.col("record"), ORDER_FIELDS)
    return bronze.select(
        _text(order["id"]).alias("order_id"),
        _text(order["outlet_id"]).alias("outlet_id"),
        F.lower(_text(order["status"])).alias("status"),
        F.upper(_text(order["currency"])).alias("currency"),
        order["total_amount"].alias("total_amount"),
        order["created_at"].alias("created_at"),
        order["updated_at"].alias("updated_at"),
        *bronze.columns,
    )

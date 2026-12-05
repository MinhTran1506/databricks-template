"""Business logic of sales.orders: pure functions from DataFrame to DataFrame.

Why a separate module: pipeline files (src/pipeline/transformations) only declare tables and wire
inputs to outputs. Everything that can be wrong about the data lives here, where tests/ can run it
on a laptop with local Spark and a handful of rows. Keep these functions free of I/O, spark.conf
and pipeline decorators.
"""

from __future__ import annotations

import re

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F
from pyspark.sql.types import StringType

_NON_ALNUM = re.compile(r"[^0-9a-zA-Z]+")
# Word boundaries: lower/digit -> upper (orderDate), and the end of an acronym (HTTPStatus -> HTTP_Status).
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def snake_case(name: str) -> str:
    """`OrderID` -> `order_id`, `Order Date` -> `order_date`; a leading underscore is kept (_metadata columns)."""
    prefix = "_" if name.startswith("_") else ""
    words = _NON_ALNUM.sub("_", _CAMEL.sub("_", name)).strip("_")
    return prefix + words.lower()


def standardize_columns(df: DataFrame) -> DataFrame:
    """Snake_case column names and trimmed strings, with empty strings as NULL.

    Sources disagree on naming and padding; doing this once in silver means every consumer gets the
    same column names and `WHERE col IS NULL` means the same thing everywhere.
    """
    renamed = df.toDF(*[snake_case(c) for c in df.columns])
    return renamed.select(
        *[
            _blank_to_null(F.col(f.name)).alias(f.name) if isinstance(f.dataType, StringType) else F.col(f.name)
            for f in renamed.schema.fields
        ]
    )


def _blank_to_null(column: Column) -> Column:
    trimmed = F.trim(column)
    return F.when(trimmed == "", None).otherwise(trimmed)


def daily_counts(df: DataFrame, date_column: str, key_column: str) -> DataFrame:
    """Records and distinct keys per day of `date_column` (the gold table and the dashboard trend).

    Rows without a date are counted under day NULL instead of being dropped, so totals still match
    silver.
    """
    return df.groupBy(F.to_date(F.col(date_column)).alias("day")).agg(
        F.count(F.lit(1)).alias("records"), F.countDistinct(key_column).alias("distinct_keys")
    )

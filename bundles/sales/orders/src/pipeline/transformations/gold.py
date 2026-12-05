"""Gold: daily orders figures for reporting (and the product dashboard).

Replace or extend with the product's business measures; keep the logic in orders_lib so it is
unit-tested.
"""

from pyspark import pipelines as dp

from orders_lib.transformations import daily_counts

GOLD_SCHEMA = spark.conf.get("gold_schema")  # noqa: F821
KEY_COLUMN = spark.conf.get("key_column")  # noqa: F821
DATE_COLUMN = spark.conf.get("date_column")  # noqa: F821


@dp.materialized_view(
    name=f"{GOLD_SCHEMA}.orders_by_day",
    comment="orders records and distinct order_id values per day of order_date (gold).",
)
def gold():
    return daily_counts(spark.read.table("orders"), DATE_COLUMN, KEY_COLUMN)  # noqa: F821

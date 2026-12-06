"""Gold: product dimension, one row per SKU with its latest attributes, plus inferred and Unknown members.

Type 1 over the s05 snapshot history: reports group by today's brand and category. Delisted SKUs
stay with `is_active = false` because facts reference them.
"""

from pyspark import pipelines as dp
from utilities.star import dim_product as build_dim_product

from dataplatform.common.config import setting

SILVER = setting(spark, "silver_schema")


@dp.materialized_view(
    name="dim_product",
    comment="Products (SKUs) with their latest attributes: brand, category, pack, litres per case; key -1 = Unknown.",
    cluster_by_auto=True,
)
def dim_product():
    return build_dim_product(
        spark.read.table(f"{SILVER}.s05_products_history"), spark.read.table(f"{SILVER}.s06_order_lines")
    )

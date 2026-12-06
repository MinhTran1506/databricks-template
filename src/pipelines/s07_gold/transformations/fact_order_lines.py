"""Gold: order line facts with surrogate keys to dim_date, dim_outlet (version valid on the order date)
and dim_product, plus the volume in hectolitres.

Every fact row has a key in every dimension (inferred or Unknown member at worst), so inner joins
and Power BI relationships never lose rows.
"""

from pyspark import pipelines as dp
from utilities.star import order_line_facts

from dataplatform.common.config import setting

SILVER = setting(spark, "silver_schema")


@dp.materialized_view(
    name="fact_order_lines",
    comment="Order lines (one row per order_id, line_number) with date_key, outlet_key, product_key, cases, hl and net amount.",
    cluster_by_auto=True,
)
def fact_order_lines():
    return order_line_facts(
        spark.read.table(f"{SILVER}.s06_order_lines"), spark.read.table("dim_outlet"), spark.read.table("dim_product")
    )

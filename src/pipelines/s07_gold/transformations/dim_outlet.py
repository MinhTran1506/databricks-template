"""Gold: outlet dimension, one row per outlet version (SCD type 2), plus inferred and Unknown members.

Built from the s05 history table; see utilities/star.py for the validity rules and why an inferred
member keeps its key when the real outlet arrives. A materialized view: it recomputes (incrementally
where it can) when silver changes, and nothing else writes to it.
"""

from pyspark import pipelines as dp
from utilities.star import dim_outlet as build_dim_outlet

from dataplatform.common.config import setting

SILVER = setting(spark, "silver_schema")


@dp.materialized_view(
    name="dim_outlet",
    comment="Outlets (points of sale), one row per version: valid_from/valid_to, is_current, is_inferred; key -1 = Unknown.",
    cluster_by_auto=True,
)
def dim_outlet():
    return build_dim_outlet(
        spark.read.table(f"{SILVER}.s05_outlets_history"), spark.read.table(f"{SILVER}.s06_order_lines")
    )

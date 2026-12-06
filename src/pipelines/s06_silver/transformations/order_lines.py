"""Silver: order lines, one row per (order_id, line_number), validated by the `orders` rule set.

- Expectations come from src/config/quality/orders.yml: warn rules count, drop rules remove the row,
  the fail rule stops the update (an implausible order date means a broken extract).
- Rows the drop and fail rules reject also go to `s06_order_lines_quarantine` with the names of the
  rules they broke, so someone can fix them at the source; the same rule set decides both sides.
- AUTO CDC (SCD type 1) deduplicates and applies corrections: a line sent again with a later
  `modified_at` replaces the earlier version; the landing file's time breaks ties. A plain streaming
  table would append the correction as a second row.
"""

from pyspark import pipelines as dp
from pyspark.sql import functions as F

from dataplatform.common.config import setting
from dataplatform.quality import quarantine
from dataplatform.quality.rules import load_rule_set, streaming_table_expectations

ORDERS = load_rule_set(f"{setting(spark, 'config_root').rstrip('/')}/quality/orders.yml")


@dp.table(
    name="s06_order_lines_quarantine",
    comment="Order lines rejected by the orders rule set, with _failed_rules and _quarantined_at.",
    cluster_by_auto=True,
)
def s06_order_lines_quarantine():
    _, rejected = quarantine.split(spark.readStream.table("s06_order_lines_typed"), ORDERS)
    return rejected


dp.create_streaming_table(
    name="s06_order_lines",
    comment="Order lines (silver): latest version per order_id and line_number, rule set `orders` applied.",
    cluster_by_auto=True,
    # Row tracking lets the gold materialized views (s07) refresh incrementally from this table
    # instead of recomputing from scratch.
    table_properties={"delta.enableRowTracking": "true"},
    **streaming_table_expectations(ORDERS),
)
dp.create_auto_cdc_flow(
    name="s06_order_lines_cdc",
    target="s06_order_lines",
    source="s06_order_lines_typed",
    keys=["order_id", "line_number"],
    sequence_by=F.struct("modified_at", "_source_file_modified_at"),
    # Auto Loader's rescued values stay in bronze and in the quarantine for diagnosis.
    except_column_list=["_rescued_data"],
    stored_as_scd_type=1,
)

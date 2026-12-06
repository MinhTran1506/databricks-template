"""Silver: product history (SCD type 2) from daily full snapshots of the product master.

The master-data system has no change feed, only a complete export per day. AUTO CDC FROM SNAPSHOT
compares each export with the previous one by `sku`: a new SKU opens a version, a changed attribute
closes the old version and opens a new one, and a SKU missing from the export (delisted) has its
current version closed. See utilities/snapshots.py for how exports are replayed.

`__START_AT` / `__END_AT` hold snapshot versions (yyyymmdd integers), not timestamps.

Alternative: when the export lands as a table (for example a federated or Lakeflow Connect copy),
pass its name as `source` instead of the function; the flow then diffs the table's current content
on every update.
"""

from pyspark import pipelines as dp
from utilities.snapshots import available_snapshots, next_snapshot, read_snapshot, version_of

from dataplatform.common.audit import AUDIT_COLUMNS
from dataplatform.ingestion.autoloader import landing_path

SNAPSHOTS = landing_path(spark, "s05/product_snapshots")


def next_product_snapshot(latest_version: int | None):
    """Called by the flow until it returns None: the next unprocessed export and its version."""
    day = next_snapshot(available_snapshots(spark, SNAPSHOTS), latest_version)
    return None if day is None else (read_snapshot(spark, SNAPSHOTS, day), version_of(day))


dp.create_streaming_table(
    name="s05_products_history",
    comment="Products, every version per sku from daily master-data snapshots (SCD type 2, versions yyyymmdd).",
    cluster_by_auto=True,
)
dp.create_auto_cdc_from_snapshot_flow(
    target="s05_products_history",
    source=next_product_snapshot,
    keys=["sku"],
    stored_as_scd_type=2,
    # Audit columns differ in every export; they are updated in place and never open a version.
    track_history_except_column_list=list(AUDIT_COLUMNS),
)

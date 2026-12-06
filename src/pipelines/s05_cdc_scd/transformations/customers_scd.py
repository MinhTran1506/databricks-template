"""Silver: customers from their change feed, as latest state (SCD type 1) and as history (SCD type 2).

Both tables are AUTO CDC flows reading the same feed, the declarative replacement for a hand-written
MERGE (src/jobs/merge_upsert.py shows that alternative for targets a pipeline cannot own):
- changes are applied in (changed_at, change_seq) order whatever order the files arrive in; a change
  older than the one already applied is ignored (type 1) or slotted into history (type 2);
- `op = 'D'` deletes the customer (type 1) or closes its current version (type 2). AUTO CDC keeps a
  tombstone for deleted keys, so a late update older than the delete cannot bring the row back;
- reprocessing the same files (full refresh, replayed landing folder) gives the same result.

Type 2 rows carry `__START_AT` / `__END_AT` with the type of `sequence_by`: here a struct
(changed_at, change_seq), so queries read `__START_AT.changed_at`. Sequence by `changed_at` alone
when the source has no ties (outlets_scd.sql), which keeps them plain timestamps.
"""

from pyspark import pipelines as dp
from pyspark.sql import functions as F

from dataplatform.common.audit import AUDIT_COLUMNS
from dataplatform.common.config import setting

BRONZE_TABLE = f"{setting(spark, 'bronze_schema')}.s05_customer_changes"
SEQUENCE = F.struct("changed_at", "change_seq")
IS_DELETE = F.expr("op = 'D'")
# Not customer attributes: the change type and what Auto Loader could not parse (kept in bronze).
NOT_COPIED = ["op", "_rescued_data"]


@dp.temporary_view(name="s05_customer_cdc_feed", comment="Customer changes AUTO CDC can apply: keyed and ordered.")
def s05_customer_cdc_feed():
    # AUTO CDC rejects NULL keys and sequence values; bronze counts the skipped rows (expectations).
    return spark.readStream.table(BRONZE_TABLE).where("customer_id IS NOT NULL AND changed_at IS NOT NULL")


dp.create_streaming_table(
    name="s05_customers_current",
    comment="Sold-to customers, latest version per customer_id (SCD type 1); deleted customers removed.",
    cluster_by_auto=True,
)
dp.create_auto_cdc_flow(
    name="s05_customers_current_cdc",
    target="s05_customers_current",
    source="s05_customer_cdc_feed",
    keys=["customer_id"],
    sequence_by=SEQUENCE,
    apply_as_deletes=IS_DELETE,
    except_column_list=NOT_COPIED,
    stored_as_scd_type=1,
)

dp.create_streaming_table(
    name="s05_customers_history",
    comment="Sold-to customers, every version per customer_id (SCD type 2, __START_AT/__END_AT).",
    cluster_by_auto=True,
)
dp.create_auto_cdc_flow(
    name="s05_customers_history_cdc",
    target="s05_customers_history",
    source="s05_customer_cdc_feed",
    keys=["customer_id"],
    sequence_by=SEQUENCE,
    apply_as_deletes=IS_DELETE,
    except_column_list=NOT_COPIED,
    stored_as_scd_type=2,
    # A reload or a new change time with the same attribute values updates the current version in
    # place instead of opening a new one.
    track_history_except_column_list=[*AUDIT_COLUMNS, "changed_at", "change_seq"],
)

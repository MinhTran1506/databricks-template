"""Bronze: sold-to customer changes exported by the ERP, one JSON line per insert, update or delete.

Each change carries `op` (I, U or D), `changed_at` (when the ERP committed it) and `change_seq`
(orders changes the ERP committed in the same second). Files can arrive late or out of order: the
AUTO CDC flows downstream order changes by (changed_at, change_seq), never by arrival.

Bronze keeps every row as received. The two expectations only count rows that silver cannot apply
(no key, or nothing to order them by); the CDC feed view skips those rows, and the counts reach the
event log and the data quality dashboard.
"""

from pyspark import pipelines as dp

from dataplatform.common.audit import add_audit_columns
from dataplatform.common.config import setting
from dataplatform.ingestion.autoloader import file_event_options, landing_path, read_stream

# Read at import, when the pipeline graph is built: a missing setting fails before any data moves.
BRONZE_SCHEMA = setting(spark, "bronze_schema")
SOURCE = landing_path(spark, "s05/customer_changes")
FILE_OPTIONS = file_event_options(spark)


@dp.table(
    name=f"{BRONZE_SCHEMA}.s05_customer_changes",
    comment="Customer change events from the ERP (op I/U/D, changed_at, change_seq) as received, plus audit columns.",
    cluster_by_auto=True,
)
@dp.expect_all({"has_customer_id": "customer_id IS NOT NULL", "has_change_time": "changed_at IS NOT NULL"})
def s05_customer_changes():
    files = read_stream(
        spark,
        SOURCE,
        "json",
        schema_hints=(
            "customer_id STRING, customer_name STRING, segment STRING, country_code STRING, "
            "credit_limit DECIMAL(12,2), op STRING, changed_at TIMESTAMP, change_seq INT"
        ),
        options=FILE_OPTIONS,
        schema_evolution_mode="rescue",
    )
    return add_audit_columns(files, "erp", from_files=True)

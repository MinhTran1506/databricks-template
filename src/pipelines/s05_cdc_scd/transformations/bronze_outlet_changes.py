"""Bronze: outlet (ship-to, point of sale) changes exported by the ERP, one JSON line per change.

Same contract as the customer feed (`op`, `changed_at`) without a tie-breaker: the ERP writes at
most one change per outlet per second. Declared in Python so every bronze table gets its audit
columns from the one library helper; the SCD type 2 flow that reads it is SQL (outlets_scd.sql), to
show that one pipeline can mix both languages.
"""

from pyspark import pipelines as dp

from dataplatform.common.audit import add_audit_columns
from dataplatform.common.config import setting
from dataplatform.ingestion.autoloader import file_event_options, landing_path, read_stream

# Read at import, when the pipeline graph is built: a missing setting fails before any data moves.
BRONZE_SCHEMA = setting(spark, "bronze_schema")
SOURCE = landing_path(spark, "s05/outlet_changes")
FILE_OPTIONS = file_event_options(spark)


@dp.table(
    name=f"{BRONZE_SCHEMA}.s05_outlet_changes",
    comment="Outlet change events from the ERP (op I/U/D, changed_at) as received, plus audit columns.",
    cluster_by_auto=True,
)
@dp.expect_all({"has_outlet_id": "outlet_id IS NOT NULL", "has_change_time": "changed_at IS NOT NULL"})
def s05_outlet_changes():
    files = read_stream(
        spark,
        SOURCE,
        "json",
        schema_hints=(
            "outlet_id STRING, outlet_name STRING, channel STRING, country_code STRING, "
            "customer_id STRING, op STRING, changed_at TIMESTAMP"
        ),
        options=FILE_OPTIONS,
        schema_evolution_mode="rescue",
    )
    return add_audit_columns(files, "erp", from_files=True)

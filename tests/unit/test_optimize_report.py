"""src/jobs/sql/optimize_report.sql: what predictive optimization did to each table of the catalog.

The report reads two sources that do not exist locally: the system table of predictive
optimization operations and the catalog's information_schema. The test swaps exactly those two
references for temporary views and runs the report's query (the part after `CREATE ... AS`) on the
local Spark session, so classification and sums are checked without a workspace.
"""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

REPORT = Path(__file__).resolve().parents[2] / "src" / "jobs" / "sql" / "optimize_report.sql"
HISTORY = "system.storage.predictive_optimization_operations_history"
TABLES = "IDENTIFIER(:catalog || '.information_schema.tables')"
TARGET = "CREATE OR REPLACE TABLE IDENTIFIER(:catalog || '.' || :ops_schema || '.table_maintenance_report')"
_OPERATION_IDS = itertools.count(1)


def _query(text: str) -> str:
    query = text[text.index("\nWITH ") :]
    assert query.count(HISTORY) == 1 and query.count(TABLES) == 1  # the swap below must not miss a source
    return query.replace(HISTORY, "po_history").replace(TABLES, "catalog_tables").rstrip().rstrip(";")


def _operation(table, operation_type, metrics, days_ago, dbu, *, status="SUCCESSFUL", catalog="test_reference"):
    """One history row: `table` is schema.table, `dbu` the estimated DBUs as text (exact decimal)."""
    schema, name = table.split(".")
    return (catalog, schema, name, operation_type, f"op-{next(_OPERATION_IDS)}", status, metrics, days_ago, dbu)


@pytest.fixture(scope="module")
def report(spark):
    spark.createDataFrame(
        [
            ("silver", "s06_order_lines", "STREAMING_TABLE"),
            ("gold", "fact_order_lines", "MATERIALIZED_VIEW"),
            ("ops", "backfill_log", "MANAGED"),
            ("gold", "old_table", "MANAGED"),
            ("bronze_files", "legacy_extract", "EXTERNAL"),
            ("gold", "sales_metrics", "VIEW"),
            ("information_schema", "tables", "VIEW"),
        ],
        "table_schema STRING, table_name STRING, table_type STRING",
    ).createOrReplaceTempView("catalog_tables")

    operations = spark.createDataFrame(
        [
            _operation("silver.s06_order_lines", "COMPACTION", {"amount_of_data_compacted_bytes": "1000"}, 2, "0.5"),
            _operation("silver.s06_order_lines", "CLUSTERING", {"amount_of_clustered_data_bytes": "2000"}, 2, "0.25"),
            _operation("silver.s06_order_lines", "VACUUM", {"amount_of_data_deleted_bytes": "400"}, 1, "0.125"),
            _operation("gold.fact_order_lines", "COMPACTION", {"amount_of_data_compacted_bytes": "300"}, 3, "0.1"),
            _operation("gold.fact_order_lines", "VACUUM", {}, 1, "0.05", status="FAILED: TRANSACTION_CONFLICT_ERROR"),
            _operation("gold.old_table", "COMPACTION", {"amount_of_data_compacted_bytes": "9999"}, 40, "1.0"),
            _operation(
                "silver.s06_order_lines",
                "COMPACTION",
                {"amount_of_data_compacted_bytes": "5555"},
                1,
                "1.0",
                catalog="another_catalog",
            ),
        ],
        "catalog_name STRING, schema_name STRING, table_name STRING, operation_type STRING, operation_id STRING,"
        " operation_status STRING, operation_metrics MAP<STRING, STRING>, days_ago INT, usage_quantity STRING",
    )
    operations.selectExpr(
        "* EXCEPT (days_ago, usage_quantity)",
        "current_timestamp() - make_dt_interval(days_ago) AS start_time",
        "current_timestamp() - make_dt_interval(days_ago) + INTERVAL 5 MINUTES AS end_time",
        "'ESTIMATED_DBU' AS usage_unit",
        "cast(usage_quantity AS DECIMAL(38, 18)) AS usage_quantity",
    ).createOrReplaceTempView("po_history")

    frame = spark.sql(_query(REPORT.read_text(encoding="utf-8")), args={"catalog": "test_reference"})
    rows = frame.selectExpr(
        "*",
        "last_compaction_at IS NOT NULL AS compacted",
        "last_clustering_at IS NOT NULL AS clustered",
        "last_vacuum_at IS NOT NULL AS vacuumed",
        "cast(estimated_dbu AS DOUBLE) AS dbu",
    ).collect()
    return {(r["schema_name"], r["table_name"]): r for r in rows}


def test_report_replaces_one_table_in_the_ops_schema():
    assert REPORT.read_text(encoding="utf-8").startswith("--")  # the header explains the statuses
    assert TARGET in REPORT.read_text(encoding="utf-8")


def test_views_are_left_out(report):
    assert set(report) == {
        ("silver", "s06_order_lines"),
        ("gold", "fact_order_lines"),
        ("ops", "backfill_log"),
        ("gold", "old_table"),
        ("bronze_files", "legacy_extract"),
    }


def test_maintained_table_sums_its_operations_in_this_catalog_only(report):
    row = report[("silver", "s06_order_lines")]
    assert row["status"] == "maintained"
    assert (row["operations"], row["failed_operations"], row["last_failure"]) == (3, 0, None)
    assert (row["compacted_bytes"], row["clustered_bytes"], row["vacuumed_bytes"]) == (1000, 2000, 400)
    assert row["dbu"] == pytest.approx(0.875)
    assert row["compacted"] and row["clustered"] and row["vacuumed"]


def test_a_failed_operation_is_reported_with_its_reason(report):
    row = report[("gold", "fact_order_lines")]
    assert row["status"] == "failed operations"
    assert (row["operations"], row["failed_operations"]) == (2, 1)
    assert row["last_failure"] == "FAILED: TRANSACTION_CONFLICT_ERROR"
    assert row["compacted"] and not row["vacuumed"]  # last_*_at counts successful operations only


def test_tables_without_operations_in_the_last_30_days(report):
    for key in (("ops", "backfill_log"), ("gold", "old_table")):
        row = report[key]
        assert row["status"] == "no maintenance yet"
        assert (row["operations"], row["compacted_bytes"], row["dbu"]) == (0, 0, 0.0)
        assert not row["compacted"]


def test_external_tables_are_not_eligible(report):
    assert report[("bronze_files", "legacy_extract")]["status"] == "not eligible"

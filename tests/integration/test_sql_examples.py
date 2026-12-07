"""SQL example checks of the integration suite: what `reference_sql_examples` wrote, and the failure paths.

The job runs the converted Synapse examples as SQL file tasks on the sample data
(bundles/reference/resources/sql_examples.job.yml). Its success already shows what the
documentation leaves open: a SQL file task runs a compound statement (05, 07) and EXECUTE
IMMEDIATE ... INTO a script variable (07). These checks read what each example wrote, and run the
failure paths of 05 and 07 through the Statement Execution API, statement by statement as the task
does: a job run cannot fail on purpose and pass.

Expected values come from migration/synapse/examples/sample_data.sql (the comments name each
row's case) and match the local results in tests/unit/test_synapse_examples.py.
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from pathlib import Path

import pytest

from warehouse import StatementFailed

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).resolve().parents[2] / "migration" / "synapse" / "examples"


@pytest.fixture(scope="module")
def schema(schemas):
    return schemas["sql_examples"]


@pytest.fixture(scope="module")
def run_example(warehouse, catalog, schema):
    """Run an example file as its SQL file task does, with catalog, schema and the extra parameters."""

    def run(example: str, **parameters: str) -> list[dict]:
        text = (EXAMPLES / example / "databricks.sql").read_text(encoding="utf-8")
        return warehouse.run_script(text, {"catalog": catalog, "schema": schema, **parameters}, schema=schema)

    return run


def test_01_ctas_builds_the_daily_fact_with_automatic_clustering(warehouse, schema):
    rows = warehouse.query(
        "SELECT order_date, outlet_id, product_id, qty, amount, order_lines FROM fact_sales_daily", schema=schema
    )
    assert sorted(tuple(r.values()) for r in rows) == [
        (dt.date(2025, 2, 1), 1, 10, 120, Decimal("360.00"), 1),
        (dt.date(2026, 1, 15), 1, 20, 24, Decimal("96.00"), 1),
        (dt.date(2026, 1, 15), 2, 10, 10, Decimal("30.00"), 2),  # orders 103 and 106: same day and product
        (dt.date(2026, 1, 16), 2, 30, 12, Decimal("100.00"), 1),
        (dt.date(2026, 1, 16), 4, 20, 1, Decimal("4.00"), 1),  # outlet 4 has no outlet row: still counted
    ]  # 05 replaced 2026-01-15 afterwards with the same rows
    # CLUSTER BY AUTO shows as clusterByAuto=true in the table metadata (docs: automatic liquid clustering).
    described = [
        " ".join(str(v) for v in r.values())
        for r in warehouse.query("DESCRIBE TABLE EXTENDED fact_sales_daily", schema=schema)
    ]
    assert any(re.search(r"clusterByAuto\W+true", line, re.IGNORECASE) for line in described), described


def test_04_merge_updates_inserts_and_deletes_in_one_statement(warehouse, schema):
    rows = warehouse.query(
        "SELECT outlet_id, outlet_name, region, city, updated_at = TIMESTAMP'2026-01-15 06:00:00' AS kept "
        "FROM dim_outlet ORDER BY outlet_id",
        schema=schema,
    )
    assert [tuple(r.values()) for r in rows] == [
        (1, "Corner Shop  ", "North", "Leeds", True),  # unchanged: the MERGE leaves updated_at alone
        (2, "Metro Market", "South", "", False),  # NULL -> '': IS DISTINCT FROM sees it
        (5, "Harbour Club", "West", "Hull", False),  # new in the extract: inserted
    ]  # outlet 3 left the extract: deleted (WHEN NOT MATCHED BY SOURCE)


def test_05_replaces_the_day_and_logs_the_load(warehouse, schema):
    rows = warehouse.query(
        "SELECT procedure_name, load_date, row_count, message FROM load_log WHERE status = 'succeeded'", schema=schema
    )
    # setup drops load_log, so the job's run is the only successful load: 2 rows for 2026-01-15.
    assert rows == [
        {"procedure_name": "load_daily_sales", "load_date": dt.date(2026, 1, 15), "row_count": 2, "message": None}
    ]


def test_05_an_empty_load_date_loads_yesterday(warehouse, schema, run_example):
    """A scheduled run passes no date (docs/how-to/migrate-synapse-procedure.md): the day before today."""
    run_example("05_stored_procedure", load_date="")
    (latest,) = warehouse.query(
        "SELECT load_date = date_sub(current_date(), 1) AS yesterday FROM load_log "
        "WHERE status = 'succeeded' ORDER BY logged_at DESC LIMIT 1",
        schema=schema,
    )
    assert latest["yesterday"] is True


def test_05_a_rejected_load_date_fails_and_is_logged_as_failed(warehouse, schema, run_example):
    count = "SELECT count(*) AS n FROM load_log WHERE status = 'failed' AND load_date IS NULL"
    before = warehouse.query(count, schema=schema)[0]["n"]
    with pytest.raises(StatementFailed, match="load_date must be a date before today"):
        run_example("05_stored_procedure", load_date="not-a-date")
    # The exit handler logged the failure (load_date NULL: not a date) before RESIGNAL failed the script.
    assert warehouse.query(count, schema=schema)[0]["n"] == before + 1
    (latest,) = warehouse.query(
        "SELECT message FROM load_log WHERE status = 'failed' ORDER BY logged_at DESC LIMIT 1", schema=schema
    )
    assert "load_date must be a date before today" in latest["message"]


def test_07_counts_the_rows_of_every_active_table(run_example):
    rows = run_example("07_loop_over_tables", load_date="2026-01-16")
    # orders 104 and 105; invoice 2 (118.00 > 100). products is inactive.
    assert sorted(tuple(r.values()) for r in rows) == [("invoices", 1), ("orders", 2)]


def test_07_fails_naming_the_tables_without_rows(run_example):
    with pytest.raises(StatementFailed, match="No rows for 2026-01-15 in: invoices") as raised:
        run_example("07_loop_over_tables", load_date="2026-01-15")
    assert "invoices, orders" not in raised.value.message  # orders has three rows that day


def test_08_hash_keys_and_the_unknown_member(warehouse, schema):
    rows = warehouse.query(
        "SELECT product_key = coalesce(xxhash64(product_id), -1) AS hashed, product_id, product_name "
        "FROM dim_product ORDER BY product_id NULLS FIRST",
        schema=schema,
    )
    assert [tuple(r.values()) for r in rows] == [
        (True, None, "Unknown"),  # key -1: facts without a product point to it
        (True, 10, "cola 330ml"),
        (True, 20, "Crisps Salted"),
        (True, 30, "Water 1l"),
        (True, 40, "Juice 1l"),  # never ordered: the dimension still has it
    ]


def test_08_a_rerun_inserts_nothing(warehouse, schema, run_example):
    """Append-only: MERGE inserts only the keys the dimension does not have."""
    run_example("08_identity_keys")
    assert warehouse.query("SELECT count(*) AS n FROM dim_product", schema=schema) == [{"n": 5}]

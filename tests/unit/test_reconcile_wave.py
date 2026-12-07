"""migration/reconciliation/src/reconcile_wave.py: per-table checks of a migration wave, and the report view.

Reads are injected (`read(name) -> DataFrame`), so the federated Synapse table and the migrated
table are local DataFrames here; the writes go through `RecordingSession` (MERGE needs Delta).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import jsonschema
import pytest
import yaml

import sql_script
from recording_session import RecordingSession

REPO_ROOT = Path(__file__).resolve().parents[2]
RECONCILIATION = REPO_ROOT / "migration" / "reconciliation"
WAVE_FILE = RECONCILIATION / "config" / "waves" / "wave_01_sales.yml"
WAVE_SCHEMA = REPO_ROOT / "src" / "config" / "schemas" / "reconciliation_wave.schema.json"
VIEW = RECONCILIATION / "src" / "sql" / "v_reconciliation_latest.sql"

SOURCE = "dev_synapse_dw.dbo.fact_order_line"
TARGET = "dev_sales.silver.order_lines"
CHECKED_AT = dt.datetime(2026, 12, 6, 6, 0, tzinfo=dt.UTC)

ORDER_LINES = {
    "name": "order_lines",
    "source": "dbo.fact_order_line",
    "target": "silver.order_lines",
    "column_mapping": {"order_dt": "order_date", "qty_cases": "quantity_cases", "net_amt": "net_amount"},
    "casts": {"order_date": "date", "net_amount": "decimal(18,2)"},
    "filter": "order_date >= '2026-01-01'",
    "keys": ["order_id", "line_no"],
    "group_by": ["order_date"],
    "measures": ["quantity_cases", "net_amount"],
    "checks": ["counts", "aggregates", "column_hashes", "rows"],
}
# Synapse names and types: datetime arrives as text here, amounts as DOUBLE.
SOURCE_SCHEMA = "order_id int, line_no int, order_dt string, qty_cases int, net_amt double"
SOURCE_ROWS = [
    (1, 1, "2026-01-02", 10, 100.5),
    (1, 2, "2026-01-02", 5, 50.25),
    (2, 1, "2026-01-03", 3, 30.0),
    (0, 1, "2025-12-31", 1, 1.0),  # before the wave's filter: reconciled once, at the history copy
]
# The migrated table: target names and types, plus an audit column the source does not have.
TARGET_SCHEMA = (
    "order_id int, line_no int, order_date date, quantity_cases int, net_amount decimal(18,2), _ingested_at string"
)
TARGET_ROWS = [
    (1, 1, dt.date(2026, 1, 2), 10, "100.50"),
    (1, 2, dt.date(2026, 1, 2), 5, "50.25"),
    (2, 1, dt.date(2026, 1, 3), 3, "30.00"),
    (0, 1, dt.date(2025, 12, 31), 99, "99.00"),  # differs, but the filter applies to both sides
]


@pytest.fixture(scope="module")
def job(script_module):
    return script_module("migration/reconciliation/src/reconcile_wave.py")


def _wave(job, *tables, name="wave_01_sales"):
    return job.wave_from_dict({"wave": name, "description": "test wave", "tables": list(tables)})


def _spec(job, **changes):
    (spec,) = _wave(job, {**ORDER_LINES, **changes}).tables
    return spec


def _target(spark, rows=TARGET_ROWS):
    from decimal import Decimal

    typed = [(*row[:4], Decimal(row[4]), "2026-12-06 05:00:00") for row in rows]
    return spark.createDataFrame(typed, TARGET_SCHEMA)


def _reader(spark, target_rows=TARGET_ROWS):
    tables = {SOURCE: spark.createDataFrame(SOURCE_ROWS, SOURCE_SCHEMA), TARGET: _target(spark, target_rows)}
    return tables.__getitem__


def _reconcile(job, spark, spec, target_rows=TARGET_ROWS):
    return job.reconcile_table(spec, _reader(spark, target_rows), "dev_synapse_dw", "dev_sales")


# --- wave files ------------------------------------------------------------------------------


def test_example_wave_loads(job):
    wave = job.load_wave(WAVE_FILE)
    assert wave.name == WAVE_FILE.stem
    assert [table.name for table in wave.tables] == ["order_lines", "outlets", "agg_sales_daily"]


def test_checks_default_to_the_cheap_ones_the_table_supports(job):
    (with_measures,) = _wave(job, {key: value for key, value in ORDER_LINES.items() if key != "checks"}).tables
    without = _wave(job, {"name": "outlets", "source": "dbo.dim_outlet", "target": "silver.outlets"}).tables[0]
    assert with_measures.checks == ("counts", "aggregates", "column_hashes")
    assert without.checks == ("counts", "column_hashes")
    assert without.column_mapping == {} and without.keys == () and without.tolerance == 0


DROP = "<drop>"  # leaves the key out of the entry (None is an explicit YAML null)


def _schema_errors(document: dict) -> list[str]:
    schema = json.loads(WAVE_SCHEMA.read_text(encoding="utf-8"))
    return [error.message for error in jsonschema.Draft202012Validator(schema).iter_errors(document)]


def _agree(job, document: dict, message: str | None) -> None:
    """The loader and the JSON schema (what editors check) give the same verdict on `document`."""
    if message is None:
        job.wave_from_dict(document)
        assert _schema_errors(document) == []
    else:
        with pytest.raises(ValueError, match=message):
            job.wave_from_dict(document)
        assert _schema_errors(document), "the schema accepts what the loader rejects"


# (change to the order_lines entry, part of the loader's message or None when the entry is valid)
ENTRY_CASES = [
    ({}, None),
    ({"checks": DROP}, None),
    ({"checks": ["rows"]}, None),
    ({"columns": ["order_id", "net_amount"]}, None),
    ({"group_by": DROP, "measures": DROP, "checks": ["counts", "column_hashes"], "tolerance": 0}, None),
    ({"checks": ["counts", "schema"]}, "check"),
    ({"checks": ["counts", "counts"]}, "check"),
    ({"checks": []}, "check"),
    ({"checks": None}, "check"),
    ({"keys": DROP}, "keys"),
    ({"keys": ["order_id", " "]}, "keys"),
    ({"group_by": DROP, "measures": DROP}, "aggregates"),
    ({"measures": DROP, "checks": ["counts"], "tolerance": 0.5}, "tolerance"),
    ({"tolerance": -1}, "tolerance"),
    ({"tolerance": True}, "tolerance"),
    ({"source": "fact_order_line"}, "source"),
    ({"source": 1.5}, "source"),
    ({"target": "dev_sales.silver.order_lines"}, "target"),
    ({"name": "Order Lines"}, "name"),
    ({"tolerence": 0.5}, "tolerence"),
    ({"filter": " "}, "filter"),
    ({"filter": None}, "filter"),
    ({"filter": 1}, "filter"),
    ({"columns": []}, "columns"),
    ({"columns": ["order_id", "order_id"]}, "columns"),
    ({"casts": {"net_amount": ""}}, "casts"),
    ({"column_mapping": {" ": "order_date"}}, "column_mapping"),
    ({"column_mapping": ["order_dt"]}, "column_mapping"),
]


@pytest.mark.parametrize(("change", "message"), ENTRY_CASES, ids=lambda value: str(value)[:60])
def test_loader_and_schema_agree_on_table_entries(job, change, message):
    entry = {key: value for key, value in {**ORDER_LINES, **change}.items() if value != DROP}
    _agree(job, {"wave": "w", "tables": [entry]}, message)


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ({"wave": "w", "description": "d", "tables": [ORDER_LINES]}, None),
        ({"wave": "w", "tables": []}, "tables"),
        ({"wave": "w"}, "tables"),
        ({"wave": "w", "tables": "order_lines"}, "tables"),
        ({"wave": "w", "tables": ["order_lines"]}, "tables"),
        ({"wave": "Wave 1", "tables": [ORDER_LINES]}, "wave"),
        ({"wave": "w", "description": None, "tables": [ORDER_LINES]}, "description"),
        ({"wave": "w", "description": 3, "tables": [ORDER_LINES]}, "description"),
        ({"wave": "w", "owner": "x", "tables": [ORDER_LINES]}, "unknown"),
    ],
    ids=lambda value: str(value)[:60],
)
def test_loader_and_schema_agree_on_waves(job, document, message):
    _agree(job, document, message)


def test_the_loader_rejects_what_a_json_schema_cannot_express(job):
    with pytest.raises(ValueError, match="twice"):  # table names are unique within a wave
        _wave(job, ORDER_LINES, ORDER_LINES)
    # YAML 1.1 reads a column called on, off, yes or no as a boolean unless it is quoted.
    unquoted = yaml.safe_load("column_mapping: {order_dt: order_date, on: switched_on}")
    with pytest.raises(ValueError, match="column_mapping"):
        _wave(job, {**ORDER_LINES, **unquoted})


# --- preparing both sides --------------------------------------------------------------------


def test_prepare_renames_the_source_and_casts_and_filters_both_sides(job, spark):
    spec = _spec(job)
    source = job.prepare(spark.createDataFrame(SOURCE_ROWS, SOURCE_SCHEMA), spec, "source")
    target = job.prepare(_target(spark), spec, "target")
    assert source.dtypes == [
        ("order_id", "int"),
        ("line_no", "int"),
        ("order_date", "date"),
        ("quantity_cases", "int"),
        ("net_amount", "decimal(18,2)"),
    ]
    assert source.count() == target.count() == 3


def test_prepare_refuses_to_rename_a_column_the_source_lacks(job, spark):
    # withColumnsRenamed ignores a missing column: a misspelt mapping would leave the column
    # under its Synapse name, outside the comparison.
    spec = _spec(job, column_mapping={"order_dt": "order_date", "qty_case": "quantity_cases", "net_amt": "net_amount"})
    with pytest.raises(ValueError, match=r"column_mapping.*qty_case"):
        job.prepare(spark.createDataFrame(SOURCE_ROWS, SOURCE_SCHEMA), spec, "source")


def test_table_names_qualify_source_and_target(job):
    assert job.table_names(_spec(job), "dev_synapse_dw", "dev_sales") == (SOURCE, TARGET)


# --- reconciling a table ---------------------------------------------------------------------


def test_equal_data_passes_the_cheap_checks_and_skips_rows(job, spark):
    results = _reconcile(job, spark, _spec(job))
    assert [(r.check, r.passed) for r in results] == [("counts", True), ("aggregates", True), ("column_hashes", True)]


@pytest.fixture
def compared(job, monkeypatch):
    """The columns each compare_rows call was restricted to (None: every common column)."""
    calls = []
    original = job.compare_rows

    def spy(left, right, keys, columns=None, **kwargs):
        calls.append(columns)
        return original(left, right, keys, columns, **kwargs)

    monkeypatch.setattr(job, "compare_rows", spy)
    return calls


def test_a_changed_measure_compares_rows_on_that_column_only(job, spark, compared):
    changed = [*TARGET_ROWS[:2], (2, 1, dt.date(2026, 1, 3), 3, "31.00"), TARGET_ROWS[3]]
    results = {r.check: r for r in _reconcile(job, spark, _spec(job), changed)}
    assert results["counts"].passed
    assert not results["aggregates"].passed and results["aggregates"].mismatched == 1
    assert results["column_hashes"].sample == [{"column": "net_amount"}]
    assert compared == [["net_amount"]]
    assert results["rows"].mismatched == 1
    assert results["rows"].sample == [{"order_id": 2, "line_no": 1, "_status": "mismatched"}]


def test_a_missing_row_fails_counts_and_is_found_by_rows(job, spark):
    missing = [TARGET_ROWS[0], *TARGET_ROWS[2:]]
    results = {r.check: r for r in _reconcile(job, spark, _spec(job), missing)}
    assert not results["counts"].passed
    assert results["rows"].missing_right == 1  # on the source (left) side only
    assert results["rows"].sample == [{"order_id": 1, "line_no": 2, "_status": "missing_right"}]


def test_rows_keeps_to_the_listed_columns_when_only_a_key_differs(job, spark, compared):
    # net_amount is left out of the comparison on purpose; a changed key must not bring it back.
    spec = _spec(job, columns=["order_id", "line_no", "order_date", "quantity_cases"])
    changed = [*TARGET_ROWS[:2], (3, 1, dt.date(2026, 1, 3), 3, "30.00"), TARGET_ROWS[3]]
    results = {r.check: r for r in _reconcile(job, spark, spec, changed)}
    assert results["column_hashes"].sample == [{"column": "order_id"}]
    assert compared == [["order_date", "quantity_cases"]]
    assert (results["rows"].missing_right, results["rows"].missing_left) == (1, 1)


def test_column_hashes_fails_on_a_source_column_the_target_lacks(job, spark):
    # Without a columns list the common columns are compared; a column the migration dropped (or
    # renamed without a column_mapping) must fail rather than drop out of the comparison.
    unmapped = {"order_dt": "order_date", "qty_cases": "quantity_cases"}
    spec = _spec(job, column_mapping=unmapped, casts={"order_date": "date"}, measures=["quantity_cases"])
    results = {r.check: r for r in _reconcile(job, spark, spec)}
    hashes = results["column_hashes"]
    assert not hashes.passed and (hashes.matched, hashes.missing_right, hashes.mismatched) == (4, 1, 0)
    assert hashes.sample == [{"column": "net_amt", "_status": "missing_right"}]
    assert results["rows"].passed  # the common columns agree
    # Leaving a column out on purpose is a columns list; target-only columns (audit) never count.
    listed = _spec(
        job,
        column_mapping=unmapped,
        casts={"order_date": "date"},
        measures=["quantity_cases"],
        columns=["order_id", "line_no", "order_date", "quantity_cases"],
    )
    assert all(r.passed for r in _reconcile(job, spark, listed))


def test_a_check_that_fails_to_run_keeps_the_results_before_it(job, spark):
    spec = _spec(job, keys=["order_id", "no_such_column"])
    missing = [TARGET_ROWS[0], *TARGET_ROWS[2:]]
    results = _reconcile(job, spark, spec, missing)
    assert [r.check for r in results] == ["counts", "aggregates", "column_hashes", "error"]
    assert "no_such_column" in results[-1].sample[0]["error"]


def test_rows_alone_always_runs(job, spark):
    results = _reconcile(job, spark, _spec(job, checks=["rows"]))
    assert [(r.check, r.passed) for r in results] == [("rows", True)]


# --- results ---------------------------------------------------------------------------------


def test_result_rows_carry_the_run_the_table_and_a_json_sample(job, spark):
    spec = _spec(job)
    missing = [TARGET_ROWS[0], *TARGET_ROWS[2:]]
    results = _reconcile(job, spark, spec, missing)
    rows = job.result_rows("r1", "wave_01_sales", spec, (SOURCE, TARGET), results, CHECKED_AT)
    assert [row["check_name"] for row in rows] == ["counts", "aggregates", "column_hashes", "rows"]
    rows_check = rows[-1]
    assert set(rows_check) == set(job.RESULT_COLUMNS)
    assert rows_check["run_id"] == "r1" and rows_check["table_name"] == "order_lines"
    assert (rows_check["source"], rows_check["target"]) == (SOURCE, TARGET)
    assert (rows_check["passed"], rows_check["only_in_source"], rows_check["only_in_target"]) == (False, 1, 0)
    # The sample names the sides as the columns do (the library says left and right).
    assert json.loads(rows_check["sample"]) == [{"order_id": 1, "line_no": 2, "_status": "only_in_source"}]
    assert json.loads(rows[0]["sample"]) == [{"source": 3, "target": 2}]
    # Dates and decimals of aggregate groups are written as text.
    assert json.loads(rows[1]["sample"]) == [{"order_date": "2026-01-02", "_status": "mismatched"}]
    assert rows_check["checked_at"] == CHECKED_AT


def test_only_the_counts_sample_is_renamed_to_source_and_target(job):
    # A key column may be called left or right; only the counts sample uses those words for sides.
    results = [
        job.ReconcileResult("counts", 2, mismatched=1, sample=[{"left": 3, "right": 2}]),
        job.ReconcileResult("rows", 0, missing_right=1, sample=[{"left": "a", "_status": "missing_right"}]),
    ]
    rows = job.result_rows("r1", "wave_01_sales", _spec(job), (SOURCE, TARGET), results, CHECKED_AT)
    assert json.loads(rows[0]["sample"]) == [{"source": 3, "target": 2}]
    assert json.loads(rows[1]["sample"]) == [{"left": "a", "_status": "only_in_source"}]


def test_run_wave_records_an_error_and_checks_the_other_tables(job, spark):
    broken = {**ORDER_LINES, "name": "broken", "source": "dbo.not_there"}
    wave = _wave(job, broken, {**ORDER_LINES, "checks": ["counts"]})
    rows = job.run_wave(wave, _reader(spark), "dev_synapse_dw", "dev_sales", "r1", CHECKED_AT)
    error, counts = rows
    assert (error["table_name"], error["check_name"], error["passed"]) == ("broken", "error", False)
    assert "dev_synapse_dw.dbo.not_there" in json.loads(error["sample"])[0]["error"]
    assert (counts["table_name"], counts["check_name"], counts["passed"]) == ("order_lines", "counts", True)


def test_results_table_is_in_the_given_catalog_and_schema(job):
    args = job.parse_args(_argv())
    assert job.results_table_of(args) == "dev_platform.reconciliation.reconciliation_results"


def test_ensure_results_table_creates_a_clustered_table(job, spark):
    session = RecordingSession(spark)
    job.ensure_results_table(session, "dev_platform.reconciliation.reconciliation_results")
    (statement,) = session.statements
    assert statement.startswith("CREATE TABLE IF NOT EXISTS dev_platform.reconciliation.reconciliation_results (")
    assert "CLUSTER BY AUTO" in statement
    assert all(f"{column} " in statement for column in job.RESULT_COLUMNS)


def test_write_results_replaces_the_rows_of_the_same_run(job, spark):
    session = RecordingSession(spark)
    rows = job.result_rows(
        "r1", "wave_01_sales", _spec(job), (SOURCE, TARGET), _reconcile(job, spark, _spec(job)), CHECKED_AT
    )
    job.write_results(session, rows, "t", "r1", "wave_01_sales")
    (merge,) = session.statements
    assert merge.startswith("MERGE INTO t AS t USING _reconciliation_increment AS s")
    assert "WHEN NOT MATCHED BY SOURCE AND t.run_id = :run_id AND t.wave = :wave THEN DELETE" in merge
    assert session.args == [{"run_id": "r1", "wave": "wave_01_sales"}]
    assert spark.table("_reconciliation_increment").count() == len(rows)


@pytest.mark.delta
def test_write_results_on_delta_replaces_only_the_retried_run(job, delta_spark, tmp_path):
    """The MERGE itself: a retried run replaces its rows (also a check it no longer runs); others stay."""
    table = "reconciliation_results_retry"
    columns = ", ".join(f"{name} {kind}" for name, kind, _ in job._RESULT_DDL)  # the job's DDL minus CLUSTER BY
    delta_spark.sql(f"CREATE TABLE {table} ({columns}) USING delta LOCATION '{tmp_path.as_posix()}'")

    def result(run_id, check, passed=True, wave="wave_01_sales"):
        values = {"run_id": run_id, "wave": wave, "table_name": "order_lines", "source": SOURCE, "target": TARGET}
        values |= {"check_name": check, "passed": passed, "matched": 3, "only_in_source": 0, "only_in_target": 0}
        return values | {"mismatched": 0 if passed else 1, "sample": "[]", "checked_at": CHECKED_AT}

    job.write_results(delta_spark, [result("r0", "counts")], table, "r0", "wave_01_sales")
    failed_attempt = [result("r1", "counts", passed=False), result("r1", "rows", passed=False)]
    job.write_results(delta_spark, failed_attempt, table, "r1", "wave_01_sales")
    job.write_results(delta_spark, [result("r1", "counts", wave="wave_02_finance")], table, "r1", "wave_02_finance")
    # The retry of r1 for wave 1: counts pass now, so `rows` does not run and its old row must go.
    job.write_results(delta_spark, [result("r1", "counts")], table, "r1", "wave_01_sales")

    rows = {(r.run_id, r.wave, r.check_name, r.passed) for r in delta_spark.table(table).collect()}
    assert rows == {
        ("r0", "wave_01_sales", "counts", True),
        ("r1", "wave_01_sales", "counts", True),
        ("r1", "wave_02_finance", "counts", True),
    }


def _argv(wave_file=WAVE_FILE):
    return [
        "--catalog=dev_platform",
        "--schema=reconciliation",
        "--source-catalog=dev_synapse_dw",
        "--target-catalog=dev_sales",
        f"--wave-file={wave_file}",
        "--run-id=r1",
    ]


def test_run_writes_the_results_then_fails_on_a_difference(job, spark, tmp_path):
    wave_file = tmp_path / "wave_test.yml"
    wave_file.write_text(
        json.dumps(
            {"wave": "wave_test", "tables": [ORDER_LINES, {**ORDER_LINES, "name": "copy", "checks": ["counts"]}]}
        ),
        encoding="utf-8",
    )
    session = RecordingSession(spark)
    missing = [TARGET_ROWS[0], *TARGET_ROWS[2:]]
    with pytest.raises(RuntimeError, match=r"wave_test: 2 of 2 table\(s\) do not reconcile: copy, order_lines"):
        job.run(session, job.parse_args(_argv(wave_file)), _reader(spark, missing), CHECKED_AT)
    create, merge = session.statements
    assert create.startswith("CREATE TABLE IF NOT EXISTS") and merge.startswith("MERGE INTO")


def test_run_returns_the_rows_when_everything_reconciles(job, spark, tmp_path):
    wave_file = tmp_path / "wave_test.yml"
    wave_file.write_text(json.dumps({"wave": "wave_test", "tables": [ORDER_LINES]}), encoding="utf-8")
    rows = job.run(RecordingSession(spark), job.parse_args(_argv(wave_file)), _reader(spark), CHECKED_AT)
    assert all(row["passed"] for row in rows)


# --- report view -----------------------------------------------------------------------------


def _result(job, run_id, table, check, passed, checked_at):
    row = dict.fromkeys(job.RESULT_COLUMNS)
    row.update(
        run_id=run_id,
        wave="wave_01_sales",
        table_name=table,
        source=f"dev_synapse_dw.dbo.{table}",
        target=f"dev_sales.silver.{table}",
        check_name=check,
        passed=passed,
        matched=10,
        only_in_source=0,
        only_in_target=0,
        mismatched=0 if passed else 1,
        sample="[]",
        checked_at=checked_at,
    )
    return row


def test_view_shows_the_latest_run_of_each_table(job, spark):
    first, second = dt.datetime(2026, 12, 5, 6, 0), dt.datetime(2026, 12, 6, 6, 0)
    rows = [
        _result(job, "r1", "orders", "counts", False, first),
        _result(job, "r1", "orders", "rows", False, first),  # rows did not run in r2: not current
        _result(job, "r2", "orders", "counts", True, second),
        _result(job, "r2", "orders", "column_hashes", True, second),
        _result(job, "r1", "outlets", "counts", True, first),
        _result(job, "r1", "outlets", "column_hashes", False, first),
    ]
    spark.createDataFrame(rows, job.RESULTS_SCHEMA).createOrReplaceTempView("reconciliation_results")
    sql_script.run(spark, VIEW.read_text(encoding="utf-8"), {"catalog": "unused", "schema": "default"})
    view = spark.table("v_reconciliation_latest")
    latest = sorted((r.table_name, r.check_name, r.run_id, r.passed, r.table_passed) for r in view.collect())
    assert latest == [
        ("orders", "column_hashes", "r2", True, True),
        ("orders", "counts", "r2", True, True),
        ("outlets", "column_hashes", "r1", False, False),
        ("outlets", "counts", "r1", True, False),
    ]


# --- report notebook -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def report(script_module):
    return script_module("migration/reconciliation/src/reconciliation_report.py")


def _latest_view(job, spark):
    checked_at = dt.datetime(2026, 12, 6, 6, 0)
    rows = [
        _result(job, "r2", "orders", "counts", True, checked_at),
        _result(job, "r2", "orders", "column_hashes", True, checked_at),
        _result(job, "r2", "outlets", "counts", True, checked_at),
        _result(job, "r2", "outlets", "column_hashes", False, checked_at),
        _result(job, "r2", "outlets", "rows", False, checked_at),
    ]
    rows[-1]["sample"] = json.dumps(
        [{"outlet_id": 7, "_status": "mismatched"}, {"outlet_id": 9, "_status": "only_in_target"}]
    )
    spark.createDataFrame(rows, job.RESULTS_SCHEMA).createOrReplaceTempView("reconciliation_results")
    sql_script.run(spark, VIEW.read_text(encoding="utf-8"), {"catalog": "unused", "schema": "default"})
    return spark.table("v_reconciliation_latest")


def test_report_lists_failing_tables_first_with_their_failed_checks(job, report, spark):
    status = [row.asDict() for row in report.table_status(_latest_view(job, spark)).collect()]
    assert [(r["table_name"], r["passed"], r["failed_checks"]) for r in status] == [
        ("outlets", False, ["column_hashes", "rows"]),
        ("orders", True, []),
    ]


def test_report_shows_one_row_per_sampled_difference(job, report, spark):
    differences = report.differences(_latest_view(job, spark)).collect()
    assert [(r.table_name, r.check_name, dict(r.difference)) for r in differences] == [
        ("outlets", "rows", {"outlet_id": "7", "_status": "mismatched"}),
        ("outlets", "rows", {"outlet_id": "9", "_status": "only_in_target"}),
    ]

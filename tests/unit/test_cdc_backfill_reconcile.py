"""dataplatform.cdc, .backfill and .reconcile.

MERGE needs Delta. Local Spark Connect has none (delta-spark lags PySpark releases), so the
statement is tested as text, `merge_upsert` through a session that records the SQL it runs, and
the statement is executed twice against Delta by the `delta` test (skipped without delta-spark)
and by the workspace integration tests (Phase 6).
"""

from __future__ import annotations

import datetime as dt
import itertools
from decimal import Decimal

import pytest

from dataplatform.backfill.log import DeltaBackfillLog
from dataplatform.backfill.planner import Window, parse_iso_date, pending_windows, plan_windows
from dataplatform.cdc.merge import build_merge_sql, latest_per_key, merge_upsert
from dataplatform.reconcile.compare import compare_aggregates, compare_column_hashes, compare_counts, compare_rows
from recording_session import RecordingSession


def test_merge_sql_has_sequence_guard_and_insert():
    sql = build_merge_sql(
        "dev_sales.silver.orders", "src", ["order_id"], ["order_id", "qty", "changed_at"], "changed_at"
    )
    assert sql == (
        "MERGE INTO dev_sales.silver.orders AS t\n"
        "USING src AS s\n"
        "ON t.order_id = s.order_id\n"
        "WHEN MATCHED AND (t.changed_at IS NULL OR s.changed_at > t.changed_at) "
        "THEN UPDATE SET t.qty = s.qty, t.changed_at = s.changed_at\n"
        "WHEN NOT MATCHED THEN INSERT (order_id, qty, changed_at) VALUES (s.order_id, s.qty, s.changed_at)"
    )


def test_merge_sql_deletes_evolution_and_quoting():
    sql = build_merge_sql(
        "t1",
        "src",
        ["region", "order id"],
        ["region", "order id", "seq", "_change_type"],
        "seq",
        delete_condition="s._change_type = 'delete'",
        schema_evolution=True,
    )
    lines = sql.splitlines()
    assert lines[0] == "MERGE WITH SCHEMA EVOLUTION INTO t1 AS t"
    assert lines[2] == "ON t.region = s.region AND t.`order id` = s.`order id`"
    assert lines[3].startswith(
        "WHEN MATCHED AND (t.seq IS NULL OR s.seq > t.seq) AND coalesce((s._change_type = 'delete'), false) THEN DELETE"
    )
    assert "AND NOT coalesce((s._change_type = 'delete'), false) THEN UPDATE" in lines[4]
    assert lines[5].startswith("WHEN NOT MATCHED AND NOT coalesce((s._change_type = 'delete'), false) THEN INSERT")


def test_merge_sql_upserts_rows_whose_delete_condition_is_null(spark):
    """`s.op = 'D'` is NULL when op is NULL: such a row is an upsert, never silently skipped."""
    sql = build_merge_sql("t", "src", ["id"], ["id", "seq", "op"], "seq", delete_condition="s.op = 'D'")
    _, _, _, delete, update, insert = sql.splitlines()
    assert delete.endswith("AND coalesce((s.op = 'D'), false) THEN DELETE")
    keep = "NOT coalesce((s.op = 'D'), false)"
    assert f"AND {keep} THEN UPDATE" in update and insert.startswith(f"WHEN NOT MATCHED AND {keep} THEN INSERT")
    verdicts = spark.sql(f"SELECT {keep} AS keep FROM VALUES (CAST(NULL AS STRING)), ('D'), ('U') AS s(op)")
    assert [r.keep for r in verdicts.collect()] == [True, False, True]


def test_merge_sql_validates_columns():
    with pytest.raises(ValueError, match="missing"):
        build_merge_sql("t", "s", ["id"], ["id", "qty"], "changed_at")
    keys_only = build_merge_sql("t", "s", ["id"], ["id"], "id")
    assert "UPDATE" not in keys_only and "INSERT (id)" in keys_only


def test_merge_upsert_dedups_and_keeps_change_columns_out_of_the_target(spark):
    """The change type steers the delete clause but is not a column of the target table."""
    changes = spark.createDataFrame(
        [(1, 5, "upsert"), (1, 7, "delete"), (2, 3, "upsert")], "customer_id int, seq int, _change_type string"
    )
    session = RecordingSession(spark)
    merge_upsert(
        session,
        changes,
        "dev_reference.silver.customers",
        ["customer_id"],
        "seq",
        delete_condition="s._change_type = 'delete'",
        except_columns=["_change_type"],
    )
    (statement,) = session.statements
    assert "s._change_type = 'delete'" in statement
    assert "t._change_type" not in statement and "INSERT (customer_id, seq)" in statement
    source_view = statement.splitlines()[1].split()[1]
    assert not spark.catalog.tableExists(source_view)  # the temp view is dropped afterwards


def test_merge_upsert_creates_a_missing_target_from_the_written_columns(spark):
    changes = spark.createDataFrame([(1, 5, "upsert")], "customer_id int, seq int, _change_type string")
    session = RecordingSession(spark)
    merge_upsert(
        session, changes, "c.s.customers", ["customer_id"], "seq", except_columns=["_change_type"], create_target=True
    )
    create, merge = session.statements
    view = merge.splitlines()[1].split()[1]
    assert (
        create
        == f"CREATE TABLE IF NOT EXISTS c.s.customers CLUSTER BY AUTO AS SELECT customer_id, seq FROM {view} WHERE false"
    )
    assert merge.startswith("MERGE INTO c.s.customers")


def test_merge_upsert_rejects_excluding_the_keys(spark):
    df = spark.createDataFrame([(1, 1)], "id int, seq int")
    with pytest.raises(ValueError, match="missing"):
        merge_upsert(RecordingSession(spark), df, "t", ["id"], "seq", except_columns=["seq"])


class _SourceSnapshot(RecordingSession):
    """Records the rows of the MERGE source view at the moment the MERGE would run."""

    def sql(self, text, args=None):
        super().sql(text, args)
        if text.startswith("MERGE"):
            view = text.splitlines()[1].split()[1]
            self.source = sorted(tuple(r) for r in self._spark.table(view).collect())


def test_merge_upsert_skips_rows_without_a_key(spark):
    """A NULL key never matches the row an earlier run inserted, so every re-run would insert it again."""
    changes = spark.createDataFrame([(1, None, 1), (None, 2, 1), (2, 3, 1)], "region int, id int, seq int")
    session = _SourceSnapshot(spark)
    merge_upsert(session, changes, "t", ["region", "id"], "seq")
    assert session.source == [(2, 3, 1)]


@pytest.mark.delta
def test_merge_upsert_is_idempotent_on_delta(delta_spark, tmp_path):
    """Applying the same batch twice, or an older batch after a newer one, leaves the table unchanged."""
    target = "merge_idempotence"
    delta_spark.sql(f"CREATE TABLE {target} (id INT, qty INT, seq INT) USING delta LOCATION '{tmp_path.as_posix()}'")
    newer = delta_spark.createDataFrame([(1, 10, 2), (2, 20, 1)], "id int, qty int, seq int")
    older = delta_spark.createDataFrame([(1, 99, 1)], "id int, qty int, seq int")
    for batch in (newer, newer, older):
        merge_upsert(delta_spark, batch, target, ["id"], "seq")
    assert sorted(tuple(r) for r in delta_spark.table(target).collect()) == [(1, 10, 2), (2, 20, 1)]


def test_latest_per_key_uses_tie_breakers(spark):
    df = spark.createDataFrame(
        [(1, 10, 1, "a"), (1, 20, 1, "b"), (1, 20, 2, "c"), (2, 5, 1, "d"), (2, None, 9, "e")],
        "id int, seq int, file_rank int, value string",
    )
    latest = {r.id: r.value for r in latest_per_key(df, ["id"], ["seq", "file_rank"]).collect()}
    assert latest == {1: "c", 2: "d"}  # NULL sequences sort last, never win


def test_plan_windows():
    jan = plan_windows(dt.date(2026, 1, 1), dt.date(2026, 2, 1), days=7)
    assert len(jan) == 5 and jan[0] == Window(dt.date(2026, 1, 1), dt.date(2026, 1, 8))
    assert jan[-1] == Window(dt.date(2026, 1, 29), dt.date(2026, 2, 1))
    assert all(a.end == b.start for a, b in itertools.pairwise(jan))
    assert jan[0].predicate("order_date") == "order_date >= DATE'2026-01-01' AND order_date < DATE'2026-01-08'"
    with pytest.raises(ValueError, match="after"):
        plan_windows(dt.date(2026, 1, 2), dt.date(2026, 1, 1))
    with pytest.raises(ValueError, match="at least 1"):
        plan_windows(dt.date(2026, 1, 1), dt.date(2026, 1, 2), days=0)


def test_window_round_trips_through_task_values():
    """The plan task hands windows to a for_each task as JSON; each iteration gets one as {{input}}."""
    window = Window(dt.date(2026, 1, 1), dt.date(2026, 1, 8))
    assert window.to_dict() == {"start": "2026-01-01", "end": "2026-01-08"}
    assert Window.from_dict(window.to_dict()) == window
    assert Window.parse('{"start": "2026-01-01", "end": "2026-01-08"}') == window
    with pytest.raises(ValueError, match="end"):
        Window(dt.date(2026, 1, 8), dt.date(2026, 1, 1))
    with pytest.raises(ValueError, match="window"):
        Window.parse('{"start": "2026-01-01"}')


def test_pending_windows_skip_completed_ones():
    """Resuming after a failed run re-plans the range and drops the windows already written."""
    windows = plan_windows(dt.date(2026, 1, 1), dt.date(2026, 2, 1), days=7)
    done = {windows[0], windows[2], Window(dt.date(2025, 12, 1), dt.date(2025, 12, 8))}
    assert pending_windows(windows, done) == [windows[1], windows[3], windows[4]]
    assert pending_windows(windows, set()) == windows


def test_backfill_log_records_windows_with_parameters(spark):
    session = RecordingSession(spark)
    DeltaBackfillLog(session, "c.ops.backfill_log").record(
        "c.gold.sales", Window(dt.date(2026, 1, 1), dt.date(2026, 1, 8)), "42"
    )
    create, merge = session.statements
    assert create.startswith("CREATE TABLE IF NOT EXISTS c.ops.backfill_log (") and "CLUSTER BY AUTO" in create
    assert merge.startswith("MERGE INTO c.ops.backfill_log AS t") and ":target" in merge  # values are parameters
    assert session.args[1] == {
        "target": "c.gold.sales",
        "window_start": dt.date(2026, 1, 1),
        "window_end": dt.date(2026, 1, 8),
        "run_id": "42",
    }


def test_backfill_log_reads_the_completed_windows_of_one_target(spark):
    rows = [
        ("c.gold.sales", dt.date(2026, 1, 1), dt.date(2026, 1, 8)),
        ("c.gold.other", dt.date(2026, 1, 8), dt.date(2026, 1, 15)),
    ]
    spark.createDataFrame(rows, "target string, window_start date, window_end date").createOrReplaceTempView("fake_log")
    log = DeltaBackfillLog(spark, "fake_log")
    assert log.completed("c.gold.sales") == {Window(dt.date(2026, 1, 1), dt.date(2026, 1, 8))}
    assert DeltaBackfillLog(spark, "no_such_log").completed("c.gold.sales") == set()  # first run: no log yet


def test_parse_iso_date():
    assert parse_iso_date(" 2026-03-01 ") == dt.date(2026, 3, 1)
    with pytest.raises(ValueError, match="start_date must be an ISO date"):
        parse_iso_date("01/03/2026", "start_date")


def _sales(spark, rows):
    return spark.createDataFrame(rows, "order_id int, country string, amount decimal(10,2), qty int")


def test_reconcile_counts_aggregates_rows(spark):
    left = _sales(spark, [(1, "BE", Decimal("10.00"), 1), (2, "BE", Decimal("5.00"), 2), (3, "NL", Decimal("7.50"), 1)])
    right = _sales(
        spark, [(1, "BE", Decimal("10.00"), 1), (2, "BE", Decimal("5.50"), 2), (4, "DE", Decimal("1.00"), 1)]
    )

    counts = compare_counts(left, right)
    assert counts.passed and counts.matched == 3

    aggregates = compare_aggregates(left, right, ["country"], ["amount", "qty"])
    assert (aggregates.matched, aggregates.mismatched, aggregates.missing_left, aggregates.missing_right) == (
        0,
        1,
        1,
        1,
    )
    assert {s["country"]: s["_status"] for s in aggregates.sample} == {
        "BE": "mismatched",
        "DE": "missing_left",
        "NL": "missing_right",
    }
    # BE amounts differ by 0.50: inside a tolerance of 1, outside one of 0.10.
    assert compare_aggregates(left, right, ["country"], ["amount"], tolerance=1).mismatched == 0
    assert compare_aggregates(left, right, ["country"], ["amount"], tolerance=0.1).mismatched == 1

    rows = compare_rows(left, right, ["order_id"])
    assert (rows.matched, rows.mismatched, rows.missing_left, rows.missing_right) == (1, 1, 1, 1)
    assert not rows.passed
    assert compare_rows(left, left, ["order_id"]).passed
    # Restricting the compared columns ignores the amount difference of order 2.
    assert compare_rows(left, right, ["order_id"], ["qty"]).mismatched == 0


def test_reconcile_tolerance_never_excuses_a_row_count_difference(spark):
    """Same total, one row fewer: a lost row is never rounding, whatever the measure tolerance."""
    left = _sales(spark, [(1, "BE", Decimal("4.00"), 1), (2, "BE", Decimal("6.00"), 1)])
    right = _sales(spark, [(1, "BE", Decimal("10.00"), 2)])
    result = compare_aggregates(left, right, ["country"], ["amount", "qty"], tolerance=100)
    assert result.mismatched == 1 and not result.passed


def test_reconcile_matches_null_groups_and_null_keys(spark):
    """NULL group values and keys are common in source data: NULL on both sides is the same group."""
    rows = _sales(spark, [(1, None, Decimal("10.00"), 1), (None, "BE", Decimal("5.00"), 2)])
    aggregates = compare_aggregates(rows, rows, ["country"], ["amount", "qty"])
    assert aggregates.passed and aggregates.matched == 2
    assert compare_rows(rows, rows, ["order_id"]).passed
    differing = _sales(spark, [(1, None, Decimal("11.00"), 1), (None, "BE", Decimal("5.00"), 2)])
    assert compare_aggregates(rows, differing, ["country"], ["amount"]).sample == [
        {"country": None, "_status": "mismatched"}
    ]


def test_reconcile_aggregates_tell_a_null_sum_from_zero(spark):
    """All amounts NULL on one side and 0 on the other is a difference, not agreement."""
    zero = _sales(spark, [(1, "BE", Decimal("0.00"), 1)])
    unknown = _sales(spark, [(1, "BE", None, 1)])
    assert compare_aggregates(zero, unknown, ["country"], ["amount"]).mismatched == 1
    assert compare_aggregates(unknown, unknown, ["country"], ["amount"]).passed


def test_reconcile_rows_report_duplicate_keys(spark):
    """Equal counts can hide duplicates (keys 1,1,2 vs 1,2,2): a key's rows are compared as a whole."""
    ten, five = Decimal("10.00"), Decimal("5.00")
    left = _sales(spark, [(1, "BE", ten, 1), (1, "BE", ten, 1), (2, "NL", five, 2)])
    right = _sales(spark, [(1, "BE", ten, 1), (2, "NL", five, 2), (2, "NL", five, 2)])
    assert compare_counts(left, right).passed
    rows = compare_rows(left, right, ["order_id"])
    assert (rows.matched, rows.mismatched, rows.passed) == (0, 2, False)
    once = _sales(spark, [(1, "BE", ten, 1), (2, "NL", five, 2)])
    assert compare_rows(once, right, ["order_id"]).mismatched == 1  # only key 2 is duplicated
    assert compare_rows(left, left, ["order_id"]).passed  # the same duplicates on both sides agree


def test_reconcile_column_hashes_name_the_columns_that_differ(spark):
    """Per-column checksums find which columns diverge without joining the two sides."""
    left = _sales(spark, [(1, "BE", Decimal("10.00"), 1), (2, "NL", Decimal("5.00"), 2)])
    right = _sales(spark, [(2, "NL", Decimal("5.00"), 2), (1, "BE", Decimal("10.00"), 3)])  # row order differs
    result = compare_column_hashes(left, right)
    assert (result.check, result.matched, result.mismatched) == ("column_hashes", 3, 1)
    assert result.sample == [{"column": "qty"}]
    assert compare_column_hashes(left, right, ["order_id", "amount"]).passed
    assert compare_column_hashes(left, right.drop("qty")).passed  # default: the columns both sides have
    with pytest.raises(ValueError, match="missing"):
        compare_column_hashes(left, right.drop("qty"), ["qty"])

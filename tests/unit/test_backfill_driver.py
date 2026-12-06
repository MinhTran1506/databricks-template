"""src/jobs/backfill_driver.py: plan date windows, then rebuild one window at a time (scenario 9)."""

from __future__ import annotations

import datetime as dt
import decimal
from pathlib import Path
from unittest import mock

import pytest

from dataplatform.backfill.log import DeltaBackfillLog
from dataplatform.backfill.planner import Window
from recording_session import RecordingSession

TARGET = "test_reference.gold.s09_sales_by_outlet_day"
QUERY = Path(__file__).resolve().parents[2] / "src" / "jobs" / "sql" / "s09_sales_by_outlet_day.sql"
JAN5, JAN6, JAN7, JAN8 = (dt.date(2026, 1, d) for d in (5, 6, 7, 8))


@pytest.fixture(scope="module")
def job(job_module):
    return job_module("backfill_driver")


def test_plan_creates_the_target_and_hands_pending_windows_to_for_each(spark, job):
    session, values = RecordingSession(spark), {}
    log = DeltaBackfillLog(session, "backfill_log_that_does_not_exist")  # local catalog: one-part names

    pending = job.plan(
        session, TARGET, log, QUERY.read_text(encoding="utf-8"), "gold", JAN5, JAN8, 1, values.__setitem__
    )

    assert pending == [Window(JAN5, JAN6), Window(JAN6, JAN7), Window(JAN7, JAN8)]
    assert values == {"windows": [w.to_dict() for w in pending], "window_count": 3}
    (create,) = session.statements
    assert create.startswith(f"CREATE TABLE IF NOT EXISTS {TARGET}\nCLUSTER BY AUTO\nAS SELECT * FROM (")
    assert create.endswith(") WHERE false")  # schema only: the windows fill it
    assert session.args[0] == {"gold_schema": "gold", "window_start": JAN5, "window_end": JAN5}


def test_plan_resumes_after_the_windows_already_done(spark, job):
    spark.createDataFrame(
        [(TARGET, JAN5, JAN6), ("another.table", JAN6, JAN7)], "target STRING, window_start DATE, window_end DATE"
    ).createOrReplaceTempView("backfill_log_resume")
    session, values = RecordingSession(spark), {}
    log = DeltaBackfillLog(session, "backfill_log_resume")

    pending = job.plan(session, TARGET, log, "SELECT 1", "gold", JAN5, JAN8, 1, values.__setitem__)
    assert pending == [Window(JAN6, JAN7), Window(JAN7, JAN8)]

    restarted = job.plan(session, TARGET, log, "SELECT 1", "gold", JAN5, JAN8, 1, values.__setitem__, restart=True)
    assert len(restarted) == 3 and values["window_count"] == 3


def test_plan_refuses_more_windows_than_a_task_value_holds(spark, job):
    """Six years of daily windows exceed the 48 KiB task value limit: fail before touching anything."""
    session, values = RecordingSession(spark), {}
    log = DeltaBackfillLog(session, "backfill_log_that_does_not_exist")
    with pytest.raises(ValueError, match="window_days"):
        job.plan(
            session, TARGET, log, "SELECT 1", "gold", dt.date(2020, 1, 1), dt.date(2026, 1, 1), 1, values.__setitem__
        )
    assert session.statements == [] and values == {}
    weekly = job.plan(
        session, TARGET, log, "SELECT 1", "gold", dt.date(2020, 1, 1), dt.date(2026, 1, 1), 7, values.__setitem__
    )
    assert values["window_count"] == len(weekly) == 314


def test_window_query_returns_only_rows_inside_the_window(spark, job):
    facts = spark.createDataFrame(
        [
            ("SO-1", 1, 11, JAN5, 10, 0.792, decimal.Decimal("180.00"), "EUR"),
            ("SO-2", 1, 11, JAN5, 5, 0.396, decimal.Decimal("90.00"), "EUR"),
            ("SO-3", 1, 22, JAN6, 3, 0.1584, decimal.Decimal("46.80"), "EUR"),
        ],
        "order_id STRING, line_number INT, outlet_key BIGINT, order_date DATE, quantity_cases INT, "
        "volume_hl DOUBLE, net_amount DECIMAL(12,2), currency STRING",
    )
    outlets = spark.createDataFrame(
        [(11, "O001", "BE", "on_trade"), (22, "O003", "GB", "off_trade")],
        "outlet_key BIGINT, outlet_id STRING, country_code STRING, channel STRING",
    )
    facts.createOrReplaceGlobalTempView("fact_order_lines")
    outlets.createOrReplaceGlobalTempView("dim_outlet")

    rows = job.window_frame(spark, QUERY.read_text(encoding="utf-8"), "global_temp", Window(JAN5, JAN6)).collect()

    assert [(r.order_date, r.outlet_id, r.order_lines, r.quantity_cases) for r in rows] == [(JAN5, "O001", 2, 15)]
    assert rows[0].net_amount == decimal.Decimal("270.00")


def test_write_window_overwrites_exactly_that_window(job):
    frame = mock.MagicMock(name="frame")
    job.write_window(frame, TARGET, Window(JAN5, JAN6))
    writer = frame.write.mode.return_value
    frame.write.mode.assert_called_once_with("overwrite")
    writer.option.assert_called_once_with(
        "replaceWhere", "order_date >= DATE'2026-01-05' AND order_date < DATE'2026-01-06'"
    )
    writer.option.return_value.saveAsTable.assert_called_once_with(TARGET)


COMMON = ["--catalog=c", "--gold-schema=gold", "--ops-schema=ops", "--query-file=q.sql"]


def test_arguments(job):
    plan = job.parse_args(["plan", *COMMON, "--start-date=2026-01-05", "--end-date=2026-01-08"])
    assert (plan.command, plan.start_date, plan.end_date, plan.window_days, plan.restart) == (
        "plan",
        JAN5,
        JAN8,
        1,
        False,
    )
    restart = job.parse_args(["plan", *COMMON, "--start-date=2026-01-05", "--end-date=2026-01-08", "--restart=true"])
    assert restart.restart is True
    window = job.parse_args(["window", *COMMON, '--window={"start": "2026-01-05", "end": "2026-01-06"}', "--run-id=42"])
    assert (window.window, window.run_id) == (Window(JAN5, JAN6), "42")


@pytest.mark.parametrize(
    "bad",
    [
        ["plan", *COMMON, "--start-date=05/01/2026", "--end-date=2026-01-08"],  # not ISO
        ["plan", *COMMON, "--start-date=2026-01-05", "--end-date=2026-01-08", "--restart=yes"],
        ["window", *COMMON, "--window=2026-01-05"],  # not a window document
        [
            "window",
            "--catalog=c",
            "--gold-schema=gold",
            "--ops-schema=ops",
            '--window={"start": "2026-01-05", "end": "2026-01-06"}',
        ],
    ],
)
def test_invalid_arguments_stop_the_task(job, bad):
    with pytest.raises(SystemExit):
        job.parse_args(bad)


def test_invalid_arguments_say_what_is_wrong(job, capsys):
    """The parser's own explanation reaches the task log, not argparse's `invalid <lambda> value`."""
    with pytest.raises(SystemExit):
        job.parse_args(["plan", *COMMON, "--start-date=05/01/2026", "--end-date=2026-01-08"])
    assert "start_date must be an ISO date" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        job.parse_args(["plan", *COMMON, "--start-date=2026-01-05", "--end-date=2026-01-08", "--restart=yes"])
    assert "expected true or false" in capsys.readouterr().err

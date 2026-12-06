"""Scenario 9: rebuild a date range of a derived table, one window at a time, resumable.

Two subcommands, two task types of the job `reference_s09_backfill`:

- `plan` splits [start_date, end_date) into windows of `window_days` days, drops the windows the
  backfill log records as done for this target (unless `--restart`), creates the target if needed,
  and hands the remaining windows to the next tasks as task values `windows` and `window_count`.
- `window` (run by a for_each task, once per window) runs the query file for that window and
  overwrites exactly that window of the target with `replaceWhere`, then logs the window as done.

Why it is safe to re-run: a window is replaced, never appended, so running it twice gives the same
table; a failed iteration is retried with a repair run, which re-runs only the failed iterations;
a new run of the same range skips the windows already done. The for_each task runs windows one at
a time: two `replaceWhere` overwrites of the same table at once can conflict, and one window at a
time keeps the load on the source predictable.

Tables a Lakeflow pipeline owns are not backfilled this way; see dataplatform.backfill.planner.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pyspark.sql import DataFrame

from dataplatform.backfill.log import DeltaBackfillLog
from dataplatform.backfill.planner import Window, parse_iso_date, pending_windows, plan_windows
from dataplatform.common.config import qualified
from dataplatform.common.logging import get_logger, log_event

_LOG = get_logger("backfill_driver")
TARGET_TABLE = "s09_sales_by_outlet_day"
LOG_TABLE = "backfill_log"
WINDOW_COLUMN = "order_date"
# A task value is at most 48 KiB of JSON (Lakeflow Jobs limit), and the for_each task reads its
# inputs from the `windows` task value: about 1,000 windows. Larger ranges need longer windows.
TASK_VALUE_LIMIT_BYTES = 48 * 1024


def _statement(text: str) -> str:
    return text.strip().rstrip(";")


def _true_or_false(text: str) -> bool:
    """Job parameters are text: accept exactly `true` or `false`."""
    value = text.strip().lower()
    if value not in ("true", "false"):
        raise ValueError(f"expected true or false, got {text!r}")
    return value == "true"


def _argument(parse: Callable[[str], Any]) -> Callable[[str], Any]:
    """argparse prints its own `invalid <lambda> value` for a ValueError; keep the parser's message."""

    def convert(text: str) -> Any:
        try:
            return parse(text)
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from error

    return convert


def plan(
    spark: Any,
    target: str,
    log: DeltaBackfillLog,
    query: str,
    gold_schema: str,
    start: dt.date,
    end: dt.date,
    window_days: int,
    set_task_value: Callable[[str, Any], None],
    *,
    restart: bool = False,
) -> list[Window]:
    """Create the target (schema from the query, no rows) and publish the windows still to do.

    Too many windows for one task value fail here, before the target is created and with the fix in
    the message, instead of as an unclear error when the for_each task resolves its inputs.
    """
    windows = plan_windows(start, end, window_days)
    pending = windows if restart else pending_windows(windows, log.completed(target))
    payload = [w.to_dict() for w in pending]
    size = len(json.dumps(payload))
    if size > TASK_VALUE_LIMIT_BYTES:
        raise ValueError(
            f"{len(pending)} windows are {size} bytes of task value, above the 48 KiB limit: "
            f"raise window_days (now {window_days}) or split the date range into several runs"
        )
    spark.sql(
        f"CREATE TABLE IF NOT EXISTS {target}\nCLUSTER BY AUTO\nAS SELECT * FROM (\n{_statement(query)}\n) WHERE false",
        args={"gold_schema": gold_schema, "window_start": start, "window_end": start},
    )
    set_task_value("windows", payload)
    set_task_value("window_count", len(pending))
    log_event(_LOG, "backfill_planned", target=target, windows=len(windows), pending=len(pending))
    return pending


def window_frame(spark: Any, query: str, gold_schema: str, window: Window) -> DataFrame:
    """The query's rows for one window (named parameters, never string formatting)."""
    return spark.sql(
        _statement(query), args={"gold_schema": gold_schema, "window_start": window.start, "window_end": window.end}
    )


def write_window(frame: DataFrame, target: str, window: Window) -> None:
    """Replace the target's rows inside `window` with `frame` (Delta checks every row is inside)."""
    frame.write.mode("overwrite").option("replaceWhere", window.predicate(WINDOW_COLUMN)).saveAsTable(target)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "window"):
        command = commands.add_parser(name)
        command.add_argument("--catalog", required=True)
        command.add_argument("--gold-schema", required=True, help="schema of the s07 tables and the target")
        command.add_argument("--ops-schema", required=True, help="schema of the backfill log")
        command.add_argument(
            "--query-file", type=Path, required=True, help=f"the window query, src/jobs/sql/{TARGET_TABLE}.sql"
        )
    plan_command, window_command = commands.choices["plan"], commands.choices["window"]
    plan_command.add_argument("--start-date", required=True, type=_argument(lambda t: parse_iso_date(t, "start_date")))
    plan_command.add_argument("--end-date", required=True, type=_argument(lambda t: parse_iso_date(t, "end_date")))
    plan_command.add_argument("--window-days", type=int, default=1)
    plan_command.add_argument(
        "--restart", type=_argument(_true_or_false), default=False, help="true: redo windows already logged as done"
    )
    window_command.add_argument(
        "--window", required=True, type=_argument(Window.parse), help='{"start": ..., "end": ...}'
    )
    window_command.add_argument("--run-id", default=None, help="job run id, recorded in the backfill log")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.getOrCreate()
    gold = qualified(args.catalog, args.gold_schema)
    target = qualified(args.catalog, args.gold_schema, TARGET_TABLE)
    log = DeltaBackfillLog(spark, qualified(args.catalog, args.ops_schema, LOG_TABLE))
    query = args.query_file.read_text(encoding="utf-8")

    if args.command == "plan":
        from databricks.sdk.runtime import dbutils

        def set_task_value(key: str, value: Any) -> None:
            dbutils.jobs.taskValues.set(key=key, value=value)

        plan(
            spark,
            target,
            log,
            query,
            gold,
            args.start_date,
            args.end_date,
            args.window_days,
            set_task_value,
            restart=args.restart,
        )
    else:
        write_window(window_frame(spark, query, gold, args.window), target, args.window)
        log.record(target, args.window, args.run_id)
        log_event(_LOG, "backfill_window_done", target=target, **args.window.to_dict())


if __name__ == "__main__":
    main()

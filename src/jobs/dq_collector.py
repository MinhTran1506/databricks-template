"""Platform DQ collector: expectation results of every pipeline, from the published event logs.

Every pipeline publishes its event log to its domain's ops schema (`event_log` in the bundle,
`<catalog>.<ops schema>.<product>_<pipeline>_event_log`, enforced by the bundle conformance check).
This job finds those tables in `system.information_schema.tables`, reads the `flow_progress`
events added since its last run, and inserts their expectation results (passed and failed records
per dataset and expectation) into one platform table, `<env>_platform.observability.
dq_expectation_results`. The observability views and the dashboard's Data quality page read it.

Incremental, with one watermark per event log (`dq_collector_watermarks`, the store the JDBC
extracts use): a run reads the events after the stored high mark, minus `--overlap-minutes` so an
event committed late with an older time is not missed. Re-read events are skipped by the MERGE
(insert-only, keyed on event log, event id, dataset and expectation), and the watermark moves only
after the MERGE: a failed or repeated run neither loses nor duplicates results.

Access: the job runs as the environment's run service principal, which holds SELECT on every
domain catalog (Terraform layer 30), so it can read every product's event log. In dev it runs as
the developer and collects what the developer can read.

The alternative is a streaming read of each event log (availableNow, one checkpoint per event log):
also exactly-once, but a new event log would need a new checkpoint folder and stream definition,
and event-log retention cleanups would break the stream; the watermark needs neither.
"""

from __future__ import annotations

import argparse
import datetime as dt
from collections.abc import Callable, Sequence
from typing import Any

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from dataplatform.common.config import qualified
from dataplatform.common.logging import get_logger, log_event
from dataplatform.ingestion.jdbc.extract import DeltaWatermarkStore, WatermarkStore
from dataplatform.ingestion.jdbc.watermark import WatermarkWindow, next_window
from dataplatform.quality.event_log import RESULT_COLUMNS, expectation_results

_LOG = get_logger("dq_collector")
INFORMATION_SCHEMA_TABLES = "system.information_schema.tables"
EVENT_LOG_SUFFIX = "_event_log"
RESULTS_TABLE = "dq_expectation_results"
WATERMARK_TABLE = "dq_collector_watermarks"
RESULT_TABLE_COLUMNS = ("event_log", *RESULT_COLUMNS)
# Spark pattern of the watermark text: the format `dataplatform.ingestion.jdbc.watermark` normalizes to.
_SPARK_TS_FORMAT = "yyyy-MM-dd HH:mm:ss.SSSSSS"
_INCREMENT_VIEW = "_dq_increment"

_RESULTS_DDL = (
    "event_log STRING NOT NULL COMMENT 'Event log table the result comes from (catalog.schema.table)', "
    "event_id STRING NOT NULL COMMENT 'id of the flow_progress event', "
    "event_time TIMESTAMP NOT NULL COMMENT 'Time of the flow_progress event', "
    "pipeline_id STRING, "
    "pipeline_name STRING, "
    "update_id STRING, "
    "flow_name STRING, "
    "dataset STRING, "
    "expectation STRING NOT NULL, "
    "passed_records BIGINT, "
    "failed_records BIGINT, "
    "collected_at TIMESTAMP NOT NULL COMMENT 'When this collector inserted the row'"
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", required=True, help="catalog of the results table (<env>_platform)")
    parser.add_argument("--schema", required=True, help="schema of the results and watermark tables")
    parser.add_argument(
        "--ops-schema",
        default="ops",
        help="schema that holds event logs; personal dev schemas ending in _<ops-schema> count too",
    )
    parser.add_argument(
        "--catalog-prefix",
        default="",
        help="collect from catalogs starting with this (<env>_); empty = every catalog the identity reads",
    )
    parser.add_argument(
        "--overlap-minutes", type=int, default=60, help="re-read margin before the stored mark (0 = none)"
    )
    return parser.parse_args(argv)


def results_table_of(args: argparse.Namespace) -> str:
    return qualified(args.catalog, args.schema, RESULTS_TABLE)


def watermark_table_of(args: argparse.Namespace) -> str:
    return qualified(args.catalog, args.schema, WATERMARK_TABLE)


def overlap_of(args: argparse.Namespace) -> dt.timedelta | None:
    return dt.timedelta(minutes=args.overlap_minutes) if args.overlap_minutes else None


def find_event_logs(tables: DataFrame, ops_schema: str, catalog_prefix: str) -> list[str]:
    """Qualified names of the event log tables among `tables` (rows of information_schema.tables).

    An event log is a table named `*_event_log` in the ops schema, or in a personal dev schema
    whose name ends in `_<ops schema>` (dev_<user>_<product>_ops). Views are skipped: one over an
    event log would count its events a second time.
    """
    schema = F.col("table_schema")
    found = tables.where(
        (F.col("table_type") != F.lit("VIEW"))
        & F.col("table_name").endswith(EVENT_LOG_SUFFIX)
        & ((schema == F.lit(ops_schema)) | schema.endswith(f"_{ops_schema}"))
        & F.col("table_catalog").startswith(catalog_prefix)
    )
    rows = found.select("table_catalog", "table_schema", "table_name").collect()  # tens of tables
    return sorted(qualified(r.table_catalog, r.table_schema, r.table_name) for r in rows)


def increment(
    events: DataFrame, event_log: str, stored_high: str | None, overlap: dt.timedelta | None
) -> tuple[WatermarkWindow, DataFrame] | None:
    """The window of `flow_progress` events to collect now and its expectation results.

    None when the event log has no progress event after `stored_high`. The window's high mark is
    the newest progress event, with or without data quality: every event up to it has been read.
    """
    progress = events.where(F.col("event_type") == "flow_progress")
    newer = progress if stored_high is None else progress.where(F.col("timestamp") > F.to_timestamp(F.lit(stored_high)))
    # The mark is formatted by Spark, in the session time zone the filters below also use.
    newest = newer.agg(F.date_format(F.max("timestamp"), _SPARK_TS_FORMAT)).first()[0]
    window = next_window(stored_high, newest, "timestamp", overlap)
    if window is None:
        return None
    in_window = progress.where(F.col("timestamp") <= F.to_timestamp(F.lit(window.high)))
    if window.low is not None:
        in_window = in_window.where(F.col("timestamp") > F.to_timestamp(F.lit(window.low)))
    results = expectation_results(in_window).withColumn("event_log", F.lit(event_log))
    return window, results.select(*RESULT_TABLE_COLUMNS)


def ensure_results_table(spark: Any, target: str) -> None:
    """Create the results table if needed: the DQ views read it even before any pipeline reported."""
    spark.sql(
        f"CREATE TABLE IF NOT EXISTS {target} ({_RESULTS_DDL}) CLUSTER BY AUTO "
        "COMMENT 'Expectation results of every pipeline, from the published event logs (src/jobs/dq_collector.py)'"
    )


def merge_results(spark: Any, results: DataFrame, target: str, window: WatermarkWindow) -> None:
    """Insert the results the target does not have yet.

    The lower bound limits the match to the window's time range, so Delta reads only the target
    files of that range; a re-read event has the same time as its first copy, inside the range.
    """
    results.createOrReplaceTempView(_INCREMENT_VIEW)
    since = "" if window.low is None else "AND t.event_time > CAST(:since AS TIMESTAMP) "
    columns = ", ".join((*RESULT_TABLE_COLUMNS, "collected_at"))
    values = ", ".join((*(f"s.{c}" for c in RESULT_TABLE_COLUMNS), "current_timestamp()"))
    spark.sql(
        f"MERGE INTO {target} AS t USING {_INCREMENT_VIEW} AS s "
        "ON t.event_log = s.event_log AND t.event_id = s.event_id AND t.dataset <=> s.dataset "
        f"AND t.expectation = s.expectation {since}"
        f"WHEN NOT MATCHED THEN INSERT ({columns}) VALUES ({values})",
        args=None if window.low is None else {"since": window.low},
    )


def collect_all(
    spark: Any,
    event_logs: Sequence[str],
    store: WatermarkStore,
    target: str,
    overlap: dt.timedelta | None,
    read: Callable[[str], DataFrame] | None = None,
) -> dict[str, WatermarkWindow | None]:
    """Collect every event log; the window read per event log (None = nothing new).

    One event log that cannot be read (dropped, or no longer readable by this identity) must not
    stop the others: its error is logged, the rest are collected, and the run fails at the end
    naming it, so the on-call sees it and its watermark stays where it was.
    """
    read = read or spark.read.table
    ensure_results_table(spark, target)
    windows: dict[str, WatermarkWindow | None] = {}
    failed: list[str] = []
    for event_log in event_logs:
        try:
            found = increment(read(event_log), event_log, store.get(event_log), overlap)
            if found is not None:
                window, results = found
                merge_results(spark, results, target, window)
                store.set(event_log, window.high)  # only after the MERGE
            windows[event_log] = found[0] if found else None
            log_event(_LOG, "dq_event_log_collected", event_log=event_log, window=found and vars(found[0]))
        except Exception as error:  # noqa: BLE001 - isolate one event log: logged here, the run fails below
            failed.append(event_log)
            log_event(_LOG, "dq_event_log_failed", event_log=event_log, error=str(error)[:1000])
    if failed:
        raise RuntimeError(f"could not collect {len(failed)} event log(s): {', '.join(failed)}")
    return windows


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.getOrCreate()
    # Watermarks are stored as timestamp text written and parsed in the session time zone: one fixed
    # zone keeps them comparable between runs (and free of the repeated hour of a DST change).
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    event_logs = find_event_logs(spark.table(INFORMATION_SCHEMA_TABLES), args.ops_schema, args.catalog_prefix)
    log_event(_LOG, "dq_event_logs_found", count=len(event_logs), catalog_prefix=args.catalog_prefix)
    store = DeltaWatermarkStore(
        spark,
        watermark_table_of(args),
        comment="High marks of the DQ collector per event log (src/jobs/dq_collector.py)",
    )
    collect_all(spark, event_logs, store, results_table_of(args), overlap_of(args))


if __name__ == "__main__":
    main()

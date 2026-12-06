"""src/jobs/dq_collector.py: expectation results of every published event log, collected incrementally."""

from __future__ import annotations

import datetime as dt
import json

import pytest
from pyspark.sql import functions as F

from dataplatform.ingestion.jdbc.extract import MemoryWatermarkStore
from dataplatform.ingestion.jdbc.watermark import WatermarkWindow
from recording_session import RecordingSession

EVENT_LOG_SCHEMA = (
    "id string, timestamp string, event_type string, "
    "origin struct<pipeline_id:string, pipeline_name:string, update_id:string, flow_name:string>, details string"
)
TABLES_SCHEMA = "table_catalog string, table_schema string, table_name string, table_type string"
EVENT_LOG = "test_sales.ops.orders_pipeline_event_log"
RESULTS = "test_platform.observability.dq_expectation_results"
OVERLAP = dt.timedelta(minutes=10)


def _progress(event_id, at, update, failed):
    """A flow_progress event of the orders flow with two expectations (`failed` records fail has_key)."""
    expectations = [
        {"name": "has_key", "dataset": "orders", "passed_records": 100 - failed, "failed_records": failed},
        {"name": "known_currency", "dataset": "orders", "passed_records": 100, "failed_records": 0},
    ]
    details = {"flow_progress": {"status": "RUNNING", "data_quality": {"expectations": expectations}}}
    return (event_id, at, "flow_progress", ("p1", "orders", update, "orders"), json.dumps(details))


def _events(spark, rows):
    return spark.createDataFrame(rows, EVENT_LOG_SCHEMA).withColumn("timestamp", F.to_timestamp("timestamp"))


@pytest.fixture(scope="module")
def job(job_module):
    return job_module("dq_collector")


@pytest.fixture(scope="module")
def events(spark):
    return _events(
        spark,
        [
            _progress("e1", "2026-12-01 10:00:00", "u1", failed=3),
            _progress("e2", "2026-12-01 10:05:00", "u1", failed=1),
            # A progress event without data quality still moves the watermark: it was read.
            ("e3", "2026-12-01 10:06:00", "flow_progress", ("p1", "orders", "u1", "orders"), "{}"),
            ("e4", "2026-12-01 10:07:00", "update_progress", ("p1", "orders", "u1", None), "{}"),
            _progress("e5", "2026-12-01 11:00:00", "u2", failed=0),
        ],
    )


def test_finds_the_event_logs_of_this_environment(spark, job):
    tables = spark.createDataFrame(
        [
            ("test_sales", "ops", "orders_pipeline_event_log", "MANAGED"),
            ("test_reference", "ops", "reference_s01_files_event_log", "MANAGED"),
            ("test_sales", "ops", "orders_run_audit", "MANAGED"),  # not an event log
            ("test_sales", "gold", "orders_event_log", "MANAGED"),  # not in an ops schema
            ("test_sales", "shops", "x_event_log", "MANAGED"),  # "shops" is not an ops schema either
            ("prod_sales", "ops", "orders_pipeline_event_log", "MANAGED"),  # another environment
            # A view over an event log would count its events a second time.
            ("test_sales", "ops", "orders_failures_event_log", "VIEW"),
        ],
        TABLES_SCHEMA,
    )
    assert job.find_event_logs(tables, ops_schema="ops", catalog_prefix="test_") == [
        "test_reference.ops.reference_s01_files_event_log",
        "test_sales.ops.orders_pipeline_event_log",
    ]


def test_dev_finds_event_logs_in_personal_ops_schemas(spark, job):
    """In dev, bundles publish event logs to personal schemas (dev_<user>_<product>_ops)."""
    tables = spark.createDataFrame(
        [("dev_reference", "dev_jane_doe_reference_ops", "reference_s01_files_event_log", "MANAGED")], TABLES_SCHEMA
    )
    assert job.find_event_logs(tables, ops_schema="ops", catalog_prefix="dev_") == [
        "dev_reference.dev_jane_doe_reference_ops.reference_s01_files_event_log"
    ]


def test_first_collection_reads_every_progress_event(job, events):
    window, results = job.increment(events, EVENT_LOG, stored_high=None, overlap=OVERLAP)

    assert window == WatermarkWindow(None, "2026-12-01 11:00:00.000000")
    rows = sorted((r.event_id, r.expectation, r.failed_records) for r in results.collect())
    assert rows == [
        ("e1", "has_key", 3),
        ("e1", "known_currency", 0),
        ("e2", "has_key", 1),
        ("e2", "known_currency", 0),
        ("e5", "has_key", 0),
        ("e5", "known_currency", 0),
    ]
    assert {r.event_log for r in results.collect()} == {EVENT_LOG}
    assert list(results.columns) == list(job.RESULT_TABLE_COLUMNS)


def test_next_collection_rereads_only_the_overlap(job, events):
    window, results = job.increment(events, EVENT_LOG, stored_high="2026-12-01 10:06:00.000000", overlap=OVERLAP)

    # Ten minutes before the stored mark: events committed late with an older time are not missed.
    assert window == WatermarkWindow("2026-12-01 09:56:00.000000", "2026-12-01 11:00:00.000000")
    assert sorted({r.event_id for r in results.collect()}) == ["e1", "e2", "e5"]


def test_nothing_new_since_the_last_collection(job, events):
    assert job.increment(events, EVENT_LOG, stored_high="2026-12-01 11:00:00.000000", overlap=OVERLAP) is None


def test_merge_inserts_only_results_not_collected_yet(spark, job, events):
    session = RecordingSession(spark)
    window, results = job.increment(events, EVENT_LOG, stored_high="2026-12-01 10:06:00.000000", overlap=OVERLAP)

    job.merge_results(session, results, RESULTS, window)

    (merge,) = session.statements
    assert merge.startswith(f"MERGE INTO {RESULTS} AS t USING _dq_increment AS s ")
    assert (
        "ON t.event_log = s.event_log AND t.event_id = s.event_id AND t.dataset <=> s.dataset "
        "AND t.expectation = s.expectation AND t.event_time > CAST(:since AS TIMESTAMP) "
    ) in merge
    assert "WHEN NOT MATCHED THEN INSERT" in merge and "WHEN MATCHED" not in merge.replace("NOT MATCHED", "")
    assert "current_timestamp()" in merge  # collected_at
    assert session.args[0] == {"since": "2026-12-01 09:56:00.000000"}
    assert spark.table("_dq_increment").count() == 6


def test_first_merge_has_no_lower_bound(spark, job, events):
    session = RecordingSession(spark)
    window, results = job.increment(events, EVENT_LOG, stored_high=None, overlap=OVERLAP)

    job.merge_results(session, results, RESULTS, window)

    assert ":since" not in session.statements[0]
    assert session.args[0] is None


def test_collect_all_moves_each_watermark_after_its_merge(spark, job, events):
    session, store = RecordingSession(spark), MemoryWatermarkStore()
    windows = job.collect_all(session, [EVENT_LOG], store, RESULTS, OVERLAP, read=lambda name: events)

    assert windows == {EVENT_LOG: WatermarkWindow(None, "2026-12-01 11:00:00.000000")}
    assert store.marks == {EVENT_LOG: "2026-12-01 11:00:00.000000"}
    assert [s.split(" (")[0] for s in session.statements] == [
        f"CREATE TABLE IF NOT EXISTS {RESULTS}",
        (
            f"MERGE INTO {RESULTS} AS t USING _dq_increment AS s ON t.event_log = s.event_log "
            "AND t.event_id = s.event_id AND t.dataset <=> s.dataset AND t.expectation = s.expectation "
            "WHEN NOT MATCHED THEN INSERT"
        ),
    ]

    # A second run finds nothing new and writes nothing.
    again = RecordingSession(spark)
    assert job.collect_all(again, [EVENT_LOG], store, RESULTS, OVERLAP, read=lambda name: events) == {EVENT_LOG: None}
    assert not [s for s in again.statements if not s.startswith("CREATE TABLE IF NOT EXISTS")]


def test_the_results_table_exists_even_without_event_logs(spark, job):
    """The DQ views are created after collect: they need the table on a platform with no pipelines yet."""
    session = RecordingSession(spark)
    assert job.collect_all(session, [], MemoryWatermarkStore(), RESULTS, OVERLAP) == {}
    (create,) = session.statements
    assert create.startswith(f"CREATE TABLE IF NOT EXISTS {RESULTS} (")
    assert "CLUSTER BY AUTO" in create
    for column in (*job.RESULT_TABLE_COLUMNS, "collected_at"):
        assert f"{column} " in create


def test_a_broken_event_log_does_not_stop_the_others(spark, job, events):
    broken = "test_sales.ops.dropped_pipeline_event_log"

    def read(name):
        if name == broken:
            raise RuntimeError("TABLE_OR_VIEW_NOT_FOUND")
        return events

    session, store = RecordingSession(spark), MemoryWatermarkStore()
    with pytest.raises(RuntimeError, match=f"1 event log.*{broken}"):
        job.collect_all(session, [broken, EVENT_LOG], store, RESULTS, OVERLAP, read=read)
    assert store.marks == {EVENT_LOG: "2026-12-01 11:00:00.000000"}  # collected despite the failure


def test_arguments_name_the_platform_tables(job):
    args = job.parse_args(
        ["--catalog=test_platform", "--schema=observability", "--ops-schema=ops", "--catalog-prefix=test_"]
    )
    assert job.results_table_of(args) == RESULTS
    assert job.watermark_table_of(args) == "test_platform.observability.dq_collector_watermarks"
    assert job.overlap_of(args) == dt.timedelta(minutes=60)  # default
    assert job.overlap_of(job.parse_args(["--catalog=c", "--schema=s", "--overlap-minutes=0"])) is None

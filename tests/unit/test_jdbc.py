"""dataplatform.ingestion.jdbc: watermark windows, pushed-down SQL, and a real extract against Derby.

PySpark ships the Apache Derby JDBC driver, so the extract test reads from an in-memory Derby
database through Spark's JDBC source: the same code path as SQL Server or Oracle, no server needed.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from dataplatform.ingestion.jdbc import watermark as wm
from dataplatform.ingestion.jdbc.extract import DeltaWatermarkStore, JdbcSource, MemoryWatermarkStore, extract_increment
from recording_session import RecordingSession


def test_identifiers_reject_injection():
    assert wm.check_identifier("dbo.SalesOrder") == "dbo.SalesOrder"
    for bad in ["orders; DROP TABLE x", "a b", "[dbo].[x]", '"x"', "1abc", "x--", ""]:
        with pytest.raises(ValueError):
            wm.check_identifier(bad)


def test_normalize_and_literal():
    assert wm.normalize(dt.datetime(2026, 1, 2, 3, 4, 5, 123456), "timestamp") == "2026-01-02 03:04:05.123456"
    assert wm.normalize("2026-01-02T03:04:05Z", "timestamp") == "2026-01-02 03:04:05.000000"
    assert wm.normalize("2026-01-02T05:04:05+02:00", "timestamp") == "2026-01-02 03:04:05.000000"
    assert wm.normalize(42, "integer") == "42"
    assert wm.literal("2026-01-02 03:04:05.123456", "timestamp") == "{ts '2026-01-02 03:04:05.123'}"
    assert wm.literal("42", "integer") == "42"


def test_next_window():
    assert wm.next_window(None, None, "timestamp") is None  # empty source
    assert wm.next_window(None, 10, "integer") == wm.WatermarkWindow(None, "10")
    assert wm.next_window("10", 10, "integer") is None  # nothing new
    assert wm.next_window("10", 9, "integer") is None  # source went back (restore): never re-read silently
    assert wm.next_window("10", 15, "integer", overlap=3) == wm.WatermarkWindow("7", "15")
    window = wm.next_window("2026-01-01 00:10:00.000000", "2026-01-01 01:00:00", "timestamp", dt.timedelta(minutes=5))
    assert window == wm.WatermarkWindow("2026-01-01 00:05:00.000000", "2026-01-01 01:00:00.000000")
    # Integer comparison is numeric, not textual ("9" > "10" as text).
    assert wm.next_window("9", 10, "integer") == wm.WatermarkWindow("9", "10")


def test_build_query_is_a_derived_table():
    first = wm.build_query("dbo.orders", [], "modified_at", wm.WatermarkWindow(None, "5"), "integer")
    assert first == "(SELECT * FROM dbo.orders WHERE modified_at <= 5) src"
    later = wm.build_query("dbo.orders", ["id", "qty"], "rv", wm.WatermarkWindow("2", "5"), "integer")
    assert later == "(SELECT id, qty FROM dbo.orders WHERE rv > 2 AND rv <= 5) src"
    with pytest.raises(ValueError):
        wm.build_query("dbo.orders", ["id; --"], "rv", wm.WatermarkWindow(None, "5"), "integer")
    assert wm.max_query("dbo.orders", "rv") == "(SELECT MAX(rv) AS high_mark FROM dbo.orders) m"


def test_partition_options():
    assert wm.partition_options("id", 1, 1000, 4) == {
        "partitionColumn": "id",
        "lowerBound": "1",
        "upperBound": "1000",
        "numPartitions": "4",
    }
    with pytest.raises(ValueError):
        wm.partition_options("id", 10, 1, 4)


DERBY_DRIVER = "org.apache.derby.iapi.jdbc.AutoloadedDriver"


@pytest.fixture
def derby_orders(spark):
    """An ORDERS table in a fresh in-memory Derby database inside the local Spark server."""
    url = f"jdbc:derby:memory:src_{uuid.uuid4().hex[:8]};create=true"

    def load(rows):
        (
            spark.createDataFrame(rows, "ORDER_ID int, QTY int, MODIFIED_AT timestamp_ntz")
            .write.format("jdbc")
            .option("url", url)
            .option("driver", DERBY_DRIVER)
            .option("dbtable", "ORDERS")
            .mode("append")
            .save()
        )

    return url, load


def test_extract_increment_reads_only_new_rows(spark, derby_orders):
    url, load = derby_orders
    t = dt.datetime(2026, 1, 1, 8, 0, 0)
    load([(1, 5, t), (2, 7, t + dt.timedelta(minutes=1))])

    source = JdbcSource(
        url=url,
        table="ORDERS",
        watermark_column="MODIFIED_AT",
        source_system="erp",
        options={"driver": DERBY_DRIVER},
        partitioning=("ORDER_ID", 1, 100, 2),
    )
    store = MemoryWatermarkStore()
    batches: list[list] = []

    def write(df):
        batches.append(sorted(df.select("ORDER_ID", "_source_system", "_load_id").collect()))

    first = extract_increment(spark, source, store, write, load_id="run-1")
    assert first == wm.WatermarkWindow(None, "2026-01-01 08:01:00.000000")
    assert [r.ORDER_ID for r in batches[0]] == [1, 2]
    assert {(r._source_system, r._load_id) for r in batches[0]} == {("erp", "run-1")}
    assert store.marks == {"erp.ORDERS": "2026-01-01 08:01:00.000000"}

    assert extract_increment(spark, source, store, write) is None  # nothing new: no write
    assert len(batches) == 1

    load([(2, 9, t + dt.timedelta(minutes=5)), (3, 1, t + dt.timedelta(minutes=6))])
    extract_increment(spark, source, store, write, load_id="run-2")
    assert [r.ORDER_ID for r in batches[1]] == [2, 3]  # the update of order 2 and the new order 3
    assert store.marks["erp.ORDERS"] == "2026-01-01 08:06:00.000000"


def test_failed_write_keeps_the_watermark(spark, derby_orders):
    url, load = derby_orders
    load([(1, 5, dt.datetime(2026, 1, 1))])
    source = JdbcSource(url=url, table="ORDERS", watermark_column="MODIFIED_AT", options={"driver": DERBY_DRIVER})
    store = MemoryWatermarkStore()

    def broken(df):
        raise RuntimeError("target unavailable")

    with pytest.raises(RuntimeError):
        extract_increment(spark, source, store, broken)
    assert store.marks == {}  # the next run reads the same window again (at-least-once)


def test_delta_watermark_store_upserts_one_row_per_key(spark):
    session = RecordingSession(spark)
    DeltaWatermarkStore(session, "test_reference.ops.jdbc_watermarks").set(
        "erp.ORDER_LINES", "2026-01-05 08:03:00.000000"
    )
    create, merge = session.statements
    assert create.startswith("CREATE TABLE IF NOT EXISTS test_reference.ops.jdbc_watermarks ")
    assert "COMMENT 'High marks of incremental JDBC extracts (dataplatform.ingestion.jdbc)'" in create
    assert "ON t.source_key = s.source_key" in merge
    # Values travel as named parameters, never inside the SQL text.
    assert ":source_key AS source_key, :high_mark AS high_mark" in merge
    assert "erp.ORDER_LINES" not in merge
    assert session.args[1] == {"source_key": "erp.ORDER_LINES", "high_mark": "2026-01-05 08:03:00.000000"}


def test_delta_watermark_store_describes_its_table(spark):
    """Other incremental readers (the DQ collector) keep their marks the same way, in their own table."""
    session = RecordingSession(spark)
    store = DeltaWatermarkStore(session, "p.observability.dq_collector_watermarks", comment="Collected event logs")
    store.set("c.ops.x_event_log", "2026-12-01 10:00:00.000000")
    assert "COMMENT 'Collected event logs'" in session.statements[0]

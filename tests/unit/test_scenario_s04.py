"""Scenario 4 (src/pipelines/s04_streaming): Event Hubs (Kafka endpoint) to 5-minute cooler windows."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import fake_dp
from skips import needs_local_file_writes

PIPELINE_ROOT = Path(__file__).resolve().parents[2] / "src" / "pipelines" / "s04_streaming"
CONFIGURATION = {
    "bronze_schema": "bronze_events",
    "eventhubs_namespace": "evhns-telemetry-test",
    "eventhubs_name": "cooler-telemetry",
    "service_credential": "test_eventhubs_reader",
}


@pytest.fixture(scope="module")
def telemetry(scenario_module):
    return scenario_module("s04_streaming", "telemetry")


def test_kafka_options_use_the_service_credential_and_no_secrets(telemetry):
    options = telemetry.kafka_options("evhns-telemetry-test", "cooler-telemetry", "test_eventhubs_reader")
    assert options["kafka.bootstrap.servers"] == "evhns-telemetry-test.servicebus.windows.net:9093"
    assert options["subscribe"] == "cooler-telemetry"
    assert options["databricks.serviceCredential"] == "test_eventhubs_reader"
    # The service credential replaces SASL: setting these as well breaks the connection.
    assert not [k for k in options if k.startswith("kafka.sasl") or k == "kafka.security.protocol"]


def _event(cooler, minute, temperature, door_open=False):
    return json.dumps(
        {
            "cooler_id": cooler,
            "outlet_id": "O001",
            "reading_at": f"2026-01-05T08:{minute:02d}:00Z",
            "temperature_c": temperature,
            "door_open": door_open,
        }
    )


@pytest.fixture(scope="module")
def readings(spark, telemetry):
    bronze = spark.createDataFrame(
        [
            (_event("C1", 1, 4.0),),
            (_event("C1", 3, 6.0, door_open=True),),
            (_event("C1", 4, 5.0),),
            (_event("C1", 6, 9.5, door_open=True),),  # next window
            (_event("C2", 2, 3.0),),
            ("{broken",),
        ],
        "value STRING",
    )
    return telemetry.parse_readings(bronze)


def test_events_are_parsed_and_keep_the_bronze_columns(readings):
    rows = readings.selectExpr("cooler_id", "temperature_c", "door_open", "value").collect()
    assert {r.cooler_id for r in rows} == {"C1", "C2", None}  # the broken event has no key: the view drops it
    assert sorted(r.temperature_c for r in rows if r.cooler_id == "C1") == [4.0, 5.0, 6.0, 9.5]
    assert all(r.value for r in rows)


def test_five_minute_windows_per_cooler(readings, telemetry):
    windows = telemetry.temperature_windows(readings.where("cooler_id IS NOT NULL"))
    rows = {
        (r.cooler_id, r.window): r
        for r in windows.selectExpr(
            "*", "concat(date_format(window_start, 'HH:mm'), '-', date_format(window_end, 'HH:mm')) AS window"
        ).collect()
    }
    first = rows[("C1", "08:00-08:05")]
    assert (first.readings, first.door_open_readings) == (3, 1)
    assert (first.avg_temperature_c, first.max_temperature_c) == (5.0, 6.0)
    assert rows[("C1", "08:05-08:10")].max_temperature_c == 9.5
    assert set(rows) == {("C1", "08:00-08:05"), ("C1", "08:05-08:10"), ("C2", "08:00-08:05")}


def test_readings_dated_ahead_of_the_event_hub_are_dropped(spark, telemetry):
    """One cooler with a clock in the future would move the shared watermark and drop everyone's readings."""
    name, constraint = telemetry.CLOCK_RULE
    rows = spark.createDataFrame(
        [("C1", "2026-01-05 08:01:00"), ("C2", "2026-01-05 08:04:59"), ("C3", "2026-01-05 09:00:00")],
        "cooler_id string, reading_at string",
    ).selectExpr(
        "cooler_id", "CAST(reading_at AS TIMESTAMP) AS reading_at", "TIMESTAMP'2026-01-05 08:00:00' AS enqueued_at"
    )
    assert name == "reading_not_ahead_of_hub"
    assert sorted(r.cooler_id for r in rows.where(constraint).collect()) == ["C1", "C2"]


def _bronze_line(cooler, reading_at, enqueued_at):
    """One bronze row as JSON: the Kafka payload in `value`, the Event Hubs receive time beside it."""
    payload = {
        "cooler_id": cooler,
        "outlet_id": "O001",
        "reading_at": f"2026-01-05T{reading_at}:00Z",
        "temperature_c": 4.0,
        "door_open": False,
    }
    return json.dumps({"value": json.dumps(payload), "enqueued_at": f"2026-01-05T{enqueued_at}:00Z"})


# (cooler, reading_at, enqueued_at) per pipeline update. Each update is one micro-batch, and a
# batch drops readings older than the watermark the batch before it ended with (Spark 3.4+), so
# the late reading comes two updates after the reading that moved the watermark past its window.
# The result is the same whether or not Spark adds a no-data batch after an update.
STREAM_UPDATES = [
    # 1: readings up to 08:16 move the watermark to 08:06 (10 minutes lateness). C9's clock runs an
    # hour ahead of the Event Hub.
    [
        ("C1", "08:01", "08:01"),
        ("C1", "08:03", "08:03"),
        ("C2", "08:02", "08:02"),
        ("C9", "09:30", "08:04"),
        ("C1", "08:16", "08:16"),
    ],
    # 2: the 08:00-08:05 windows are written (their end is before the watermark).
    [("C2", "08:12", "08:12")],
    # 3: 08:04 belongs to a written window (late: dropped); 08:07 to the open 08:05-08:10 window;
    # 08:30 moves the watermark to 08:20.
    [("C1", "08:04", "08:17"), ("C1", "08:07", "08:18"), ("C1", "08:30", "08:30")],
    # 4: the windows up to 08:20 are written; 08:30-08:35 stays open.
    [("C1", "08:31", "08:31")],
]


def _stream_windows(spark, telemetry, tmp_path, keep: str) -> dict[tuple[str, str], int]:
    """Run STREAM_UPDATES through the windows as pipeline updates do: availableNow, one checkpoint."""
    landing, output, checkpoint = tmp_path / "landing", tmp_path / "windows", tmp_path / "checkpoint"
    landing.mkdir()
    for number, batch in enumerate(STREAM_UPDATES, 1):
        lines = [_bronze_line(*reading) for reading in batch]
        (landing / f"batch_{number}.json").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        bronze = spark.readStream.format("json").schema("value STRING, enqueued_at TIMESTAMP").load(landing.as_posix())
        windows = telemetry.temperature_windows(telemetry.parse_readings(bronze).where(keep))
        query = (
            windows.writeStream.format("parquet")
            .outputMode("append")
            .option("checkpointLocation", checkpoint.as_posix())
            .trigger(availableNow=True)
            .start(output.as_posix())
        )
        query.awaitTermination()

    rows = spark.read.parquet(output.as_posix()).selectExpr(
        "cooler_id", "date_format(window_start, 'HH:mm') AS start", "readings"
    )
    return {(r.cooler_id, r.start): r.readings for r in rows.collect()}


# The pipeline's expectations drop these rows before the aggregation; the tests filter the same way.
REQUIRED = "cooler_id IS NOT NULL AND reading_at IS NOT NULL"


@needs_local_file_writes
def test_stream_updates_drop_late_readings_and_ignore_clocks_ahead(spark, telemetry, tmp_path):
    windows = _stream_windows(spark, telemetry, tmp_path, f"{REQUIRED} AND ({telemetry.CLOCK_RULE[1]})")
    assert windows == {
        ("C1", "08:00"): 2,  # not 3: the 08:04 reading arrived after its window was written
        ("C2", "08:00"): 1,
        ("C1", "08:05"): 1,
        ("C2", "08:10"): 1,
        ("C1", "08:15"): 1,
    }


@needs_local_file_writes
def test_without_the_clock_rule_one_cooler_ahead_loses_everyone_s_readings(spark, telemetry, tmp_path):
    """C9 moves the shared watermark to 09:20 in update 1: every later reading is "late"."""
    windows = _stream_windows(spark, telemetry, tmp_path, REQUIRED)
    assert ("C1", "08:05") not in windows  # the 08:07 reading of update 3 was dropped
    assert windows[("C1", "08:00")] == 2


def test_pipeline_graph():
    graph = fake_dp.load(PIPELINE_ROOT, CONFIGURATION)
    assert {name: d.kind for name, d in graph.datasets.items()} == {
        "bronze_events.s04_cooler_events": "table",
        "s04_cooler_readings": "temporary_view",
        "s04_cooler_temperature_5min": "table",
    }
    assert {(a, n) for a, n, _ in graph.datasets["s04_cooler_readings"].expectations} == {
        ("drop", "has_cooler_id"),
        ("drop", "has_reading_time"),
        ("drop", "reading_not_ahead_of_hub"),
        ("warn", "plausible_temperature"),
    }
    assert graph.conf_keys == set(CONFIGURATION)

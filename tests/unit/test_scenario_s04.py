"""Scenario 4 (src/pipelines/s04_streaming): Event Hubs (Kafka endpoint) to 5-minute cooler windows."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import fake_dp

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

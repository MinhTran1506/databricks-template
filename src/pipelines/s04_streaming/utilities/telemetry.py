"""Cooler telemetry: Kafka options for Event Hubs, event parsing and 5-minute windows.

Smart coolers in outlets send a reading every minute (temperature, door state) to an Event Hub.
Pure functions here, so the pipeline files stay declarations and the logic is unit-tested.
"""

from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

READING_FIELDS = "cooler_id STRING, outlet_id STRING, reading_at TIMESTAMP, temperature_c DOUBLE, door_open BOOLEAN"
WINDOW = "5 minutes"
# How late a reading may arrive and still count in its window. A window is written once a reading
# this much past its end has been seen; later readings for it are dropped (and not counted).
LATENESS = "10 minutes"
# The watermark follows the devices' clocks (`reading_at`) and is one for the whole stream: a single
# cooler whose clock runs ahead would move it forward and get every other cooler's readings dropped
# as late. Readings dated after the Event Hub received them (plus a margin for clock drift) are
# rejected before the windows; `enqueued_at` is the Event Hubs clock, one for all devices.
CLOCK_RULE = ("reading_not_ahead_of_hub", "reading_at <= enqueued_at + INTERVAL 5 MINUTES")


def kafka_options(namespace: str, event_hub: str, service_credential: str) -> dict[str, str]:
    """Options of the Kafka source for an Event Hubs namespace, authenticated by a UC service credential.

    The service credential (Terraform layer 30 `service_credentials`, on the access connector's
    managed identity with the "Azure Event Hubs Data Receiver" role) replaces the SASL connection
    string: no secret anywhere. Do not add `kafka.sasl.*` or `kafka.security.protocol` options.
    """
    return {
        "kafka.bootstrap.servers": f"{namespace}.servicebus.windows.net:9093",
        "subscribe": event_hub,
        "databricks.serviceCredential": service_credential,
        # First update: everything the Event Hub still retains. Afterwards the checkpoint decides.
        "startingOffsets": "earliest",
        # Retention can expire events the stream has not read (pipeline paused too long): log a
        # warning and continue, instead of failing every update until a full refresh.
        "failOnDataLoss": "false",
    }


def parse_readings(bronze: DataFrame) -> DataFrame:
    """Typed readings first, then every bronze column (raw value, Kafka metadata, audit columns)."""
    reading = F.from_json(F.col("value"), READING_FIELDS)
    return bronze.select(
        reading["cooler_id"].alias("cooler_id"),
        reading["outlet_id"].alias("outlet_id"),
        reading["reading_at"].alias("reading_at"),
        reading["temperature_c"].alias("temperature_c"),
        reading["door_open"].alias("door_open"),
        *bronze.columns,
    )


def temperature_windows(readings: DataFrame) -> DataFrame:
    """Readings, average and maximum temperature and door-open readings per cooler and 5-minute window.

    The watermark bounds the streaming state: the aggregation forgets a window once the watermark
    passes its end, and the window is then appended to the target, final.
    """
    windowed = (
        readings.withWatermark("reading_at", LATENESS)
        .groupBy(F.window("reading_at", WINDOW).alias("window"), "cooler_id", "outlet_id")
        .agg(
            F.count(F.lit(1)).alias("readings"),
            F.round(F.avg("temperature_c"), 2).alias("avg_temperature_c"),
            F.max("temperature_c").alias("max_temperature_c"),
            # Readings with the door open (one per minute), not door openings: a door left open for
            # three minutes counts 3.
            F.count_if(F.col("door_open")).alias("door_open_readings"),
        )
    )
    return windowed.select(
        F.col("window.start").alias("window_start"),
        F.col("window.end").alias("window_end"),
        "cooler_id",
        "outlet_id",
        "readings",
        "avg_temperature_c",
        "max_temperature_c",
        "door_open_readings",
    )

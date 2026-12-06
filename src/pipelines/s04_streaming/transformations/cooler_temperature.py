"""Scenario 4 silver: typed readings and 5-minute temperature windows per cooler.

The windows table is append-only: each window is written once, when the watermark passes it
(utilities/telemetry.py), so the newest windows appear one window plus the lateness later. A view
that needs the last minutes before their window closes reads bronze.
"""

from pyspark import pipelines as dp
from utilities.telemetry import CLOCK_RULE, parse_readings, temperature_windows

from dataplatform.common.config import setting

BRONZE_TABLE = f"{setting(spark, 'bronze_schema')}.s04_cooler_events"


@dp.temporary_view(name="s04_cooler_readings")
@dp.expect_all_or_drop(
    {
        "has_cooler_id": "cooler_id IS NOT NULL",
        "has_reading_time": "reading_at IS NOT NULL",
        CLOCK_RULE[0]: CLOCK_RULE[1],
    }
)
# A cooler reporting outside this range is broken or misconfigured: count it, keep it for diagnosis.
@dp.expect("plausible_temperature", "temperature_c BETWEEN -30 AND 40")
def s04_cooler_readings():
    return parse_readings(spark.readStream.table(BRONZE_TABLE))


@dp.table(
    name="s04_cooler_temperature_5min",
    cluster_by_auto=True,
    comment="Readings, average and maximum temperature and door-open readings per cooler and 5-minute window.",
)
def s04_cooler_temperature_5min():
    return temperature_windows(spark.readStream.table("s04_cooler_readings"))

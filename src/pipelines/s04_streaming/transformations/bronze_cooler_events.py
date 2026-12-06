"""Scenario 4 bronze: every cooler event of the Event Hub, as received, with its Kafka metadata."""

from pyspark import pipelines as dp
from pyspark.sql import functions as F
from utilities.telemetry import kafka_options

from dataplatform.common.audit import add_audit_columns
from dataplatform.common.config import setting

BRONZE_SCHEMA = setting(spark, "bronze_schema")
OPTIONS = kafka_options(
    setting(spark, "eventhubs_namespace"),
    setting(spark, "eventhubs_name"),
    setting(spark, "service_credential"),
)


@dp.table(
    name=f"{BRONZE_SCHEMA}.s04_cooler_events",
    cluster_by_auto=True,
    comment="Cooler telemetry events from Event Hubs (Kafka endpoint), raw payload in `value`.",
)
def s04_cooler_events():
    events = spark.readStream.format("kafka").options(**OPTIONS).load()
    # Keep the payload as text and the position in the Event Hub: partition and offset identify an
    # event exactly, so duplicates after a producer retry can be found later.
    return add_audit_columns(
        events.select(
            F.col("key").cast("string").alias("key"),
            F.col("value").cast("string").alias("value"),
            "topic",
            "partition",
            "offset",
            F.col("timestamp").alias("enqueued_at"),
        ),
        "events",
    )

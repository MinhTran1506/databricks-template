"""Stub streaming pipeline source (run continuously by the continuous job snippet)."""

from pyspark import pipelines as dp
from pyspark.sql import functions as F


@dp.table(name="example_events", comment="Example events, streamed continuously from the landing volume.")
def example_events():
    return (
        spark.readStream.format("cloudFiles")  # noqa: F821 - `spark` is provided by the pipeline runtime
        .option("cloudFiles.format", "json")
        .load(spark.conf.get("landing_path"))  # noqa: F821
        .withColumn("_ingested_at", F.current_timestamp())
    )

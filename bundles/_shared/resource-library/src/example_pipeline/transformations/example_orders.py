"""Stub pipeline source for the resource-library pipeline snippets.

Lakeflow Spark Declarative Pipelines (pyspark.pipelines): Auto Loader reads new files incrementally
from the landing volume set in the pipeline configuration.
"""

from pyspark import pipelines as dp
from pyspark.sql import functions as F


@dp.table(name="example_orders", comment="Example orders loaded incrementally from the landing volume.")
@dp.expect_or_drop("has_order_id", "order_id IS NOT NULL")
def example_orders():
    return (
        spark.readStream.format("cloudFiles")  # noqa: F821 - `spark` is provided by the pipeline runtime
        .option("cloudFiles.format", "json")
        .load(spark.conf.get("landing_path"))  # noqa: F821
        .withColumn("_ingested_at", F.current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
    )

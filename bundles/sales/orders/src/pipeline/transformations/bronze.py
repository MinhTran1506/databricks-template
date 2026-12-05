"""Bronze: landing files of crm loaded incrementally with Auto Loader (append-only, as received).

Only new files are read on each update (Auto Loader keeps the checkpoint). Columns that do not fit
the inferred schema land in `_rescued_data` instead of failing the load. Schema changes add columns
(schema evolution) and restart the stream once.
"""

from pyspark import pipelines as dp
from pyspark.sql import functions as F

# `spark` is provided by the pipeline runtime. Settings come from the pipeline `configuration`.
BRONZE_SCHEMA = spark.conf.get("bronze_schema")  # noqa: F821
LANDING_PATH = spark.conf.get("landing_path")  # noqa: F821
SOURCE_FORMAT = spark.conf.get("source_format")  # noqa: F821


@dp.table(
    name=f"{BRONZE_SCHEMA}.orders",
    comment="orders records from crm as received, one row per record and load.",
)
def bronze():
    reader = (
        spark.readStream.format("cloudFiles")  # noqa: F821
        .option("cloudFiles.format", SOURCE_FORMAT)
        .option("cloudFiles.inferColumnTypes", "true")
    )
    if SOURCE_FORMAT == "csv":
        reader = reader.option("header", "true")
    return (
        reader.load(LANDING_PATH)
        .withColumn("_ingested_at", F.current_timestamp())
        .withColumn("_source_file", F.col("_metadata.file_path"))
        # Tie-breaker for silver when two versions of a key carry the same source sequence value.
        .withColumn("_source_file_modified_at", F.col("_metadata.file_modification_time"))
    )

"""Expectation results from a pipeline event log table.

Every pipeline of the platform publishes its event log as a table (`event_log` in the bundle,
`<catalog>.ops.<product>_pipeline_event_log`). `flow_progress` events carry, per flow and update,
how many records passed or failed each expectation under
`details:flow_progress.data_quality.expectations`. The platform DQ collector
(bundles/platform-observability) gathers them from every product into one table.
"""

from __future__ import annotations

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

_EXPECTATIONS_SCHEMA = "array<struct<name:string, dataset:string, passed_records:bigint, failed_records:bigint>>"
RESULT_COLUMNS = (
    "event_time",
    "pipeline_id",
    "pipeline_name",
    "update_id",
    "flow_name",
    "dataset",
    "expectation",
    "passed_records",
    "failed_records",
)


def expectation_results(event_log: DataFrame) -> DataFrame:
    """One row per (flow progress event, expectation): passed and failed record counts."""
    expectations = F.from_json(
        F.get_json_object("details", "$.flow_progress.data_quality.expectations"), _EXPECTATIONS_SCHEMA
    )
    return (
        event_log.where(F.col("event_type") == "flow_progress")
        .withColumn("expectation_row", F.explode(expectations))  # events without data quality drop out
        .select(
            F.col("timestamp").alias("event_time"),
            F.col("origin.pipeline_id").alias("pipeline_id"),
            F.col("origin.pipeline_name").alias("pipeline_name"),
            F.col("origin.update_id").alias("update_id"),
            F.col("origin.flow_name").alias("flow_name"),
            F.col("expectation_row.dataset").alias("dataset"),
            F.col("expectation_row.name").alias("expectation"),
            F.col("expectation_row.passed_records").alias("passed_records"),
            F.col("expectation_row.failed_records").alias("failed_records"),
        )
    )

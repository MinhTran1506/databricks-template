"""Cost views of platform-observability: the cost tags of serverless usage come from the job or pipeline.

Serverless usage records carry the serverless usage policy's tags in `custom_tags`, not the tags of
the job or pipeline (Learn, usage detail tags, 2026-11-12). The views take each cost tag from the
usage record first and fall back to the latest tags of the job (`usage_metadata.job_id`) and of the
pipeline (`usage_metadata.dlt_pipeline_id`) in system.lakeflow. The test swaps exactly the four system
tables for temporary views and runs each view's query (the part after `AS`) on local Spark.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

SQL = Path(__file__).resolve().parents[2] / "bundles" / "platform-observability" / "src" / "sql"
SOURCES = {
    "system.billing.usage": "usage",
    "system.billing.list_prices": "list_prices",
    "system.lakeflow.jobs": "lakeflow_jobs",
    "system.lakeflow.pipelines": "lakeflow_pipelines",
}
TAGS = {"cost_center": "cc1", "domain": "sales", "product": "orders", "environment": "prod"}
USAGE_SCHEMA = (
    "workspace_id STRING, cloud STRING, sku_name STRING, usage_unit STRING, usage_type STRING,"
    " billing_origin_product STRING, usage_quantity DECIMAL(38,18), custom_tags MAP<STRING,STRING>,"
    " product_features STRUCT<is_serverless: BOOLEAN>,"
    " usage_metadata STRUCT<job_id: STRING, job_name: STRING, dlt_pipeline_id: STRING, warehouse_id: STRING,"
    " cluster_id: STRING, usage_policy_id: STRING, notebook_path: STRING>,"
    " identity_metadata STRUCT<run_as: STRING>"
)


def query_of(view: str) -> str:
    text = (SQL / f"{view}.sql").read_text(encoding="utf-8")
    query = text[text.index("\nAS\n") + len("\nAS\n") :].rstrip().rstrip(";")
    for table, name in SOURCES.items():
        assert table in query, f"{view} reads {table}"
        query = query.replace(table, name)
    return query


def _usage(run_as, *, workspace="ws1", tags=None, job=None, pipeline=None, quantity="2"):
    """One serverless usage record; `run_as` names the case, so each row of a view can be found."""
    return (
        workspace,
        "AZURE",
        "JOBS_SERVERLESS",
        "DBU",
        "COMPUTE_TIME",
        "JOBS",
        Decimal(quantity),
        tags or {},
        (True,),
        (job, None, pipeline, None, None, None, None),
        (run_as,),
    )


@pytest.fixture(scope="module")
def sources(spark):
    usage = [
        _usage("job", job="11"),  # tags only on the job
        _usage("pipeline", pipeline="p1"),  # tags only on the pipeline
        _usage("policy", tags={**TAGS, "product": "from_policy"}, job="11"),  # the usage's own tags win
        _usage("deleted", job="12"),  # a deleted job keeps attributing its past usage
        _usage("untagged", job="13"),  # a job without tags
        _usage("other_workspace", workspace="ws2", job="11", quantity="1"),  # job ids are per workspace
        _usage("blank", tags={"cost_center": " ", "domain": "", "product": ""}, job="11"),  # blank = missing
    ]
    spark.createDataFrame(usage, USAGE_SCHEMA).selectExpr(
        "*", "current_date() AS usage_date", "current_timestamp() AS usage_start_time"
    ).createOrReplaceTempView("usage")
    spark.sql(
        "SELECT 'JOBS_SERVERLESS' AS sku_name, 'AZURE' AS cloud, 'DBU' AS usage_unit, 'USD' AS currency_code,"
        " timestamp'2020-01-01 00:00:00' AS price_start_time, CAST(NULL AS TIMESTAMP) AS price_end_time,"
        " named_struct('default', CAST(0.5 AS DECIMAL(30, 18)),"
        "   'effective_list', named_struct('default', CAST(NULL AS DECIMAL(30, 18)))) AS pricing"
    ).createOrReplaceTempView("list_prices")
    spark.createDataFrame(
        [
            ("ws1", "11", {"product": "old"}, "2026-01-01 00:00:00", None),  # an older version of job 11
            ("ws1", "11", TAGS, "2026-02-01 00:00:00", None),  # its latest version
            ("ws1", "12", TAGS, "2026-02-01 00:00:00", "2026-03-01 00:00:00"),
            ("ws1", "13", {}, "2026-02-01 00:00:00", None),
        ],
        "workspace_id STRING, job_id STRING, tags MAP<STRING,STRING>, change_time STRING, delete_time STRING",
    ).selectExpr(
        "workspace_id",
        "job_id",
        "tags",
        "timestamp(change_time) AS change_time",
        "timestamp(delete_time) AS delete_time",
    ).createOrReplaceTempView("lakeflow_jobs")
    spark.createDataFrame(
        [("ws1", "p1", {**TAGS, "product": "orders_pipeline"}, "2026-02-01 00:00:00")],
        "workspace_id STRING, pipeline_id STRING, tags MAP<STRING,STRING>, change_time STRING",
    ).selectExpr(
        "workspace_id", "pipeline_id", "tags", "timestamp(change_time) AS change_time"
    ).createOrReplaceTempView("lakeflow_pipelines")


def _rows(spark, view):
    return {row["run_as"]: row for row in spark.sql(query_of(view)).collect()}


def test_cost_daily_takes_each_tag_from_the_usage_then_the_job_then_the_pipeline(spark, sources):
    rows = _rows(spark, "v_cost_daily")
    assert (rows["job"]["cost_center"], rows["job"]["product"], rows["job"]["environment"]) == ("cc1", "orders", "prod")
    assert rows["pipeline"]["product"] == "orders_pipeline"
    assert rows["policy"]["product"] == "from_policy"
    assert rows["deleted"]["domain"] == "sales"
    assert rows["blank"]["cost_center"] == "cc1"
    assert rows["untagged"]["product"] is None
    assert rows["other_workspace"]["product"] is None


def test_cost_daily_prices_each_record_once(spark, sources):
    # Job 11 has two versions: joining all of them would double its cost.
    assert _rows(spark, "v_cost_daily")["job"]["list_cost"] == Decimal(1)


def test_untagged_cost_lists_only_usage_without_tags_anywhere(spark, sources):
    rows = _rows(spark, "v_untagged_cost")
    assert set(rows) == {"untagged", "other_workspace"}
    assert rows["untagged"]["missing_tags"] == "cost_center, domain, product"

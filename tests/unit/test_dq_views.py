"""bundles/platform-observability/src/sql/v_dq_*.sql: data quality views over the collected results.

The views read the collector's results table (unqualified: created after `USE CATALOG` / `USE
SCHEMA`) and `system.lakeflow.pipelines` for the pipeline tags. The test swaps the system table for
a temporary view, registers the results as `dq_expectation_results`, and runs each view's query
(the part after `AS`) on the local Spark session.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pyspark.sql import functions as F

BUNDLE = Path(__file__).resolve().parents[2] / "bundles" / "platform-observability"
SQL = BUNDLE / "src" / "sql"
DASHBOARD = BUNDLE / "src" / "dashboards" / "platform_overview.lvdash.json"
PIPELINES = "system.lakeflow.pipelines"


def _query(name: str, system_tables: int = 0) -> str:
    text = (SQL / f"{name}.sql").read_text(encoding="utf-8")
    assert "USE CATALOG IDENTIFIER(:catalog);" in text and "USE SCHEMA IDENTIFIER(:schema);" in text
    query = text[text.index("\nAS\n") + len("\nAS\n") :].rstrip().rstrip(";")
    assert query.count(PIPELINES) == system_tables  # the swap below must not miss a source
    # The query qualifies the system table's columns by its last name part, `pipelines`.
    return query.replace(PIPELINES, "lakeflow_pipelines AS pipelines")


def _result(pipeline, update, expectation, passed, failed, minutes_ago, event, dataset="orders"):
    return (
        f"test_sales.ops.{pipeline}_event_log",
        event,
        minutes_ago,
        pipeline,
        update,
        dataset,
        expectation,
        passed,
        failed,
    )


@pytest.fixture(scope="module")
def views(spark):
    rows = [
        # p1, update u1 (two progress events: a streaming flow reports per micro-batch)
        _result("p1", "u1", "has_key", 97, 3, 120, "e1"),
        _result("p1", "u1", "has_key", 99, 1, 115, "e2"),
        _result("p1", "u1", "positive_qty", 100, 0, 115, "e2"),
        # p1, update u2: has_key recovered, positive_qty fails now
        _result("p1", "u2", "has_key", 50, 0, 60, "e3"),
        _result("p1", "u2", "positive_qty", 48, 2, 60, "e3"),
        # p1, update u3 processed no records: it says nothing about the current state
        _result("p1", "u3", "has_key", 0, 0, 10, "e4"),
        _result("p1", "u3", "positive_qty", 0, 0, 10, "e4"),
        # p2 failed 100 days ago: outside the views' 90 days
        _result("p2", "v1", "has_carrier", 10, 5, 100 * 24 * 60, "e5", dataset="shipments"),
    ]
    spark.createDataFrame(
        rows,
        "event_log string, event_id string, minutes_ago int, pipeline_id string, update_id string, "
        "dataset string, expectation string, passed_records bigint, failed_records bigint",
    ).select(
        "event_log",
        "event_id",
        F.expr("current_timestamp() - make_interval(0, 0, 0, 0, 0, minutes_ago)").alias("event_time"),
        "pipeline_id",
        F.concat(F.lit("pipeline "), "pipeline_id").alias("pipeline_name"),
        "update_id",
        F.lit("orders").alias("flow_name"),
        "dataset",
        "expectation",
        "passed_records",
        "failed_records",
        F.current_timestamp().alias("collected_at"),
    ).createOrReplaceTempView("dq_expectation_results")

    spark.createDataFrame(
        [
            ("w1", "p1", 1, {"domain": "old", "product": "orders", "environment": "test"}),
            ("w1", "p1", 2, {"domain": "sales", "product": "orders", "environment": "test"}),  # latest
        ],
        "workspace_id string, pipeline_id string, version int, tags map<string,string>",
    ).withColumn("change_time", F.expr("timestamp_seconds(version)")).createOrReplaceTempView("lakeflow_pipelines")

    spark.sql(_query("v_dq_update_results", system_tables=1)).createOrReplaceTempView("v_dq_update_results")
    return spark


def test_update_results_sum_the_events_of_an_update(views):
    rows = {
        (r.update_id, r.expectation): r
        for r in views.table("v_dq_update_results").where("expectation = 'has_key'").collect()
    }
    assert set(rows) == {("u1", "has_key"), ("u2", "has_key"), ("u3", "has_key")}
    u1 = rows[("u1", "has_key")]
    assert (u1.passed_records, u1.failed_records, u1.failure_rate) == (196, 4, 0.02)
    assert (u1.domain, u1.product, u1.environment) == ("sales", "orders", "test")  # latest pipeline row
    assert u1.pipeline_name == "pipeline p1" and u1.dataset == "orders"
    assert rows[("u3", "has_key")].failure_rate is None  # no records: no rate, not 0 %


def test_update_results_keep_90_days(views):
    assert views.table("v_dq_update_results").where("pipeline_id = 'p2'").count() == 0


def test_failing_expectations_are_those_of_the_latest_update_with_records(views):
    failing = views.sql(_query("v_dq_failing_expectations")).collect()
    assert [(r.pipeline_id, r.update_id, r.dataset, r.expectation, r.failed_records) for r in failing] == [
        ("p1", "u2", "orders", "positive_qty", 2)
    ]
    assert failing[0].domain == "sales"


def test_dashboard_data_quality_datasets_run_on_the_views(views):
    """The Data quality page's queries select only columns the views have."""
    views.sql(_query("v_dq_failing_expectations")).createOrReplaceTempView("v_dq_failing_expectations")
    dashboard = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    datasets = {d["name"]: "".join(d["queryLines"]) for d in dashboard["datasets"] if d["name"].startswith("ds_dq_")}
    assert set(datasets) == {"ds_dq_updates", "ds_dq_failing"}
    assert views.sql(datasets["ds_dq_updates"]).count() == 6  # p1's three updates x two expectations
    (failing,) = views.sql(datasets["ds_dq_failing"]).collect()
    assert (failing.expectation, failing.failure_pct) == ("positive_qty", 4.0)

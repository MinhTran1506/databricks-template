"""src/jobs/create_metric_views.py: metric view definitions (YAML) applied to an environment's gold schema."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from recording_session import RecordingSession

DEFINITIONS = Path(__file__).resolve().parents[2] / "src" / "jobs" / "metric_views"
GOLD = "test_reference.gold"


@pytest.fixture(scope="module")
def job(job_module):
    return job_module("create_metric_views")


def test_statement_qualifies_the_view_and_every_source(job):
    body = "version: 1.1\nsource: ${gold}.fact_order_lines\ndimensions: []\nmeasures: []\n"
    statement = job.create_statement("sales_metrics", body, GOLD)
    assert statement.startswith(
        "CREATE OR REPLACE VIEW test_reference.gold.sales_metrics\nWITH METRICS\nLANGUAGE YAML\nAS $$\n"
    )
    assert "source: test_reference.gold.fact_order_lines" in statement and "${" not in statement
    assert statement.endswith("$$")


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("source: ${silver}.x", "unknown placeholder"),
        ("source: x\nexpr: '$$'", r"\$\$"),
        ("source: [unclosed", "not valid YAML"),
        ("dimensions: []", "source"),
    ],
)
def test_invalid_definitions_fail_before_reaching_the_workspace(job, body, message):
    with pytest.raises(ValueError, match=message):
        job.create_statement("broken", body, GOLD)


def test_shipped_definitions_follow_the_metric_view_rules():
    files = sorted(DEFINITIONS.glob("*.yml"))
    assert [f.stem for f in files] == ["sales_metrics"]
    definition = yaml.safe_load(files[0].read_text(encoding="utf-8").replace("${gold}", GOLD))

    assert str(definition["version"]) == "1.1"
    assert definition["source"] == f"{GOLD}.fact_order_lines"
    for join in definition["joins"]:
        assert join["name"].startswith("dim_")  # a join alias must not prefix a fact column name
        assert join["source"].startswith(f"{GOLD}.")
        assert "on" in join  # quoted key: unquoted, YAML 1.1 reads `on` as true
    names = [item["name"] for item in definition["dimensions"] + definition["measures"]]
    assert len(names) == len(set(names))
    assert all(item.get("expr") and item.get("comment") for item in definition["dimensions"] + definition["measures"])


def test_main_applies_every_definition(job):
    spark = RecordingSession(None)
    created = job.create_metric_views(spark, DEFINITIONS, "test_reference", "gold")
    assert created == ["test_reference.gold.sales_metrics"]
    (statement,) = spark.statements
    assert "joins:" in statement and "source: test_reference.gold.dim_outlet" in statement

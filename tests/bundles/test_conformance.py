"""Unit tests for ci/scripts/check_bundle_conformance.py (the bundle standard of design section 5.3)."""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "ci" / "scripts" / "check_bundle_conformance.py"

_spec = importlib.util.spec_from_file_location("check_bundle_conformance", SCRIPT)
conformance = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(conformance)

TAGS = {
    "cost_center": "CC-1",
    "domain": "sales",
    "product": "orders",
    "owner": "grp-sales",
    "environment": "prod",
    "data_classification": "internal",
}


def good_config() -> dict:
    """A minimal validated-bundle JSON (shape of `bundle validate -o json`) that follows the standard."""
    return {
        "bundle": {"name": "sales-orders", "target": "prod"},
        "run_as": {"service_principal_name": "00000000-0000-0000-0000-000000000003"},
        "variables": {"budget_policy_id": {"value": "policy-1"}},
        "resources": {
            "jobs": {
                "orders": {
                    "name": "orders",
                    "tags": dict(TAGS),
                    "environments": [{"environment_key": "default", "spec": {"environment_version": "6"}}],
                    "performance_target": "STANDARD",
                    "tasks": [{"task_key": "run", "pipeline_task": {"pipeline_id": "1"}}],
                }
            },
            "pipelines": {
                "orders": {
                    "name": "orders",
                    "serverless": True,
                    "tags": dict(TAGS),
                    "event_log": {"catalog": "prod_sales", "schema": "ops", "name": "orders_event_log"},
                }
            },
        },
    }


def test_good_config_has_no_violations():
    assert conformance.check(good_config(), "prod") == []


def test_prod_must_run_as_service_principal():
    cfg = good_config()
    cfg["run_as"] = {"user_name": "someone@example.com"}
    assert any("run_as" in v for v in conformance.check(cfg, "prod"))


def test_dev_may_run_as_the_developer():
    cfg = good_config()
    cfg["run_as"] = {"user_name": "someone@example.com"}
    assert conformance.check(cfg, "dev") == []


@pytest.mark.parametrize("kind", ["jobs", "pipelines"])
def test_mandatory_tags(kind):
    cfg = good_config()
    del cfg["resources"][kind]["orders"]["tags"]["cost_center"]
    violations = conformance.check(cfg, "prod")
    assert any("cost_center" in v and kind[:-1] in v for v in violations)


@pytest.mark.parametrize(
    "kind", ["catalogs", "external_locations", "secret_scopes", "cluster_policies", "sql_warehouses", "clusters"]
)
def test_terraform_owned_resource_types_are_rejected(kind):
    cfg = good_config()
    cfg["resources"][kind] = {"x": {}}
    assert any(kind in v for v in conformance.check(cfg, "dev"))


def test_bundle_schemas_only_in_dev():
    cfg = good_config()
    cfg["resources"]["schemas"] = {"dev_silver": {"name": "u_silver", "catalog_name": "dev_sales"}}
    assert conformance.check(cfg, "dev") == []
    assert any("schemas" in v for v in conformance.check(cfg, "prod"))


def test_classic_job_compute_needs_a_reason():
    cfg = good_config()
    job = cfg["resources"]["jobs"]["orders"]
    job["tasks"][0]["new_cluster"] = {"spark_version": "17.3.x-scala2.13", "num_workers": 1}
    assert any("classic_compute_reason" in v for v in conformance.check(cfg, "prod"))
    job["tags"]["classic_compute_reason"] = "R library not available on serverless"
    assert conformance.check(cfg, "prod") == []


def _without_performance_target(tasks: list[dict], job_clusters: list[dict] | None = None) -> dict:
    cfg = good_config()
    job = cfg["resources"]["jobs"]["orders"]
    job.pop("performance_target")
    job["tasks"] = tasks
    if job_clusters:
        job["job_clusters"] = job_clusters
        job["tags"]["classic_compute_reason"] = "JDBC driver"
    return cfg


@pytest.mark.parametrize(
    "task",
    [
        {"task_key": "t", "pipeline_task": {"pipeline_id": "1"}},
        {"task_key": "t", "spark_python_task": {"python_file": "x.py"}, "environment_key": "default"},
        {"task_key": "t", "for_each_task": {"inputs": "[]", "task": {"task_key": "i", "notebook_task": {}}}},
    ],
    ids=["pipeline", "python", "for_each"],
)
def test_jobs_with_serverless_tasks_choose_a_performance_mode(task):
    # Without performance_target a serverless job runs PERFORMANCE_OPTIMIZED, the costlier mode.
    violations = conformance.check(_without_performance_target([task]), "prod")
    assert any("performance_target" in v for v in violations)


def test_a_pipeline_task_follows_the_job_mode_even_next_to_classic_tasks():
    tasks = [
        {"task_key": "extract", "spark_python_task": {"python_file": "x.py"}, "job_cluster_key": "c"},
        {"task_key": "transform", "pipeline_task": {"pipeline_id": "1"}},
    ]
    cfg = _without_performance_target(tasks, [{"job_cluster_key": "c", "new_cluster": {}}])
    assert any("performance_target" in v for v in conformance.check(cfg, "prod"))


@pytest.mark.parametrize(
    "tasks",
    [
        [{"task_key": "q", "sql_task": {"warehouse_id": "w", "file": {"path": "q.sql"}}}],
        [{"task_key": "x", "spark_python_task": {"python_file": "x.py"}, "job_cluster_key": "c"}],
    ],
    ids=["sql_warehouse", "classic"],
)
def test_jobs_without_serverless_tasks_need_no_performance_mode(tasks):
    clusters = [{"job_cluster_key": "c", "new_cluster": {}}] if "job_cluster_key" in tasks[0] else None
    assert conformance.check(_without_performance_target(tasks, clusters), "prod") == []


def test_job_clusters_count_as_classic():
    cfg = good_config()
    cfg["resources"]["jobs"]["orders"]["job_clusters"] = [{"job_cluster_key": "c", "new_cluster": {}}]
    assert any("classic_compute_reason" in v for v in conformance.check(cfg, "prod"))


def test_non_serverless_pipeline_needs_a_reason():
    cfg = good_config()
    cfg["resources"]["pipelines"]["orders"]["serverless"] = False
    assert any("classic_compute_reason" in v for v in conformance.check(cfg, "prod"))


def test_lakeflow_connect_gateway_is_classic_by_design():
    cfg = good_config()
    gw = copy.deepcopy(cfg["resources"]["pipelines"]["orders"])
    gw.pop("serverless")
    gw.pop("event_log")
    gw["gateway_definition"] = {"connection_name": "erp"}
    cfg["resources"]["pipelines"]["orders_gateway"] = gw
    assert conformance.check(cfg, "prod") == []


def test_pipelines_publish_their_event_log():
    cfg = good_config()
    del cfg["resources"]["pipelines"]["orders"]["event_log"]
    assert any("event_log" in v for v in conformance.check(cfg, "prod"))


def test_budget_policy_only_enforced_on_request():
    cfg = good_config()
    cfg["variables"]["budget_policy_id"] = {"value": ""}
    assert conformance.check(cfg, "prod") == []
    assert any("budget_policy_id" in v for v in conformance.check(cfg, "prod", require_budget_policy=True))


def test_cli_exit_codes(tmp_path):
    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps(good_config()), encoding="utf-8")
    bad_cfg = good_config()
    bad_cfg["resources"]["catalogs"] = {"x": {}}
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(bad_cfg), encoding="utf-8")

    def run(config_file):
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(config_file), "--target", "prod"],
            capture_output=True,
            text=True,
            check=False,  # the exit code is the assertion
        )

    assert run(ok).returncode == 0
    result = run(bad)
    assert result.returncode == 1
    assert "catalogs" in result.stdout

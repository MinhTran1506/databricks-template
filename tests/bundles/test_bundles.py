"""Every bundle in bundles/ validates --strict for every target and follows the bundle standard."""

from __future__ import annotations

import importlib.util
from pathlib import PurePosixPath

import pytest

from bundle_support import REPO_ROOT, TARGETS, bundle_dirs, personal_schema_violations, plan, validate

_spec = importlib.util.spec_from_file_location(
    "check_bundle_conformance", REPO_ROOT / "ci" / "scripts" / "check_bundle_conformance.py"
)
conformance = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(conformance)

BUNDLES = bundle_dirs(REPO_ROOT)
SHARED_INCLUDES = ("targets.yml", "variables.yml", "permissions.yml")


def test_repository_has_bundles():
    expected = {
        "bundles/_shared/resource-library",
        "bundles/platform-observability",
        "bundles/sales/orders",
        "migration/reconciliation",
    }
    assert expected <= {p.as_posix() for p in BUNDLES}


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("bundle", BUNDLES, ids=lambda p: p.as_posix())
def test_bundle_validates_and_conforms(cli, repo, bundle, target):
    config = validate(cli, repo / bundle, target)
    assert config["bundle"]["target"] == target
    assert conformance.check(config, target) == []


@pytest.mark.parametrize("bundle", BUNDLES, ids=lambda p: p.as_posix())
def test_dev_plan_uses_personal_schemas(cli, repo, bundle):
    """In dev every reference resolves, and nothing writes to a shared (unprefixed) schema."""
    assert personal_schema_violations(plan(cli, repo / bundle, "dev")) == []


@pytest.mark.parametrize("bundle", BUNDLES, ids=lambda p: p.as_posix())
def test_bundle_uses_shared_configuration(bundle):
    """Targets, identities and conventions come from bundles/_shared, never a private copy."""
    text = (REPO_ROOT / bundle / "databricks.yml").read_text(encoding="utf-8")
    for name in SHARED_INCLUDES:
        assert f"_shared/{name}" in text, f"{bundle}/databricks.yml must include _shared/{name}"
    assert "engine: direct" in text
    assert 'databricks_cli_version: ">= 1.30.0, < 2.0.0"' in text


def test_prod_target_settings(cli, repo):
    """Production deploys run as the run SP, from main, into the deployer's own root path."""
    config = validate(cli, repo / "bundles/platform-observability", "prod")
    assert config["run_as"] == {"service_principal_name": "00000000-0000-0000-0000-000000000003"}
    assert config["bundle"]["git"]["branch"] == "main"
    assert config["workspace"]["root_path"].startswith("/Workspace/Users/")
    assert not config["workspace"]["root_path"].startswith("/Workspace/Shared")
    levels = {(p.get("group_name") or p.get("service_principal_name")): p["level"] for p in config["permissions"]}
    assert levels["00000000-0000-0000-0000-000000000003"] == "CAN_VIEW"
    assert levels["00000000-0000-0000-0000-000000000002"] == "CAN_MANAGE"


def _pause_states(config: dict) -> list[tuple[str, str | None]]:
    """(resource, pause_status) of every job schedule / trigger / continuous run and alert schedule."""
    states = []
    for key, job in config["resources"].get("jobs", {}).items():
        for field in ("schedule", "trigger", "continuous"):
            if field in job:
                states.append((f"jobs.{key}.{field}", job[field].get("pause_status")))
    for key, alert in config["resources"].get("alerts", {}).items():
        if "schedule" in alert:
            states.append((f"alerts.{key}.schedule", alert["schedule"].get("pause_status")))
    return states


@pytest.mark.parametrize("bundle", BUNDLES, ids=lambda p: p.as_posix())
def test_automation_is_paused_in_test_and_active_in_prod(cli, repo, bundle):
    """Test runs only when CI starts it; prod schedules, triggers and alerts are live."""
    test_states = _pause_states(validate(cli, repo / bundle, "test"))
    assert [s for s in test_states if s[1] != "PAUSED"] == []
    prod_states = _pause_states(validate(cli, repo / bundle, "prod"))
    assert [s for s in prod_states if s[1] == "PAUSED"] == []


def _job_plan(parameters: list[str], job: str = "j") -> dict:
    """A dev plan with one personal schema and one job task passing `parameters`."""
    task = {"task_key": "t", "spark_python_task": {"python_file": "x.py", "parameters": parameters}}
    return {
        "resources.schemas.dev_ops": {"new_state": {"value": {"name": "dev_dev_user_ops"}}},
        f"resources.jobs.{job}": {"new_state": {"value": {"tasks": [task]}}},
    }


@pytest.mark.parametrize(
    ("parameter", "problems"),
    [
        ("--ops-schema=dev_dev_user_ops", 0),
        ("--ops-schema=ops", 1),  # a script argument writing to the shared schema
        ("--schema=ops", 1),
        ("--source-schema=dbo", 0),  # a schema of the source database
        ("--catalog=dev_sales", 0),
    ],
)
def test_personal_schema_check_reads_script_arguments(parameter, problems):
    """Jobs pass schemas to scripts as `--<x>-schema=<name>` strings, not as YAML fields."""
    assert len(personal_schema_violations(_job_plan([parameter]))) == problems


def test_dq_collector_searches_the_shared_ops_schema_name():
    """Its --ops-schema is a name pattern to search (ops and *_ops), not a schema it writes to."""
    assert personal_schema_violations(_job_plan(["--ops-schema=ops"], job="dq_collector")) == []
    assert personal_schema_violations(_job_plan(["--schema=observability"], job="dq_collector"))


@pytest.mark.parametrize("target", TARGETS)
def test_reconciliation_jobs_pass_the_arguments_the_script_reads(cli, repo, target, script_module):
    """One job per wave file; its script arguments parse, and the wave file it names is deployed."""
    reconcile_wave = script_module("migration/reconciliation/src/reconcile_wave.py")
    bundle = REPO_ROOT / "migration" / "reconciliation"
    jobs = validate(cli, repo / "migration" / "reconciliation", target)["resources"]["jobs"]
    waves = sorted(path.stem for path in (bundle / "config" / "waves").glob("*.yml"))
    assert sorted(jobs) == [f"reconciliation_{wave}" for wave in waves]
    for key, job in jobs.items():
        (task,) = [task for task in job["tasks"] if "spark_python_task" in task]
        args = reconcile_wave.parse_args(task["spark_python_task"]["parameters"])
        assert (args.catalog, args.source_catalog, args.run_id) == (
            f"{target}_platform",
            f"{target}_synapse_dw",
            "{{job.run_id}}",
        )
        # ${workspace.file_path} is the synced bundle root.
        synced = PurePosixPath(args.wave_file.as_posix().split("/files/", 1)[1])
        assert (bundle / synced).is_file() and key == f"reconciliation_{synced.stem}"
        if target != "dev":  # dev: the personal schema (test_dev_plan_uses_personal_schemas)
            assert args.schema == "reconciliation"

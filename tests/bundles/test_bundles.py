"""Every bundle in bundles/ validates --strict for every target and follows the bundle standard."""

from __future__ import annotations

import importlib.util
import re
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
# `${resources.pipelines.<key>.id}`: validate leaves IDs of resources it has not created unresolved.
ID_REFERENCE_NAME = re.compile(r"\$\{resources\.pipelines\.([A-Za-z0-9_]+)\.id\}")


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


def _tasks(job: dict) -> dict[str, dict]:
    return {task["task_key"]: task for task in job["tasks"]}


def _planned(cli: str, bundle_dir, target: str, kind: str) -> dict[str, dict]:
    """Resources of one kind as deploy would send them: `bundle plan` resolves the personal schema
    names of dev, which `validate` leaves as references."""
    prefix = f"resources.{kind}."
    return {
        key.removeprefix(prefix): entry["new_state"]["value"]
        for key, entry in plan(cli, bundle_dir, target).items()
        if key.startswith(prefix) and key.count(".") == 2
    }


def _argument(task: dict, name: str) -> str:
    (value,) = [p.split("=", 1)[1] for p in task["spark_python_task"]["parameters"] if p.startswith(f"{name}=")]
    return value


def _depends_on(task: dict) -> set[str]:
    return {d["task_key"] for d in task.get("depends_on", [])}


@pytest.mark.parametrize("target", TARGETS)
def test_reference_reset_clears_what_the_e2e_jobs_write(cli, repo, target, job_module):
    """The folders and tables come from the jobs that write them, so the reset cannot drift from them."""
    reset, merge, backfill = (job_module(n) for n in ("reset_reference", "merge_upsert", "backfill_driver"))
    jobs = _planned(cli, repo / "bundles" / "reference", target, "jobs")
    tasks, e2e = _tasks(jobs["reference_reset"]), _tasks(jobs["reference_e2e"])
    args = reset.parse_args(tasks["reset"]["spark_python_task"]["parameters"])
    assert reset.check_catalog(args.catalog) == f"{target}_reference"

    merge_args = merge.parse_args(jobs["reference_s05_merge"]["tasks"][0]["spark_python_task"]["parameters"])
    (backfill_plan,) = [t for t in jobs["reference_s09_backfill"]["tasks"] if t["task_key"] == "plan"]
    landing = _argument(e2e["seed"], "--landing-root")
    merge_state = f"/Volumes/{args.catalog}/{merge_args.ops_schema}/{merge_args.checkpoint_volume}/s05_merge"
    assert args.folders == [landing, merge_state]  # merge_upsert.main keeps its checkpoint and schema there
    assert sorted(args.tables) == sorted(
        [
            (merge_args.silver_schema, merge.TARGET_TABLE),
            (_argument(backfill_plan, "--gold-schema"), backfill.TARGET_TABLE),
            (_argument(backfill_plan, "--ops-schema"), backfill.LOG_TABLE),
        ]
    )

    # Seed batch 1 again (Auto Loader cannot infer a schema from an empty folder), into the same landing.
    assert _depends_on(tasks["seed"]) == {"reset"}
    assert tasks["seed"]["spark_python_task"]["parameters"] == [f"--landing-root={landing}", "--batches=1"]
    # Every pipeline of the bundle, full refresh, in the order reference_e2e runs them.
    refreshed = {key: task for key, task in tasks.items() if "pipeline_task" in task}
    assert {ID_REFERENCE_NAME.search(t["pipeline_task"]["pipeline_id"])[1] for t in refreshed.values()} == set(
        _planned(cli, repo / "bundles" / "reference", target, "pipelines")
    )
    assert all(task["pipeline_task"]["full_refresh"] is True for task in refreshed.values())
    assert {key: _depends_on(task) for key, task in refreshed.items()} == {
        key: _depends_on(e2e[key]) for key in refreshed
    }


# The examples the job runs, in order: setup, then each example after the one before it. 05 replaces
# a day of 01's table; 07 runs here too, for EXECUTE IMMEDIATE ... INTO a script variable.
SQL_EXAMPLE_TASKS = {
    "setup": ("sample_data.sql", {}),
    "example_01_ctas": ("01_ctas_distribution", {}),
    "example_04_merge": ("04_upsert_merge", {}),
    "example_05_procedure": ("05_stored_procedure", {"load_date": "2026-01-15"}),
    "example_07_loop": ("07_loop_over_tables", {"load_date": "2026-01-16"}),
    "example_08_keys": ("08_identity_keys", {}),
}


@pytest.mark.parametrize("target", TARGETS)
def test_sql_examples_job_runs_the_examples_in_order_on_the_sql_warehouse(cli, repo, target):
    bundle = repo / "bundles" / "reference"
    warehouse_id = validate(cli, bundle, target)["variables"]["warehouse_id"]["value"]
    tasks = _tasks(_planned(cli, bundle, target, "jobs")["reference_sql_examples"])
    assert set(tasks) == set(SQL_EXAMPLE_TASKS)
    previous = set()
    # dev: the personal schema of the developer who deploys (development mode prefixes it).
    schema = "sql_examples" if target != "dev" else "dev_dev_user_reference_sql_examples"
    for key, (example, parameters) in SQL_EXAMPLE_TASKS.items():
        sql_task = tasks[key]["sql_task"]
        path = PurePosixPath(sql_task["file"]["path"])
        assert (path.name if example.endswith(".sql") else path.parent.name) == example, key
        assert sql_task["warehouse_id"] == warehouse_id  # var.warehouse_id: the <target>-etl lookup
        assert sql_task["parameters"] == {"catalog": f"{target}_reference", "schema": schema, **parameters}
        assert _depends_on(tasks[key]) == previous, key
        previous = {key}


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

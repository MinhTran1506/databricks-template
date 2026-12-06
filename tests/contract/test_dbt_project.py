"""The optional dbt example (src/dbt) and its job in bundles/reference fit together.

No dbt installation needed: the project, the job and the gold pipeline are read as plain YAML. A
team that deletes the example deletes this test with it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from test_pipeline_graphs import EXPECTED

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECT = REPO_ROOT / "src" / "dbt"
JOB_FILE = REPO_ROOT / "bundles" / "reference" / "resources" / "dbt.job.yml"


def _yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


@pytest.fixture(scope="module")
def job() -> dict:
    return _yaml(JOB_FILE)["resources"]["jobs"]["reference_dbt"]


@pytest.fixture(scope="module")
def dbt_task(job) -> dict:
    (task,) = [t for t in job["tasks"] if "dbt_task" in t]
    return task


def test_task_runs_the_project_on_the_gold_schema(dbt_task):
    settings = dbt_task["dbt_task"]
    assert (JOB_FILE.parent / settings["project_directory"]).resolve() == PROJECT
    # warehouse_id makes the task generate the dbt profile (run-as identity, no token in files);
    # profiles_directory cannot be combined with it.
    assert settings["warehouse_id"] == "${var.warehouse_id}" and "profiles_directory" not in settings
    assert (settings["catalog"], settings["schema"]) == ("${var.catalog}", "${var.gold_schema}")
    assert settings["commands"] and all(c.startswith("dbt ") for c in settings["commands"])


def test_task_environment_pins_the_adapter(job, dbt_task):
    (environment,) = [e for e in job["environments"] if e["environment_key"] == dbt_task["environment_key"]]
    (adapter,) = [d for d in environment["spec"]["dependencies"] if d.startswith("dbt-databricks")]
    assert re.fullmatch(r"dbt-databricks>=1\.\d+\.\d+,<1\.\d+", adapter)


def test_project_profile_and_paths():
    project = _yaml(PROJECT / "dbt_project.yml")
    assert project["profile"] in _yaml(PROJECT / "profiles" / "profiles.yml")  # local development profile
    for folder in project["model-paths"] + project["test-paths"]:
        assert (PROJECT / folder).is_dir()


def test_sources_are_gold_datasets_of_the_s07_pipeline():
    (source,) = _yaml(PROJECT / "models" / "sources.yml")["sources"]
    assert source["schema"] == "{{ target.schema }}"  # the task's schema: gold, personal in dev
    assert {t["name"] for t in source["tables"]} <= set(EXPECTED["reference_s07_gold"])


def test_every_model_is_documented():
    models = {p.stem for p in (PROJECT / "models").glob("*.sql")}
    documented = {m["name"]: m for m in _yaml(PROJECT / "models" / "schema.yml")["models"]}
    assert models and models == set(documented)
    for model in documented.values():
        assert model.get("description") and all(c.get("description") for c in model["columns"])

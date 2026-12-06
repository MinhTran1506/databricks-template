"""templates/data-product generates bundles that validate, conform and pass their own unit tests.

Every ingestion pattern is generated into the prepared repository copy (so the shared includes
resolve), then validated --strict for dev/test/prod, checked for conformance and planned in dev.
`bundles/sales/orders` must equal a fresh generation from its recorded answers, so the committed
example never drifts from the template.
"""

from __future__ import annotations

import filecmp
import importlib.util
import itertools
import json
import subprocess
import sys
from pathlib import Path

import pytest

from bundle_support import REPO_ROOT, TARGETS, cli_env, personal_schema_violations, personal_schemas, plan, validate
from test_bundles import conformance

TEMPLATE = Path("templates/data-product")
EXAMPLE_ANSWERS = TEMPLATE / "examples" / "sales_orders.json"

BASE = {
    "domain": "sales",
    "source_system": "crm",
    "owner_group": "grp-dbx-sales-owners",
    "engineers_group": "grp-dbx-sales-engineers",
    "consumers_group": "grp-dbx-sales-analysts",
    "cost_center": "CC-1234",
    "data_classification": "confidential",
    "key_column": "order_id",
    "date_column": "order_date",
    "sequence_column": "updated_at",
    "connection_name": "erp_sqlserver",
}
COMBINATIONS = {
    "tpl_autoloader_json": {"ingestion_pattern": "autoloader", "source_format": "json", "include_dashboard": "yes"},
    "tpl_autoloader_csv": {"ingestion_pattern": "autoloader", "source_format": "csv", "include_dashboard": "no"},
    "tpl_lakeflow_connect": {
        "ingestion_pattern": "lakeflow-connect",
        "source_format": "json",
        "include_dashboard": "no",
    },
    "tpl_none": {"ingestion_pattern": "none", "source_format": "json", "include_dashboard": "yes"},
}


def generate(cli: str, host: str, template: Path, answers: dict, output_dir: Path, work_dir: Path) -> Path:
    """`bundle init` with recorded answers; config and CLI settings stay in work_dir (a temp folder)."""
    config = work_dir / f"{answers['product_name']}.answers.json"
    output_dir.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(answers), encoding="utf-8")
    # `bundle init` signs in (templates may use workspace helpers): point it at the fake workspace.
    env = {**cli_env(work_dir), "DATABRICKS_HOST": host}
    result = subprocess.run(
        [cli, "bundle", "init", str(template), "--config-file", str(config), "--output-dir", str(output_dir)],
        cwd=work_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.fail(f"bundle init failed:\n{result.stderr}\n{result.stdout}")
    return output_dir / answers["product_name"]


@pytest.fixture(scope="module")
def generated(cli, fake_workspace, repo, tmp_path_factory) -> dict[str, Path]:
    """Every combination generated into the prepared repository copy, next to the real bundles."""
    work_dir = tmp_path_factory.mktemp("init")
    return {
        name: generate(
            cli,
            fake_workspace,
            repo / TEMPLATE,
            {**BASE, **combo, "product_name": name},
            repo / "bundles" / BASE["domain"],
            work_dir,
        )
        for name, combo in COMBINATIONS.items()
    }


@pytest.mark.parametrize("name", COMBINATIONS)
def test_template_renders_completely(generated, name):
    bundle = generated[name]
    for path in bundle.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert "<no value>" not in text, f"{path}: unset template variable"
            assert "{{." not in text, f"{path}: unrendered template action"
    assert (bundle / "databricks.yml").is_file()
    assert (bundle / "src" / f"{name}_lib" / "transformations.py").is_file()


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("name", COMBINATIONS)
def test_generated_bundle_validates_and_conforms(cli, generated, name, target):
    config = validate(cli, generated[name], target)
    assert conformance.check(config, target) == []
    resources = config["resources"]
    combo = COMBINATIONS[name]
    assert ("dashboards" in resources) == (combo["include_dashboard"] == "yes")
    gateways = [p for p in resources["pipelines"].values() if "gateway_definition" in p]
    assert bool(gateways) == (combo["ingestion_pattern"] == "lakeflow-connect")


@pytest.fixture(scope="module")
def dev_plans(cli, generated, repo) -> dict[str, dict]:
    """Resolved dev plans of every generated combination and of the committed example (same domain)."""
    bundles = {**generated, "example": repo / "bundles" / "sales" / "orders"}
    return {name: plan(cli, path, "dev") for name, path in bundles.items()}


@pytest.mark.parametrize("name", COMBINATIONS)
def test_generated_bundle_uses_personal_schemas_in_dev(dev_plans, name):
    assert personal_schema_violations(dev_plans[name]) == []


def test_products_of_one_domain_never_share_a_dev_schema(dev_plans):
    """Products of a domain share its catalog: two bundles declaring one schema would fight over it."""
    for (a, plan_a), (b, plan_b) in itertools.combinations(dev_plans.items(), 2):
        shared = personal_schemas(plan_a) & personal_schemas(plan_b)
        assert not shared, f"{a} and {b} both declare {sorted(shared)}"


@pytest.mark.parametrize("name", COMBINATIONS)
def test_resolved_tags_equal_the_answers(cli, generated, name):
    """Guards the variable-precedence trap: a default in _shared/variables.yml would beat the product's."""
    config = validate(cli, generated[name], "prod")
    expected = {
        "cost_center": BASE["cost_center"],
        "domain": BASE["domain"],
        "product": name,
        "owner": BASE["owner_group"],
        "environment": "prod",
        "data_classification": BASE["data_classification"],
    }
    jobs = config["resources"]["jobs"]
    assert jobs
    for key, job in jobs.items():
        assert {k: job["tags"].get(k) for k in expected} == expected, key


@pytest.mark.parametrize("name", COMBINATIONS)
def test_generated_python_compiles(generated, name):
    """Every rendered .py is valid Python (template conditionals can leave broken indentation)."""
    files = sorted(generated[name].rglob("*.py"))
    assert files
    for path in files:
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


def test_example_product_matches_template(cli, fake_workspace, tmp_path):
    """bundles/sales/orders is exactly what the template generates from examples/sales_orders.json.

    Compares the working tree itself (not the prepared copy, whose placeholders are filled in).
    """
    answers = json.loads((REPO_ROOT / EXAMPLE_ANSWERS).read_text(encoding="utf-8"))
    fresh = generate(cli, fake_workspace, REPO_ROOT / TEMPLATE, answers, tmp_path / "out", tmp_path)
    committed = REPO_ROOT / "bundles" / answers["domain"] / answers["product_name"]
    differences = []

    def compare(cmp: filecmp.dircmp, prefix: str = "") -> None:
        differences.extend(f"only in template output: {prefix}{n}" for n in cmp.left_only)
        differences.extend(f"only in bundles/: {prefix}{n}" for n in cmp.right_only)
        differences.extend(f"differs: {prefix}{n}" for n in cmp.diff_files)
        for sub, sub_cmp in cmp.subdirs.items():
            compare(sub_cmp, f"{prefix}{sub}/")

    ignore = [".databricks", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv"]
    compare(filecmp.dircmp(fresh, committed, ignore=ignore))
    hint = "regenerate bundles/sales/orders (see templates/data-product/README.md):\n"
    assert not differences, hint + "\n".join(differences)


@pytest.mark.skipif(importlib.util.find_spec("pyspark") is None, reason="pyspark not installed (uvx --with pyspark)")
def test_generated_unit_tests_pass(generated):
    """The generated product's own tests (pure DataFrame transformations on local Spark) pass."""
    bundle = generated["tpl_autoloader_json"]
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=bundle,
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]

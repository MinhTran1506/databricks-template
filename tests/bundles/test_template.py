"""templates/data-product generates bundles that validate, conform and pass their own unit tests.

Every ingestion pattern is generated into the prepared repository copy (so the shared includes
and the shared library resolve), then validated --strict for dev/test/prod, checked for
conformance and planned in dev.
`bundles/sales/orders` must equal a fresh generation from its recorded answers, so the committed
example never drifts from the template.
"""

from __future__ import annotations

import filecmp
import importlib.util
import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest
import yaml

from bundle_references import outside_references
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
    "include_dbt": "no",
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
    "tpl_jdbc": {
        "ingestion_pattern": "jdbc",
        "source_format": "json",
        "include_dashboard": "yes",
        "include_dbt": "yes",
    },
    "tpl_rest": {"ingestion_pattern": "rest", "source_format": "json", "include_dashboard": "no", "include_dbt": "yes"},
    "tpl_metadata": {"ingestion_pattern": "metadata-driven", "source_format": "csv", "include_dashboard": "yes"},
}
# Patterns whose code uses the shared library (src/dataplatform), installed as the bundle's wheel.
LIBRARY_PATTERNS = {"jdbc", "rest", "metadata-driven"}
CONFIG_SCHEMAS = REPO_ROOT / "src" / "config" / "schemas"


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
    uses_library = combo["ingestion_pattern"] in LIBRARY_PATTERNS
    assert ("dataplatform" in (config.get("artifacts") or {})) == uses_library
    tasks = [task for job in resources["jobs"].values() for task in job["tasks"]]
    assert any("dbt_task" in task for task in tasks) == (combo.get("include_dbt", BASE["include_dbt"]) == "yes")
    classic = [job for job in resources["jobs"].values() if job.get("job_clusters")]
    assert bool(classic) == (combo["ingestion_pattern"] == "jdbc")


@pytest.mark.parametrize("name", COMBINATIONS)
def test_ci_snippet_registers_what_the_product_uses(generated, repo, script_module, tmp_path, name):
    """ci-paths.snippet, pasted under `bundles:` in ci/bundle-paths.yml, triggers CI for every path the product uses."""
    changed_bundles = script_module("ci/scripts/changed_bundles.py")
    snippet = (generated[name] / "ci-paths.snippet").read_text(encoding="utf-8")
    registry_file = tmp_path / "bundle-paths.yml"
    registry_file.write_text("bundles:\n" + snippet, encoding="utf-8")
    registry = changed_bundles.load_registry(registry_file)
    folder = generated[name].relative_to(repo).as_posix()
    assert list(registry) == [folder]
    assert registry[folder].deploy == ("test", "prod")
    used = {f"{folder}/x", "bundles/_shared/targets.yml", *outside_references(repo, folder)}
    uncovered = sorted(p for p in used if not any(changed_bundles.glob_match(g, p) for g in registry[folder].paths))
    assert not uncovered, f"{name}: ci-paths.snippet misses {uncovered}"


def _wheels(config: dict) -> list[str]:
    """Library paths of every pipeline environment and job task (wheel installs of the shared library)."""
    resources = config["resources"]
    paths = [d for p in resources["pipelines"].values() for d in (p.get("environment") or {}).get("dependencies", [])]
    for job in resources["jobs"].values():
        paths += [lib["whl"] for task in job["tasks"] for lib in task.get("libraries", []) if "whl" in lib]
    return paths


def _raw(resource_file: Path) -> dict:
    """The `resources` mapping of one resource file, as written (template output, unresolved)."""
    return yaml.safe_load(resource_file.read_text(encoding="utf-8")).get("resources") or {}


@pytest.mark.parametrize("name", [n for n, c in COMBINATIONS.items() if c["ingestion_pattern"] in LIBRARY_PATTERNS])
def test_library_patterns_install_the_shared_wheel(cli, generated, repo, name):
    """The code that imports dataplatform runs where the bundle's wheel is installed.

    The artifact is built from the repository's src/dataplatform with the same command as the
    reference bundle (tests/contract/test_artifacts.py runs it), and every install points at the
    folder that build writes to.
    """
    config = validate(cli, generated[name], "test")
    artifact = config["artifacts"]["dataplatform"]
    library = (repo / "src" / "dataplatform").resolve()
    assert Path(artifact["path"]).resolve() == library
    reference = yaml.safe_load((REPO_ROOT / "bundles" / "reference" / "databricks.yml").read_text(encoding="utf-8"))
    assert artifact["build"] == reference["artifacts"]["dataplatform"]["build"]
    assert _wheels(config)
    # `validate` prints paths relative to the sync root, which depends on the sync paths: resolve the
    # paths as written instead, relative to the resource file that declares them (as the CLI does).
    written = []
    for path in (generated[name] / "resources").glob("*.yml"):
        written += [(path, w) for w in _wheels({"resources": {"pipelines": {}, "jobs": {}, **_raw(path)}})]
    assert len(written) == len(_wheels(config))
    for path, wheel in written:
        assert (path.parent / wheel).resolve() == library / "dist" / "*.whl", f"{path.name}: {wheel}"


def test_jdbc_extract_task_parameters_parse(cli, generated, job_module):
    """The extract task's resolved parameters pass the script's own parser and wire bronze and ops."""
    job = job_module("jdbc_incremental_extract")
    config = validate(cli, generated["tpl_jdbc"], "test")
    (task,) = [t for j in config["resources"]["jobs"].values() for t in j["tasks"] if t["task_key"] == "extract"]
    assert task["spark_python_task"]["python_file"].replace("\\", "/").endswith("src/jobs/jdbc_incremental_extract.py")

    args = job.parse_args(task["spark_python_task"]["parameters"])
    source = job.source_from_args(args)

    variables = {name: v["value"] for name, v in config["variables"].items()}
    assert job.target_of(args) == f"{variables['catalog']}.{variables['bronze_schema']}.tpl_jdbc"
    assert job.watermark_table_of(args) == f"{variables['catalog']}.{variables['ops_schema']}.jdbc_watermarks"
    # One high mark per bronze table, so two products reading the same source table never share one.
    assert source.key == job.target_of(args)
    assert (source.table, source.watermark_column) == (variables["source_table"], variables["watermark_column"])
    assert args.secret_scope == variables["secret_scope"]
    # The pipeline (transform task) reads the schema the extract appends to.
    pipeline = config["resources"]["pipelines"]["tpl_jdbc_pipeline"]
    assert pipeline["configuration"]["bronze_schema"] == variables["bronze_schema"]


# Datasets each generated pipeline declares (name -> kind), schema names as resolved for test.
EXPECTED_DATASETS = {
    "tpl_autoloader_json": {"bronze_crm.tpl_autoloader_json": "table"},
    "tpl_autoloader_csv": {"bronze_crm.tpl_autoloader_csv": "table"},
    "tpl_jdbc": {},  # bronze is written by the extract task, not the pipeline
    "tpl_rest": {"bronze_crm.tpl_rest": "table"},
    "tpl_metadata": {"bronze_crm.crm_tpl_metadata": "table"},  # the generator's <source>_<name>
}
# Silver is AUTO CDC (SCD 1) from a `<name>_changes` view; the other patterns use a materialized view.
CDC_PATTERNS = {"autoloader", "jdbc", "rest", "metadata-driven"}


@pytest.mark.parametrize("name", COMBINATIONS)
def test_generated_pipeline_graph(cli, generated, name):
    """The generated pipeline code reads exactly the configuration keys its bundle sets.

    Its files are imported with the fake `pyspark.pipelines` (tests/fake_dp.py), with the
    configuration as `bundle validate -t test` resolves it: a key the code reads but the bundle does
    not set fails the first update; a key the bundle sets but no code reads is a dead setting.
    """
    import fake_dp

    bundle = generated[name]
    config = validate(cli, bundle, "test")
    key = f"{name}_pipeline"
    pipeline = config["resources"]["pipelines"][key]
    # Paths of the resolved configuration point at the workspace copy: map them back to the bundle.
    synced = config["workspace"]["file_path"]
    configuration = {k: str(v).replace(synced, bundle.as_posix()) for k, v in pipeline["configuration"].items()}
    raw = yaml.safe_load((bundle / "resources" / f"{name}.pipeline.yml").read_text(encoding="utf-8"))
    (library,) = raw["resources"]["pipelines"][key]["libraries"]
    resources = bundle / "resources"
    root = (resources / raw["resources"]["pipelines"][key]["root_path"]).resolve()
    include = (resources / library["glob"]["include"]).resolve().relative_to(root).as_posix() + "/*"

    graph = fake_dp.load(root, configuration, include)

    assert set(configuration) - graph.conf_keys == set(), "configuration keys the code never reads"
    assert graph.targets() <= set(graph.datasets), "flows must write to declared datasets"
    pattern = COMBINATIONS[name]["ingestion_pattern"]
    expected = {**EXPECTED_DATASETS.get(name, {}), f"gold.{name}_by_day": "materialized_view"}
    if pattern in CDC_PATTERNS:
        expected.update({f"{name}_changes": "temporary_view", name: "streaming_table"})
    else:
        expected[name] = "materialized_view"
    assert {n: d.kind for n, d in graph.datasets.items()} == expected
    flows = {(flow.kind, flow.target) for flow in graph.flows}
    assert flows == ({("auto_cdc", name)} if pattern in CDC_PATTERNS else set())


def test_metadata_driven_definitions_are_valid(generated):
    """The generated source definition and rule set pass the repository's schemas and the library loader."""
    from dataplatform.ingestion.metadata_driven.model import load_sources
    from dataplatform.quality.rules import load_rule_set

    config = generated["tpl_metadata"] / "config"
    for folder, schema_file in (("sources", "source.schema.json"), ("quality", "rule_set.schema.json")):
        schema = json.loads((CONFIG_SCHEMAS / schema_file).read_text(encoding="utf-8"))
        for path in (config / folder).glob("*.yml"):
            jsonschema.validate(yaml.safe_load(path.read_text(encoding="utf-8")), schema)
    (source,) = load_sources(config / "sources")
    assert (source.name, source.keys, source.sequence_by) == ("tpl_metadata", ("order_id",), "updated_at")
    assert load_rule_set(config / "quality" / f"{source.rule_set}.yml").expectations("drop")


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


@pytest.mark.parametrize("name", COMBINATIONS)
def test_generated_python_passes_ruff(generated, name):
    """No unused import or undefined name left behind by a template branch (the product's ruff settings)."""
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "."],
        cwd=generated[name],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_generated_dbt_project_lints(generated, repo):
    """The dbt models lint from their folder (jinja templater), as the repository's src/dbt does."""
    dbt = generated["tpl_jdbc"] / "src" / "dbt"
    project = yaml.safe_load((dbt / "dbt_project.yml").read_text(encoding="utf-8"))
    assert project["name"] == project["profile"] == "sales_tpl_jdbc"
    assert "tpl_jdbc_by_day" in (dbt / "models" / "sources.yml").read_text(encoding="utf-8")
    # The product's .sqlfluff only switches the templater; dialect and rules come from the
    # repository's root .sqlfluff, which the prepared copy (deployable folders only) lacks.
    shutil.copy(REPO_ROOT / ".sqlfluff", repo / ".sqlfluff")
    result = subprocess.run(
        [sys.executable, "-m", "sqlfluff", "lint", "."], cwd=dbt, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]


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
@pytest.mark.parametrize("name", ["tpl_autoloader_json", "tpl_rest"])  # the two variants of the product library
def test_generated_unit_tests_pass(generated, name):
    """The generated product's own tests (pure DataFrame transformations on local Spark) pass."""
    bundle = generated[name]
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=bundle,
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]

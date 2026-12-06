"""Every pipeline of the reference bundles declares the datasets we expect, wired to its configuration.

Each `*.pipeline.yml` of bundles/reference and bundles/reference-sources is read as plain YAML (no
CLI needed). Its `configuration` is resolved the way `bundle deploy -t test` would resolve it, and
its source files are imported with the fake `pyspark.pipelines` module (tests/fake_dp.py). The test
then checks, per pipeline:
- the code reads only configuration keys the bundle sets, and the bundle sets no unused key;
- every AUTO CDC / append flow writes to a declared dataset;
- the declared datasets and their expectations are the ones listed in EXPECTED below.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

import fake_dp

REPO_ROOT = Path(__file__).resolve().parents[2]
REFERENCE_BUNDLES = ("bundles/reference", "bundles/reference-sources")
_REFERENCE = re.compile(r"\$\{([A-Za-z0-9_.]+)\}")

# Datasets per pipeline resource key: name -> kind. Tables published to another schema of the
# pipeline's catalog are `<schema>.<table>` (schema names as resolved for the test target).
EXPECTED: dict[str, dict[str, str]] = {
    "reference_s01_files": {
        "s01_order_lines_csv": "table",
        "s01_price_list_json": "table",
        "s01_shipments_parquet": "table",
        "s01_promotions_xml": "table",
    },
    "reference_s05_cdc": {
        "bronze_erp.s05_customer_changes": "table",
        "bronze_erp.s05_outlet_changes": "table",
        "s05_customer_cdc_feed": "temporary_view",
        "s05_customers_current": "streaming_table",
        "s05_customers_history": "streaming_table",
        "s05_outlet_cdc_feed": "temporary_view",
        "s05_outlets_history": "streaming_table",
        "s05_products_history": "streaming_table",
    },
    "reference_s06_silver": {
        "s06_order_lines_typed": "temporary_view",
        "s06_order_lines_quarantine": "table",
        "s06_order_lines": "streaming_table",
    },
    "reference_s07_gold": {
        "dim_date": "materialized_view",
        "dim_outlet": "materialized_view",
        "dim_product": "materialized_view",
        "fact_order_lines": "materialized_view",
        "agg_sales_daily": "materialized_view",
    },
    # Generated from src/config/sources/*.yml (enabled sources only): bronze, changes view, silver.
    "reference_s08_metadata": {
        "bronze_files.crm_outlets": "table",
        "outlets_changes": "temporary_view",
        "outlets": "streaming_table",
        "bronze_files.erp_products": "table",
        "products_changes": "temporary_view",
        "products": "streaming_table",
    },
    # bundles/reference-sources: scenarios that read a real source system.
    "reference_s02_relational": {"s02_outlets_federated": "materialized_view"},
    "reference_s03_api": {
        "bronze_api.s03_orders_api": "table",
        "s03_orders_parsed": "temporary_view",
        "s03_orders": "streaming_table",
    },
    "reference_s04_streaming": {
        "bronze_events.s04_cooler_events": "table",
        "s04_cooler_readings": "temporary_view",
        "s04_cooler_temperature_5min": "table",
    },
}
# Flows per pipeline: (kind, target). Pipelines not listed declare no separate flows.
EXPECTED_FLOWS: dict[str, set[tuple[str, str]]] = {
    "reference_s05_cdc": {
        ("auto_cdc", "s05_customers_current"),
        ("auto_cdc", "s05_customers_history"),
        ("auto_cdc", "s05_outlets_history"),
        ("auto_cdc_from_snapshot", "s05_products_history"),
    },
    "reference_s06_silver": {("auto_cdc", "s06_order_lines")},
    "reference_s08_metadata": {("auto_cdc", "outlets"), ("auto_cdc", "products")},
    "reference_s03_api": {("auto_cdc", "s03_orders")},
}
# Expectations per (pipeline, dataset): the rule set the dataset must carry.
EXPECTED_RULE_SETS: dict[tuple[str, str], str] = {
    ("reference_s06_silver", "s06_order_lines"): "orders",
    ("reference_s08_metadata", "outlets"): "outlets",
    ("reference_s08_metadata", "products"): "products",
}


def _pipeline_files() -> list[Path]:
    return sorted(p for b in REFERENCE_BUNDLES for p in (REPO_ROOT / b / "resources").glob("*.pipeline.yml"))


def _bundle_variables(bundle_dir: Path) -> dict[str, object]:
    """Variable defaults as the CLI resolves them: a default in _shared/variables.yml wins."""
    shared = yaml.safe_load((REPO_ROOT / "bundles/_shared/variables.yml").read_text(encoding="utf-8"))["variables"]
    own = yaml.safe_load((bundle_dir / "databricks.yml").read_text(encoding="utf-8")).get("variables", {})
    values = {k: v["default"] for k, v in own.items() if isinstance(v, dict) and "default" in v}
    values.update({k: v["default"] for k, v in shared.items() if isinstance(v, dict) and "default" in v})
    return values


def _resolve(value: object, variables: dict[str, object]) -> str:
    """Substitute ${var.*}, ${bundle.target} and ${workspace.file_path} (the synced repository root)."""
    known = {"bundle.target": "test", "workspace.file_path": REPO_ROOT.as_posix()}
    text = str(value)
    for _ in range(10):  # nested references (catalog -> domain)

        def replace(match: re.Match) -> str:
            name = match.group(1)
            if name.startswith("var.") and name[4:] in variables:
                return str(variables[name[4:]])
            return known.get(name, match.group(0))

        new = _REFERENCE.sub(replace, text)
        if new == text:
            break
        text = new
    if "${" in text:
        raise AssertionError(f"cannot resolve {value!r} (got {text!r})")
    return text


def _pipelines() -> list[tuple[str, Path, dict]]:
    found = []
    for path in _pipeline_files():
        for key, pipeline in yaml.safe_load(path.read_text(encoding="utf-8"))["resources"]["pipelines"].items():
            found.append((key, path, pipeline))
    return found


PIPELINES = _pipelines()


def test_every_expected_pipeline_exists():
    assert set(EXPECTED) <= {key for key, _, _ in PIPELINES}


@pytest.mark.parametrize(("key", "path", "pipeline"), PIPELINES, ids=[p[0] for p in PIPELINES])
def test_pipeline_graph(key, path, pipeline):
    if "gateway_definition" in pipeline or "ingestion_definition" in pipeline:
        pytest.skip("Lakeflow Connect pipelines have no source code")
    variables = _bundle_variables(path.parent.parent)
    configuration = {k: _resolve(v, variables) for k, v in (pipeline.get("configuration") or {}).items()}
    root = (path.parent / pipeline["root_path"]).resolve()
    (library,) = pipeline["libraries"]
    include = (path.parent / library["glob"]["include"]).resolve().relative_to(root).as_posix()
    include = include + "/*" if include.endswith("**") else include

    graph = fake_dp.load(root, configuration, include)

    assert set(configuration) - graph.conf_keys == set(), "configuration keys the code never reads"
    assert graph.targets() <= set(graph.datasets), "flows must write to declared datasets"
    assert {name: d.kind for name, d in graph.datasets.items()} == EXPECTED[key]
    assert {(flow.kind, flow.target) for flow in graph.flows} == EXPECTED_FLOWS.get(key, set())
    for (pipeline_key, dataset), rule_set in EXPECTED_RULE_SETS.items():
        if pipeline_key == key:
            from dataplatform.quality.rules import load_rule_set

            rules = load_rule_set(REPO_ROOT / "src/config/quality" / f"{rule_set}.yml")
            declared = set(graph.datasets[dataset].expectations)  # (action, name, constraint)
            assert declared == {(r.action, r.name, r.constraint) for r in rules.rules}


def test_sql_scd2_flows_never_track_load_columns():
    """A SQL AUTO CDC flow lists its untracked columns by hand: every audit column must be on the list.

    A new audit column missing from TRACK HISTORY ... EXCEPT would open a new SCD2 version on every
    load (the Python flows use dataplatform.common.audit.AUDIT_COLUMNS directly).
    """
    from dataplatform.common.audit import AUDIT_COLUMNS

    track = re.compile(r"TRACK\s+HISTORY\s+ON\s+\*\s+EXCEPT\s*\(([^)]*)\)", re.IGNORECASE)
    sequence = re.compile(r"SEQUENCE\s+BY\s+(\w+)", re.IGNORECASE)
    files = sorted((REPO_ROOT / "src/pipelines").rglob("*.sql"))
    checked = 0
    for path in files:
        text = path.read_text(encoding="utf-8")
        for match in track.finditer(text):
            untracked = {c.strip() for c in match.group(1).split(",")}
            (sequence_by,) = sequence.findall(text[: match.start()])[-1:]
            assert {*AUDIT_COLUMNS, sequence_by} <= untracked, path.name
            checked += 1
    assert checked, "no SQL SCD2 flow found: update this test"


LEGACY = re.compile(r"^\s*import dlt|\bLIVE\.|APPLY\s+CHANGES|dbfs:/|/mnt/|\bdlt\.", re.IGNORECASE | re.MULTILINE)


def test_pipeline_sources_use_current_apis_only():
    """No `dlt` module, LIVE schema, APPLY CHANGES, DBFS or mounts (design section 6.1)."""
    sources = [p for p in (REPO_ROOT / "src/pipelines").rglob("*") if p.suffix in (".py", ".sql")]
    assert sources
    offenders = [p.relative_to(REPO_ROOT).as_posix() for p in sources if LEGACY.search(p.read_text(encoding="utf-8"))]
    assert offenders == []

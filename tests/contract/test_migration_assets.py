"""The migration toolkit's assets stay consistent with what reads them.

- SQL parses in its dialect: the T-SQL files (`synapse.sql`, `inventory.sql`) with sqlfluff's `tsql`
  (the repository-wide lint skips them, .sqlfluffignore), every `databricks.sql` and the examples'
  `sample_data.sql` with the repository's configuration (dialect `databricks`, placeholder templater
  for `:catalog`).
- The inventory templates are header-only CSVs whose columns are documented, and `inventory.sql`
  returns exactly the columns of `synapse_objects.csv`, so its result pastes into the template.
- The Lakebridge templates use only fields of the Lakebridge v0.16 configuration classes
  (TranspileConfig version 3, ReconcileConfig version 2, TableRecon version 2): a misspelt key
  would only show when the CLI loads the file, on someone's machine.
- Every repository link of the toolkit's Markdown files resolves, and the examples indexes list
  every example.
- Every reconciliation wave file matches the wave schema (editors validate with the schema; the
  job validates in code, without jsonschema; tests/unit/test_reconcile_wave.py checks that both
  give the same verdict, case by case).
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import jsonschema
import pytest
import yaml
from sqlfluff.core import FluffConfig, Linter

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION = REPO_ROOT / "migration"
INVENTORY = MIGRATION / "inventory"
SYNAPSE = MIGRATION / "synapse"
LAKEBRIDGE = MIGRATION / "lakebridge"
WAVES = sorted((MIGRATION / "reconciliation" / "config" / "waves").glob("*.yml"))
WAVE_SCHEMA = REPO_ROOT / "src" / "config" / "schemas" / "reconciliation_wave.schema.json"

TSQL_FILES = [*sorted(SYNAPSE.glob("examples/*/synapse.sql")), SYNAPSE / "scripts" / "inventory.sql"]
# The converted examples and the sample data the job reference_sql_examples loads before them.
DATABRICKS_FILES = [*sorted(SYNAPSE.glob("examples/*/databricks.sql")), SYNAPSE / "examples" / "sample_data.sql"]
TEMPLATES = sorted(INVENTORY.glob("*.csv"))
MARKDOWN = sorted([*MIGRATION.rglob("*.md"), *(REPO_ROOT / "docs" / "migration").glob("*.md")])

# Columns every template ends with, for people; described once in the inventory README's intro.
PEOPLE_COLUMNS = ("wave", "owner", "status", "notes")

# Fields of the Lakebridge v0.16 configuration classes (docs/superpowers/plans/...phase-5... "Verified facts").
TRANSPILE_KEYS = {
    "version",
    "transpiler_config_path",
    "source_dialect",
    "input_source",
    "output_folder",
    "error_file_path",
    "sdk_config",
    "skip_validation",
    "include_llm",
    "catalog_name",
    "schema_name",
    "transpiler_options",
}
RECONCILE_KEYS = {
    "version",
    "report_type",
    "source",
    "target",
    "metadata_config",
    "job_overrides",
    "hash_expression_overrides",
}
SOURCE_KEYS = {"dialect", "catalog", "schema", "uc_connection_name"}
TARGET_KEYS = {"catalog", "schema"}
METADATA_KEYS = {"catalog", "schema", "volume"}
REPORT_TYPES = {"schema", "row", "data", "all"}
TABLE_KEYS = {
    "source_name",
    "target_name",
    "join_columns",
    "select_columns",
    "drop_columns",
    "column_mapping",
    "transformations",
    "column_thresholds",
    "table_thresholds",
    "filters",
    "aggregates",
}

_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
_CODE = re.compile(r"`[^`\n]*`")
_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def parse_problems(sql: str, config: FluffConfig) -> list[str]:
    """Templating and parse errors, and every segment sqlfluff could not parse."""
    parsed = Linter(config=config).parse_string(sql)
    problems = [f"line {error.line_no}: {error.desc()}" for error in parsed.violations]
    if parsed.tree is None:
        return [*problems, "no parse tree"]
    unparsable = parsed.tree.recursive_crawl("unparsable")
    return problems + [f"unparsable: {segment.raw[:80]!r}" for segment in unparsable]


def final_select_columns(sql: str) -> list[str]:
    """Output column names of the outer SELECT of a T-SQL `WITH ... SELECT` statement."""
    tree = Linter(config=FluffConfig(overrides={"dialect": "tsql"})).parse_string(sql).tree
    statement = next(tree.recursive_crawl("with_compound_statement"))
    outer = [segment for segment in statement.segments if segment.is_type("select_statement")][-1]
    clause = next(outer.recursive_crawl("select_clause", recurse_into=False))
    columns = []
    for element in clause.recursive_crawl("select_clause_element", recurse_into=False):
        # The alias when there is one, else the column reference's last part (i.object_type).
        alias = next(element.recursive_crawl("alias_expression", recurse_into=False), element)
        columns.append(list(alias.recursive_crawl("identifier"))[-1].raw)
    return columns


def broken_links(path: Path) -> list[str]:
    """Relative link targets of a Markdown file that do not exist (code blocks and spans skipped)."""
    text = _CODE.sub("", _FENCE.sub("", path.read_text(encoding="utf-8")))
    broken = []
    for target in _LINK.findall(text):
        if _SCHEME.match(target) or target.startswith("#"):
            continue
        if not (path.parent / target.split("#", 1)[0]).exists():
            broken.append(target)
    return broken


def documented_columns(readme: str, template: str) -> set[str]:
    """Column names in the first cell of the table rows under the README heading `## <template>`."""
    section = readme.split(f"\n## {template}\n", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("| `")]
    return {name for row in rows for name in re.findall(r"`([a-z0-9_]+)`", row.split("|")[1])}


# --- helpers ---------------------------------------------------------------------------------


def test_parse_problems_reports_unparsable_sql():
    tsql = FluffConfig(overrides={"dialect": "tsql"})
    assert parse_problems("SELECT TOP (1) a FROM t;", tsql) == []
    assert parse_problems("SELECT a FROM t WHERE;", tsql)


def test_final_select_columns_reads_aliases_and_column_names():
    sql = "WITH c AS (SELECT 1 AS inner_only)\nSELECT c.a, CAST(c.b AS INT) AS b2, '' AS notes FROM c;"
    assert final_select_columns(sql) == ["a", "b2", "notes"]


def test_broken_links_skips_urls_anchors_and_code(tmp_path):
    (tmp_path / "there.md").write_text("x", encoding="utf-8")
    page = tmp_path / "page.md"
    page.write_text(
        "[ok](there.md#part) [web](https://example.com) [anchor](#top) `[code](no.md)`\n"
        "```\n[block](no.md)\n```\n[missing](gone.md)\n",
        encoding="utf-8",
    )
    assert broken_links(page) == ["gone.md"]


# --- SQL -------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", TSQL_FILES, ids=_rel)
def test_tsql_file_parses(path):
    assert parse_problems(path.read_text(encoding="utf-8"), FluffConfig(overrides={"dialect": "tsql"})) == []


@pytest.mark.parametrize("path", DATABRICKS_FILES, ids=_rel)
def test_databricks_file_parses_with_the_repository_config(path):
    config = FluffConfig.from_path(str(REPO_ROOT))
    assert parse_problems(path.read_text(encoding="utf-8"), config) == []


def test_every_example_has_both_sides():
    folders = sorted(path for path in (SYNAPSE / "examples").iterdir() if path.is_dir())
    assert folders
    for folder in folders:
        assert sorted(path.name for path in folder.glob("*.sql")) == ["databricks.sql", "synapse.sql"], folder.name


def test_synapse_inventory_returns_the_template_columns():
    query = (SYNAPSE / "scripts" / "inventory.sql").read_text(encoding="utf-8")
    header = (INVENTORY / "synapse_objects.csv").read_text(encoding="utf-8").splitlines()[0].split(",")
    assert final_select_columns(query) == header


# --- inventory templates ---------------------------------------------------------------------


def test_inventory_has_the_five_templates():
    assert [path.name for path in TEMPLATES] == [
        "adf_pipelines.csv",
        "powerbi_datasets.csv",
        "sources.csv",
        "synapse_objects.csv",
        "waves.csv",
    ]


@pytest.mark.parametrize("path", TEMPLATES, ids=_rel)
def test_template_is_a_header_only_csv_of_snake_case_columns(path):
    with path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.reader(file))
    assert len(rows) == 1, "templates hold no example rows: they would be copied into real inventories"
    header = rows[0]
    assert len(set(header)) == len(header)
    assert all(re.fullmatch(r"[a-z][a-z0-9_]*", column) for column in header), header
    assert header[-3:] == ["owner", "status", "notes"]


@pytest.mark.parametrize("path", TEMPLATES, ids=_rel)
def test_template_columns_are_documented(path):
    readme = (INVENTORY / "README.md").read_text(encoding="utf-8")
    header = set(path.read_text(encoding="utf-8").splitlines()[0].split(","))
    documented = documented_columns(readme, path.name)
    assert documented <= header, f"documented but not in the template: {sorted(documented - header)}"
    assert header - documented <= set(PEOPLE_COLUMNS), (
        f"undocumented: {sorted(header - documented - set(PEOPLE_COLUMNS))}"
    )


def test_people_columns_are_described_in_the_inventory_readme():
    intro = (INVENTORY / "README.md").read_text(encoding="utf-8").split("\n## ", 1)[0]
    assert all(f"`{column}`" in intro for column in PEOPLE_COLUMNS)


# --- Lakebridge ------------------------------------------------------------------------------


def test_transpile_config_has_only_transpile_config_fields():
    config = yaml.safe_load((LAKEBRIDGE / "transpile" / "config.yml").read_text(encoding="utf-8"))
    assert config["version"] == 3
    assert set(config) <= TRANSPILE_KEYS, sorted(set(config) - TRANSPILE_KEYS)
    assert config["source_dialect"] in {"synapse", "mssql"}
    assert isinstance(config["skip_validation"], bool)
    assert config["include_llm"] is False  # Switch is experimental: opt-in, its own command


def _reconcile_config() -> dict:
    return yaml.safe_load((LAKEBRIDGE / "reconcile" / "reconcile.yml").read_text(encoding="utf-8"))


def test_reconcile_config_has_only_reconcile_config_fields():
    config = _reconcile_config()
    assert config["version"] == 2
    assert set(config) <= RECONCILE_KEYS, sorted(set(config) - RECONCILE_KEYS)
    assert config["report_type"] in REPORT_TYPES
    assert set(config["source"]) == SOURCE_KEYS  # uc_connection_name: required for every non-Databricks source
    assert set(config["target"]) == TARGET_KEYS
    assert set(config["metadata_config"]) == METADATA_KEYS
    assert config["metadata_config"]["schema"] == "reconciliation"  # next to the reconciliation job's results


def test_table_configuration_is_named_after_the_reconcile_config():
    config = _reconcile_config()
    source = config["source"]
    expected = f"recon_config_{source['dialect']}_{source['uc_connection_name']}_{config['report_type']}.json"
    assert [path.name for path in (LAKEBRIDGE / "reconcile").glob("recon_config_*.json")] == [expected]


def test_table_configuration_has_only_table_fields():
    (path,) = (LAKEBRIDGE / "reconcile").glob("recon_config_*.json")
    config = json.loads(path.read_text(encoding="utf-8"))
    assert config["version"] == 2
    assert set(config) == {"version", "tables"}
    assert config["tables"]
    for table in config["tables"]:
        assert set(table) <= TABLE_KEYS, sorted(set(table) - TABLE_KEYS)
        assert {"source_name", "target_name"} <= set(table)


# --- Markdown --------------------------------------------------------------------------------


@pytest.mark.parametrize("path", MARKDOWN, ids=_rel)
def test_repository_links_resolve(path):
    assert broken_links(path) == []


def test_adf_readme_lists_every_example_pipeline():
    readme = (MIGRATION / "adf" / "README.md").read_text(encoding="utf-8")
    examples = readme.split("\n## Examples\n", 1)[1]
    listed = set(re.findall(r"`(pl_\w+)`", examples))
    pipelines = {path.stem for path in (MIGRATION / "adf" / "examples" / "factory" / "pipeline").glob("*.json")}
    assert listed == pipelines


def test_synapse_readme_lists_every_example():
    readme = (SYNAPSE / "README.md").read_text(encoding="utf-8")
    listed = set(re.findall(r"\]\(examples/([^)/]+)\)", readme))
    assert listed == {path.name for path in (SYNAPSE / "examples").iterdir() if path.is_dir()}


# --- reconciliation waves --------------------------------------------------------------------


def _schema_errors(document: dict) -> list[str]:
    schema = json.loads(WAVE_SCHEMA.read_text(encoding="utf-8"))
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(document), key=lambda e: list(e.path))
    return [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errors]


def test_wave_schema_is_valid_json_schema():
    jsonschema.Draft202012Validator.check_schema(json.loads(WAVE_SCHEMA.read_text(encoding="utf-8")))


def test_there_is_an_example_wave():
    assert [path.name for path in WAVES] == ["wave_01_sales.yml"]


@pytest.mark.parametrize("path", WAVES, ids=_rel)
def test_wave_file_matches_the_schema(path):
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert _schema_errors(document) == []
    assert document["wave"] == path.stem  # the job's wave parameter names the file


# --- guides ----------------------------------------------------------------------------------

GUIDES = REPO_ROOT / "docs" / "migration"


def test_guides_and_cutover_templates_exist():
    assert sorted(path.name for path in GUIDES.glob("*.md")) == [
        "adf-mapping.md",
        "index.md",  # the section page of the documentation site
        "phased-approach.md",
        "reconciliation.md",
        "synapse-mapping.md",
    ]
    assert sorted(path.name for path in (MIGRATION / "cutover").glob("*.md")) == ["checklist.md", "runbook-template.md"]


def test_adf_guide_maps_every_activity_and_trigger_the_inventory_knows(script_module):
    adf_inventory = script_module("migration/adf/scripts/adf_inventory.py")
    guide = (GUIDES / "adf-mapping.md").read_text(encoding="utf-8")
    missing = [
        name for name in [*adf_inventory.ACTIVITY_TARGETS, *adf_inventory.TRIGGER_TARGETS] if f"`{name}`" not in guide
    ]
    assert missing == []


def test_synapse_guide_links_every_example():
    guide = (GUIDES / "synapse-mapping.md").read_text(encoding="utf-8")
    linked = set(re.findall(r"migration/synapse/examples/([^/)]+)", guide))
    assert linked == {path.name for path in (SYNAPSE / "examples").iterdir() if path.is_dir()}

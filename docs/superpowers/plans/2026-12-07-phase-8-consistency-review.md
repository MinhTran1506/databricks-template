# Phase 8 — Consistency Review Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The consistency pass of design §12 row 8: cross-references valid, the configuration reference covers every variable, and the repository agrees with itself and with its documentation. It fixes what the Phase 7 writers found in the repository (`.cache/phase7-findings.md`, verified 2026-12-07), closes the two Phase 8 follow-ups of PROGRESS.md (deprecated `IDENTIFIER` concatenation, `system.data_quality_monitoring`), and records every place where the repository differs from the design on purpose.

**Architecture:** No new subsystem. Each fix lands where the thing it fixes lives, with a test that would have caught it:
- contract tests for values that must agree across Terraform, the bundles and the template;
- local-Spark unit tests for the rewritten cost views (system tables swapped for temporary views, as `test_optimize_report.py` does);
- a conformance rule for `performance_target`;
- unit tests for the CI guards.

Text-only corrections are checked by the existing docs gates (strict build, register, error quotes). The design differences go to PROGRESS.md "Decisions", where the repository wins.

**Tech Stack:** Terraform (tfvars, layer 30), Databricks SQL (system tables), bundle YAML, Python 3.12 (ci/scripts, pytest, local Spark 4.3), MkDocs.

## Global Constraints

- Current Databricks APIs only (no DBFS mounts, Hive metastore, `import dlt`, APPLY CHANGES, `/Workspace/Shared`); Unity Catalog, serverless, declarative, incremental, `CLUSTER BY AUTO`.
- Reuse, never duplicate: shared library, naming helpers, bundle variables (`${var.performance_target}`), `ci/scripts/lib.sh`, the existing test layout (`tests/unit`, `tests/contract`, `tests/bundles`).
- Every file complete, no TODOs; comments explain why. Flags as the register has them ([PUBLIC PREVIEW], [BETA], …); a new flag gets a register row with date and source.
- No secrets, company names, IDs or IPs: `<<FILL_ME>>`. Never pick a Databricks profile (`--profile <your-profile>`).
- Run tools from the repository root (`uv run --frozen …`), never `uv run` inside a bundle folder.
- `docs/reference/configuration.md` is generated: after a change to a variable, run `uv run --frozen python ci/scripts/config_reference.py --write`.
- Commit only when the user asks; message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Verified facts (2026-12-07)

**IDENTIFIER** (Learn, IDENTIFIER clause, 2026-10-15): the `strExpr` form (`IDENTIFIER(:a || '.' || :b)`) is deprecated from Databricks Runtime 18.0.

On Databricks SQL and DBR 18.0+, `IDENTIFIER` may replace any part of a multipart name (`IDENTIFIER(:catalog).IDENTIFIER(:schema).v`). Before 18.0 that form is a parse error.

Checked locally:
- Spark 4.3 runs `IDENTIFIER(:c).IDENTIFIER(:s).t`, and `IDENTIFIER(:s).t` with a back-quoted two-part value (`` `cat`.`gold` ``, what `backfill_driver.py` passes through `qualified()`).
- sqlfluff parses the multipart form; it does not parse the coalesced form `IDENTIFIER(:a '.' :b)`.
- SQL file tasks run on SQL warehouses (Databricks SQL), `backfill_driver.py` on serverless job compute (current runtime).

**Performance mode** (Learn, performance modes, 2026-11-18):
- Serverless jobs and pipelines default to **performance-optimized** whether created in the UI, the API, bundles or Terraform. "If you omit `performance_target`, the job uses performance-optimized mode."
- The mode applies to serverless notebook, Python script, wheel, JAR and dbt tasks and to "serverless pipelines run from a pipeline task" ("A serverless pipeline uses the performance mode of the job that runs it").
- It does not apply to SQL warehouses or classic compute.
- Design §5.1 and `bundles/_shared/variables.yml` intend STANDARD for scheduled batch. Seven serverless jobs omit the field:
  - `bundles/sales/orders/resources/orders.job.yml`;
  - the template's main job;
  - the resource-library `file_arrival`, `lakeflow_connect`, `condition_and_run_job`, `classic_fallback` (classic, not affected) and `table_update` (SQL only, not affected).

**Continuous pipelines** (Learn, pipeline mode, 2026-11-24): the pipeline-level `continuous` setting "is not being removed, but Databricks discourages its use for new pipelines in favor of the continuous job pattern". A continuous job allows standard mode; keep the pipeline triggered.

**Serverless cost tags** (Learn, usage-detail-tags 2026-11-12, serverless-billing 2026-11-20, billing 2026-11-23, jobs system tables 2026-11-20):
- Serverless usage `custom_tags` carry the serverless usage policy tags [PUBLIC PREVIEW]; job and pipeline tags are not listed.
- `usage_metadata.job_id` is set for serverless jobs and job compute, `usage_metadata.dlt_pipeline_id` for pipelines.
- `system.lakeflow.jobs.tags` and `system.lakeflow.pipelines.tags` are maps in SCD2 tables. The latest row per (`workspace_id`, id) by `change_time` holds the current tags.
- For attribution of past usage, deleted jobs keep their last tags: do not filter `delete_time`.
- `system.lakeflow` covers the querying workspace's region only.

**Data quality monitoring** (Learn, anomaly detection results, 2026-10-12): `system.data_quality_monitoring.table_results` holds every result of the metastore "and includes sample values from tables in each catalog". "Only account admins can access this table, and they must grant access to others as needed."

**Secret scope CLI** (Databricks CLI 1.30.0 `secrets create-scope --help`): flags `--initial-manage-principal`, `--json`, `--scope-backend-type` only. A Key Vault scope goes in `--json`, with `backend_azure_keyvault {resource_id, dns_name}`.

**Legacy features** (provider docs, `databricks_disable_legacy_features_setting`): no deprecation notice. It applies to workspaces created after it is on; layer 30 also sets `disable_legacy_dbfs` and `disable_legacy_access` per workspace, so layer 15's place in the order is not a gap.

**Repository facts:**
- `bundles/sales/orders` must equal a fresh template generation (`test_example_product_matches_template`), so its `CODEOWNERS.snippet` and `ci-paths.snippet` stay.
- The generated metadata-driven config is already validated by `test_metadata_driven_definitions_are_valid`; committed products under `bundles/` are not.
- uc-domain validates domain codes with `^[a-z][a-z0-9_]{1,29}$`, the template with `{1,30}`.
- Prod `governed_tags.domain.values` is `["platform", "sales"]`, while dev and test define a `reference` domain whose catalog carries `domain = reference`.
- `system_table_readers` reaches only the managing environment (prod, `manage_shared_objects`): the test run SP that owns the test observability views has no grant.

## File structure

```text
tests/contract/test_consistency.py        # new: values that must agree across Terraform, bundles, template
tests/unit/test_cost_views.py             # new: v_cost_daily / v_untagged_cost on local Spark
infra/envs/prod/30-databricks-workspace.tfvars, infra/layers/30-databricks-workspace/{main,variables}.tf
infra/modules/workspace/system-schemas/variables.tf
bundles/platform-observability/src/sql/*.sql, bundles/platform-observability/README.md
src/jobs/sql/{optimize_report,s09_sales_by_outlet_day}.sql, bundles/_shared/resource-library/src/example_query.sql
ci/scripts/{check_bundle_conformance,changed_layers}.py, tests/bundles/test_conformance.py, tests/unit/test_changed_layers.py
ci/scripts/test.sh (+ tests/unit/test_ci_scripts.py)
tests/contract/test_config_schemas.py
templates/data-product/databricks_template_schema.json, templates/.../{{.product_name}}.job.yml.tmpl, bundles/sales/orders/resources/orders.job.yml
bundles/_shared/resource-library/resources/{file_arrival,lakeflow_connect,condition_and_run_job,continuous_pipeline}.job.yml
.editorconfig, CONTRIBUTING.md                       # design §2 root files (LICENSE: the company's choice)
README/doc corrections (Task 7), PROGRESS.md decisions (Task 8)
```

---

### Task 1: Values that agree across Terraform, bundles and the template

**Files:**
- Create: `tests/contract/test_consistency.py`
- Modify: `infra/envs/prod/30-databricks-workspace.tfvars` (governed tag `domain` values; `system_table_readers`)
- Modify: `templates/data-product/databricks_template_schema.json:10` (domain pattern)
- Modify: `infra/layers/30-databricks-workspace/variables.tf` (`system_table_readers` description), `infra/modules/workspace/system-schemas/variables.tf` (`readers` description)
- Modify: `bundles/platform-observability/README.md` ("How access works"), `bundles/reference/resources/table_maintenance.job.yml:8-9`
- Regenerate: `docs/reference/configuration.md`

**Interfaces:**
- Produces: `tests/contract/test_consistency.py` with the helpers `tfvars_block(text, name) -> str` (the body of a top-level `name = {` block, by brace depth) and `domain_keys(text) -> set[str]`. Tasks 3 and 4 add tests to this file.

- [ ] **Step 1: Write the failing tests**

```python
"""Values that must agree across Terraform, the bundles and the template (design §12, Phase 8).

Each test names a rule that one file states and another relies on; a mismatch only shows up on a
workspace (a refused tag, a domain code the template accepts and Terraform rejects).
The tfvars are read as text: `terraform fmt` fixes their layout (two-space indents, `key = {` blocks).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ENVS = REPO_ROOT / "infra" / "envs"
LAYER30 = "30-databricks-workspace.tfvars"


def tfvars_block(text: str, name: str) -> str:
    """The body of the top-level block `name = { ... }` (matching braces, comments ignored)."""
    match = re.search(rf"^{re.escape(name)}\s*=\s*\{{", text, re.MULTILINE)
    assert match, f"no block {name}"
    depth, start = 1, match.end()
    for index in range(start, len(text)):
        line_start = text.rfind("\n", 0, index) + 1
        if "#" in text[line_start:index]:
            continue  # inside a comment
        depth += {"{": 1, "}": -1}.get(text[index], 0)
        if depth == 0:
            return text[start:index]
    raise AssertionError(f"unbalanced block {name}")


def domain_keys(text: str) -> set[str]:
    """The keys of the top-level `domains` map: the lines `  <key> = {` at the first indent."""
    return set(re.findall(r"^  ([a-z][a-z0-9_]*) = \{", tfvars_block(text, "domains"), re.MULTILINE))


def test_tfvars_helpers_read_blocks_and_keys():
    text = "domains = {\n  a = {\n    x = { y = 1 } # }\n  }\n  b_2 = {}\n}\nother = {}\n"
    assert domain_keys(text) == {"a", "b_2"}


def _managing_environment() -> Path:
    managing = [
        p
        for p in sorted(ENVS.glob(f"*/{LAYER30}"))
        if re.search(r"^manage_shared_objects\s*=\s*true", p.read_text(encoding="utf-8"), re.MULTILINE)
    ]
    assert len(managing) == 1, "exactly one environment manages the metastore-wide objects"
    return managing[0]


def test_every_domain_is_an_allowed_value_of_the_governed_domain_tag():
    # Governed tags are account-wide: the managing environment's policy must allow every domain
    # that any environment's catalogs are tagged with (uc-domain tags each catalog domain=<key>).
    policy = tfvars_block(_managing_environment().read_text(encoding="utf-8"), "governed_tags")
    values = set(re.findall(r'"([a-z0-9_]+)"', tfvars_block(policy, "  domain").split("values", 1)[1].split("]", 1)[0]))
    domains = set().union(*(domain_keys(p.read_text(encoding="utf-8")) for p in ENVS.glob(f"*/{LAYER30}")))
    assert domains - values == set(), "add these domains to governed_tags.domain.values"


def test_template_domain_codes_are_codes_terraform_accepts():
    schema = json.loads(
        (REPO_ROOT / "templates" / "data-product" / "databricks_template_schema.json").read_text(encoding="utf-8")
    )
    module = (REPO_ROOT / "infra" / "modules" / "workspace" / "uc-domain" / "variables.tf").read_text(encoding="utf-8")
    terraform = re.search(r'regex\("(\^\[a-z\]\[a-z0-9_\]\{1,\d+\}\$)", var\.domain\)', module).group(1)
    assert schema["properties"]["domain"]["pattern"] == terraform
```

`tfvars_block(policy, "  domain")` must find the nested `  domain = {` block: widen the helper's pattern to allow leading spaces in `name` (the `re.escape(name)` already keeps them; the `^` with `re.MULTILINE` matches line starts). Run the helper test to confirm.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run --frozen pytest tests/contract/test_consistency.py -q`
Expected:
- `test_tfvars_helpers_read_blocks_and_keys` passes.
- The two rule tests FAIL: `{'reference'}` is missing from the values, and the patterns are `{1,30}` vs `{1,29}`.

- [ ] **Step 3: Fix the values**

`infra/envs/prod/30-databricks-workspace.tfvars`:
```hcl
  domain = {
    description = "Owning data domain."
    # Account-wide: every domain of every environment (dev and test also have `reference`).
    values = ["platform", "reference", "sales"] # <<FILL_ME>> keep in sync with the domains maps
  }
```
and
```hcl
# Identities that query system tables directly. The run SP of this environment is added
# automatically. Grants are metastore-wide and made only here (manage_shared_objects), so list
# the identities of the other environments too: the test run SP owns the test observability
# views, the dev deploy SP deploys shared dev, and engineers developing platform-observability
# or the table maintenance report in dev run them as themselves.
system_table_readers = [
  "grp-dbx-platform-admins", # <<FILL_ME>> add FinOps / security groups
  "<<FILL_ME>>",             # test run SP (application ID)
  "<<FILL_ME>>",             # dev deploy SP (application ID), for the shared dev deployment
  "<<FILL_ME>>",             # group of the engineers who develop platform-observability in dev
]
```
- `templates/data-product/databricks_template_schema.json`: `"pattern": "^[a-z][a-z0-9_]{1,29}$"` for `domain`. The catalog name `<env>_<domain>` stays within the uc-domain limit.
- Layer 30 and module descriptions: "Groups (names) or service principals (application IDs) that may query system tables. Applied only where manage_shared_objects = true, so list the other environments' identities too (test run SP, dev deploy SP, engineers developing in dev)."
- `bundles/platform-observability/README.md` "How access works":
  - the system-table bullet becomes "readable only by the identities in layer 30 `system_table_readers` of the managing environment (prod), plus prod's run service principal: list the test run SP and, for dev, the engineers' group there";
  - the dev bullet says "add the platform engineers' group to `system_table_readers` in the prod tfvars (system-table grants are made from prod only)".
- `table_maintenance.job.yml:8-9`: "Reads system.storage: layer 30 of the managing environment (prod) grants it to the identities in system_table_readers (test run SP, engineers for dev deploys)."

- [ ] **Step 4: Run tests and regenerate the reference**

Run: `uv run --frozen pytest tests/contract/test_consistency.py -q && uv run --frozen python ci/scripts/config_reference.py --write && bash ci/scripts/tf-check.sh`
Expected: tests pass; configuration.md shows the new description; tf-check passes (fmt keeps the list aligned).

---

### Task 2: IDENTIFIER without string concatenation

**Files:**
- Modify (one line or two each): `bundles/platform-observability/src/sql/{v_cost_daily,v_job_failures,v_job_runs,v_pipeline_updates,v_untagged_cost,v_warehouse_query_stats}.sql`, `bundles/_shared/resource-library/src/example_query.sql`, `src/jobs/sql/optimize_report.sql`, `src/jobs/sql/s09_sales_by_outlet_day.sql`
- Modify: `tests/unit/test_optimize_report.py:18-19`, `tests/contract/test_sql_tasks.py:49`, `docs/standards/coding.md:74-79`, `PROGRESS.md` (follow-up removed, decision row)
- Test: `tests/contract/test_sql_tasks.py`

- [ ] **Step 1: Write the failing test** (append to `tests/contract/test_sql_tasks.py`)

```python
_CONCATENATED_IDENTIFIER = re.compile(r"IDENTIFIER\([^)]*\|\|")


def test_identifier_names_are_not_concatenated():
    """`IDENTIFIER(:a || '.' || :b)` is deprecated from Runtime 18.0: one IDENTIFIER per name part."""
    sql_files = [
        *REPO_ROOT.glob("bundles/**/*.sql"),
        *REPO_ROOT.glob("src/**/*.sql"),
        *REPO_ROOT.glob("migration/**/*.sql"),
    ]
    offenders = [
        p.relative_to(REPO_ROOT).as_posix()
        for p in sql_files
        if _CONCATENATED_IDENTIFIER.search(_NOT_CODE.sub(" ", p.read_text(encoding="utf-8")))
    ]
    assert offenders == [], "use IDENTIFIER(:catalog).IDENTIFIER(:schema).name"
```

- [ ] **Step 2: Run it to verify it fails**

Run: `uv run --frozen pytest tests/contract/test_sql_tasks.py -q -k concatenated`
Expected: FAIL, listing the 9 files.

- [ ] **Step 3: Rewrite the names**

- `CREATE OR REPLACE VIEW IDENTIFIER(:catalog || '.' || :schema || '.v_x')` → `CREATE OR REPLACE VIEW IDENTIFIER(:catalog).IDENTIFIER(:schema).v_x`.
- `example_query.sql`: `IDENTIFIER(:catalog).IDENTIFIER(:gold_schema).example_daily_orders` and `IDENTIFIER(:catalog).IDENTIFIER(:silver_schema).example_orders`.
- `optimize_report.sql`: `IDENTIFIER(:catalog).IDENTIFIER(:ops_schema).table_maintenance_report`, and `IDENTIFIER(:catalog).information_schema.tables`.
- `s09_sales_by_outlet_day.sql`: `IDENTIFIER(:gold_schema).fact_order_lines` and `IDENTIFIER(:gold_schema).dim_outlet`. The driver passes the back-quoted `` `catalog`.`schema` ``, so one IDENTIFIER yields both qualifiers. Header: "`:gold_schema` catalog.schema of the s07 star schema, each part back-quoted (`qualified()`)".
- `test_optimize_report.py`: `TABLES = "IDENTIFIER(:catalog).information_schema.tables"`; `TARGET = "CREATE OR REPLACE TABLE IDENTIFIER(:catalog).IDENTIFIER(:ops_schema).table_maintenance_report"`.
- `test_sql_tasks.py:49` sample: `IDENTIFIER(:catalog).t`.
- `docs/standards/coding.md`: replace the "existing files concatenate…" sentence with "one `IDENTIFIER` per name part (`IDENTIFIER(:catalog).IDENTIFIER(:ops_schema).t`); concatenating inside `IDENTIFIER` is deprecated from Runtime 18.0, and a contract test refuses it".
- `PROGRESS.md`: drop the IDENTIFIER follow-up bullet; add the decision row (Task 8).

- [ ] **Step 4: Run the gates for SQL**

Run: `uv run --frozen pytest tests/contract/test_sql_tasks.py tests/unit/test_optimize_report.py tests/unit/test_backfill_driver.py -q && uv run --frozen sqlfluff lint src bundles migration`
Expected: PASS; sqlfluff "All Finished!" (the markers still pass the SQL-task parameter test).

---

### Task 3: Cost views attribute serverless usage through job and pipeline tags

**Files:**
- Modify: `bundles/platform-observability/src/sql/v_cost_daily.sql`, `bundles/platform-observability/src/sql/v_untagged_cost.sql`
- Modify: `bundles/_shared/targets.yml` (tag comment), `bundles/platform-observability/README.md` (cost tags)
- Create: `tests/unit/test_cost_views.py`

**Interfaces:**
- Consumes: the Task 2 view header (`IDENTIFIER(:catalog).IDENTIFIER(:schema).v_…`). The test runs the query after the first line `AS`.

- [ ] **Step 1: Write the failing test**

```python
"""Cost views of platform-observability: tags of serverless usage come from the job or pipeline.

Serverless usage records carry the usage policy's tags in custom_tags, not the job's or pipeline's
(Learn, usage detail tags). The views fall back to the latest tags of the job (usage_metadata.job_id)
and the pipeline (dlt_pipeline_id) in system.lakeflow. The test swaps the four system tables for
temporary views and runs each view's query on local Spark.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

SQL = Path(__file__).resolve().parents[2] / "bundles" / "platform-observability" / "src" / "sql"
SOURCES = {
    "system.billing.usage": "usage",
    "system.billing.list_prices": "list_prices",
    "system.lakeflow.jobs": "lakeflow_jobs",
    "system.lakeflow.pipelines": "lakeflow_pipelines",
}


def query_of(view: str) -> str:
    text = (SQL / f"{view}.sql").read_text(encoding="utf-8")
    query = text[text.index("\nAS\n") + 4 :].rstrip().rstrip(";")
    for table, name in SOURCES.items():
        assert table in query, f"{view} reads {table}"
        query = query.replace(table, name)
    return query


USAGE_SCHEMA = (
    "usage_date DATE, usage_start_time TIMESTAMP, workspace_id STRING, cloud STRING, sku_name STRING,"
    " usage_unit STRING, usage_type STRING, billing_origin_product STRING, usage_quantity DECIMAL(38,18),"
    " custom_tags MAP<STRING,STRING>, product_features STRUCT<is_serverless: BOOLEAN>,"
    " usage_metadata STRUCT<job_id: STRING, job_name: STRING, dlt_pipeline_id: STRING, warehouse_id: STRING,"
    " cluster_id: STRING, usage_policy_id: STRING, notebook_path: STRING>, identity_metadata STRUCT<run_as: STRING>"
)
TAGS = {"cost_center": "cc1", "domain": "sales", "product": "orders", "environment": "prod"}


def _usage(workload, *, tags=None, job=None, pipeline=None, quantity="2"):
    return (
        None,
        None,
        "ws1",
        "AZURE",
        "JOBS_SERVERLESS",
        "DBU",
        "COMPUTE_TIME",
        "JOBS",
        Decimal(quantity),
        tags or {},
        (True,),
        (job, None, pipeline, None, None, None, None),
        (f"sp-{workload}",),
    )


@pytest.fixture(scope="module")
def sources(spark):
    rows = [
        _usage("job", job="11"),  # tags only on the job
        _usage("pipeline", pipeline="p1"),  # tags only on the pipeline
        _usage("policy", tags={**TAGS, "product": "from_policy"}, job="11"),  # custom_tags win
        _usage("deleted", job="12"),  # deleted job keeps its tags
        _usage("untagged", job="13"),  # job without tags
        _usage("other_workspace", job="11", quantity="1"),  # same job id, other workspace
    ]
    frame = spark.createDataFrame(rows, USAGE_SCHEMA)
    frame.selectExpr(
        "* EXCEPT (usage_date, usage_start_time, workspace_id)",
        "current_date() AS usage_date",
        "current_timestamp() AS usage_start_time",
        "CASE WHEN identity_metadata.run_as = 'sp-other_workspace' THEN 'ws2' ELSE workspace_id END AS workspace_id",
    ).createOrReplaceTempView("usage")
    spark.sql(
        "SELECT 'JOBS_SERVERLESS' AS sku_name, 'AZURE' AS cloud, 'DBU' AS usage_unit, 'USD' AS currency_code,"
        " timestamp'2020-01-01' AS price_start_time, CAST(NULL AS TIMESTAMP) AS price_end_time,"
        " named_struct('default', CAST(0.5 AS DECIMAL(30,18)), 'effective_list', named_struct('default', CAST(NULL AS DECIMAL(30,18)))) AS pricing"
    ).createOrReplaceTempView("list_prices")
    spark.createDataFrame(
        [
            ("ws1", "11", {"product": "old"}, "2026-01-01 00:00:00", None),  # an older version
            ("ws1", "11", TAGS, "2026-02-01 00:00:00", None),  # the latest version
            ("ws1", "12", TAGS, "2026-02-01 00:00:00", "2026-03-01 00:00:00"),
            ("ws1", "13", {}, "2026-02-01 00:00:00", None),
        ],
        "workspace_id STRING, job_id STRING, tags MAP<STRING,STRING>, change_time STRING, delete_time STRING",
    ).selectExpr(
        "* EXCEPT (change_time, delete_time)",
        "timestamp(change_time) AS change_time",
        "timestamp(delete_time) AS delete_time",
    ).createOrReplaceTempView("lakeflow_jobs")
    spark.createDataFrame(
        [("ws1", "p1", {**TAGS, "product": "orders_pipeline"}, "2026-02-01 00:00:00")],
        "workspace_id STRING, pipeline_id STRING, tags MAP<STRING,STRING>, change_time STRING",
    ).selectExpr("* EXCEPT (change_time)", "timestamp(change_time) AS change_time").createOrReplaceTempView(
        "lakeflow_pipelines"
    )


def _by_run_as(spark, view):
    return {r["run_as"]: r for r in spark.sql(query_of(view)).collect()}


def test_cost_daily_takes_tags_from_usage_job_or_pipeline(spark, sources):
    rows = _by_run_as(spark, "v_cost_daily")
    assert rows["sp-job"]["product"] == "orders" and rows["sp-job"]["cost_center"] == "cc1"
    assert rows["sp-pipeline"]["product"] == "orders_pipeline"
    assert rows["sp-policy"]["product"] == "from_policy"
    assert rows["sp-deleted"]["domain"] == "sales"
    assert rows["sp-untagged"]["product"] is None
    assert rows["sp-other_workspace"]["product"] is None  # job ids are per workspace
    assert rows["sp-job"]["list_cost"] == Decimal("1")


def test_untagged_cost_lists_only_usage_without_tags_anywhere(spark, sources):
    rows = _by_run_as(spark, "v_untagged_cost")
    assert set(rows) == {"sp-untagged", "sp-other_workspace"}
    assert rows["sp-untagged"]["missing_tags"] == "cost_center, domain, product"
```

- [ ] **Step 2: Run it to verify it fails**

Run: `uv run --frozen pytest tests/unit/test_cost_views.py -q`
Expected: FAIL. The views do not read `system.lakeflow.*` ("v_cost_daily reads system.lakeflow.jobs").

- [ ] **Step 3: Rewrite the views**

Both views get the same two CTEs. They are self-contained, because a view body cannot reference another view by a parameterized name.

```sql
WITH latest_jobs AS (
    -- SCD2: the latest row per job holds its current tags. Deleted jobs keep their last tags,
    -- so their past usage stays attributed (no delete_time filter).
    SELECT workspace_id, job_id, tags
    FROM system.lakeflow.jobs
    QUALIFY row_number() OVER (PARTITION BY workspace_id, job_id ORDER BY change_time DESC) = 1
),

latest_pipelines AS (
    SELECT workspace_id, pipeline_id, tags
    FROM system.lakeflow.pipelines
    QUALIFY row_number() OVER (PARTITION BY workspace_id, pipeline_id ORDER BY change_time DESC) = 1
),

attributed_usage AS (
    SELECT
        u.*,
        -- Usage tags first (classic clusters, warehouses, usage policies), then the job's or
        -- the pipeline's: serverless usage carries the usage policy's tags only.
        transform_values(
            map('cost_center', 1, 'domain', 1, 'product', 1, 'environment', 1),
            (tag, unused) -> coalesce(nullif(trim(u.custom_tags[tag]), ''), nullif(trim(j.tags[tag]), ''), nullif(trim(p.tags[tag]), ''))
        ) AS cost_tags
    FROM system.billing.usage AS u
    LEFT JOIN latest_jobs AS j ON u.workspace_id = j.workspace_id AND u.usage_metadata.job_id = j.job_id
    LEFT JOIN latest_pipelines AS p ON u.workspace_id = p.workspace_id AND u.usage_metadata.dlt_pipeline_id = p.pipeline_id
    WHERE u.usage_date >= current_date() - INTERVAL 395 DAYS
)
```

- `v_cost_daily` then selects `u.cost_tags['cost_center'] AS cost_center` (and domain, product, environment) `FROM attributed_usage AS u`. The rest is unchanged.
- `v_untagged_cost` computes `filter(array('cost_center', 'domain', 'product'), tag -> u.cost_tags[tag] IS NULL) AS missing_tags` in a second CTE over `attributed_usage`. The rest is unchanged.
- Header comments:
  - say where each tag comes from;
  - say `system.lakeflow` covers this workspace's region only, so usage in other regions keeps `custom_tags` only;
  - say the readers need `system.lakeflow` (already in the system-schemas default list).
- If sqlfluff or Spark refuses the `transform_values` lambda, use four `coalesce(...)` expressions in a struct (`named_struct('cost_center', coalesce(...), ...)`) instead. Keep one expression per tag, written once.
- `bundles/_shared/targets.yml` tag comment and the platform-observability README: "serverless usage carries the usage policy's tags; the cost views fall back to the job's and the pipeline's tags (system.lakeflow)".

- [ ] **Step 4: Run tests and lint**

Run: `uv run --frozen pytest tests/unit/test_cost_views.py tests/contract/test_sql_tasks.py -q && uv run --frozen sqlfluff lint bundles/platform-observability`
Expected: PASS; "All Finished!".

---

### Task 4: Every serverless job chooses its performance mode

**Files:**
- Modify: `ci/scripts/check_bundle_conformance.py`, `tests/bundles/test_conformance.py`
- Modify:
  - `bundles/sales/orders/resources/orders.job.yml`;
  - `templates/data-product/template/{{.product_name}}/resources/{{.product_name}}.job.yml.tmpl`;
  - `bundles/_shared/resource-library/resources/{file_arrival,lakeflow_connect,condition_and_run_job}.job.yml`.
- Modify: `bundles/README.md` (conformance list: + performance mode, + schemas only in dev, + how to opt in to `--require-budget-policy`)

- [ ] **Step 1: Write the failing tests** (in `tests/bundles/test_conformance.py`, next to the classic-compute tests, using its `good_config()`)

```python
def test_serverless_jobs_choose_a_performance_mode():
    config = good_config()
    job = next(iter(config["resources"]["jobs"].values()))
    job.pop("performance_target", None)
    job["tasks"] = [{"task_key": "t", "pipeline_task": {"pipeline_id": "p"}}]
    assert any("performance_target" in v for v in check(config, "prod"))


def test_jobs_without_serverless_tasks_need_no_performance_mode():
    config = good_config()
    job = next(iter(config["resources"]["jobs"].values()))
    job.pop("performance_target", None)
    job["tasks"] = [{"task_key": "t", "sql_task": {"warehouse_id": "w", "file": {"path": "q.sql"}}}]
    assert not any("performance_target" in v for v in check(config, "prod"))
```

Set `performance_target: STANDARD` on the job in `good_config()` so `test_good_config_has_no_violations` keeps passing.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run --frozen pytest tests/bundles/test_conformance.py -q`
Expected: the first test FAILS (no rule yet).

- [ ] **Step 3: Add the rule and the field**

```python
# Task types whose compute follows the job's performance mode when they run serverless (Learn,
# performance modes): without performance_target the job runs performance-optimized, the costlier mode.
SERVERLESS_TASK_TYPES = (
    "notebook_task",
    "spark_python_task",
    "python_wheel_task",
    "spark_jar_task",
    "dbt_task",
    "pipeline_task",
)


def _runs_serverless(task: dict) -> bool:
    inner = task.get("for_each_task", {}).get("task")
    if inner:
        return _runs_serverless(inner)
    on_cluster = task.get("job_cluster_key") or task.get("new_cluster") or task.get("existing_cluster_id")
    return any(kind in task for kind in SERVERLESS_TASK_TYPES) and (
        kind_is_pipeline := "pipeline_task" in task or not on_cluster
    )
```

Write the last line plainly, without the walrus: `return "pipeline_task" in task or (any(...) and not on_cluster)`. A pipeline task follows the job's mode even when other tasks run classic.

In `check()`, inside the jobs loop:

```python
        if not job.get("performance_target") and any(_runs_serverless(t) for t in job.get("tasks", [])):
            violations.append(
                f"job {key}: set performance_target (${{var.performance_target}}): serverless tasks "
                "otherwise run PERFORMANCE_OPTIMIZED"
            )
```

Add `performance_target: ${var.performance_target}` next to `budget_policy_id` (or after `max_concurrent_runs`) in the five job files. Event-driven jobs (file arrival, table update) where freshness matters may override with PERFORMANCE_OPTIMIZED under `targets.<t>.variables`. Add a one-line comment saying so in `file_arrival.job.yml`.

- [ ] **Step 4: Regenerate the example product and run the bundle tests**

Run:
```bash
DATABRICKS_CLI=<path to databricks CLI >= 1.30> bash ci/scripts/test.sh bundles
```
Expected:
- `test_bundle_validates_and_conforms` passes for every bundle and target, which proves no serverless job is missing the field.
- `test_example_product_matches_template` passes after `orders.job.yml` gets the same line as the template.

---

### Task 5: CI guards (environments, product tests, product configuration)

**Files:**
- Modify: `ci/scripts/changed_layers.py`, `tests/unit/test_changed_layers.py`, `docs/how-to/add-environment.md`
- Modify: `ci/scripts/test.sh` (`unit` also runs each product's tests), `tests/unit/test_ci_scripts.py`
- Modify: `tests/contract/test_config_schemas.py` (committed products' `config/`)

- [ ] **Step 1: Write the failing tests**

```python
# tests/unit/test_changed_layers.py
def test_an_environment_ci_does_not_know_fails(tmp_path, script_module, capsys):
    module = script_module("ci/scripts/changed_layers.py")
    for env in ("dev", "test", "uat", "prod"):
        (tmp_path / env).mkdir()
    with pytest.raises(SystemExit) as raised:
        module.environments(tmp_path)
    assert "uat" in str(raised.value) and "add-environment" in str(raised.value)
```

- Existing tests that order an unknown `uat`: keep `ordered_envs` unchanged, because the how-to's step edits `_KNOWN_ORDER`, and only `environments()` refuses.
- `tests/contract/test_config_schemas.py`: `_files(folder)` also yields `sorted(REPO_ROOT.glob(f"bundles/*/*/config/{folder}/*.yml"))`, with `REPO_ROOT` defined.
- `tests/unit/test_ci_scripts.py`: a test that `test.sh unit` runs every product test folder. Follow the file's pattern of stubbing `uv` and recording the commands: create `bundles/d/p/pyproject.toml` and `bundles/d/p/tests/` in the fake repository and assert that a recorded command contains `-c bundles/d/p/pyproject.toml`.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run --frozen pytest tests/unit/test_changed_layers.py tests/unit/test_ci_scripts.py -q -k "does_not_know or product"`
Expected: FAIL (no guard, no product step).

- [ ] **Step 3: Implement**

```python
def environments(envs_dir: Path = ENVS_DIR) -> list[str]:
    names = {p.name for p in envs_dir.iterdir() if p.is_dir()} - {GLOBAL}
    unknown = sorted(names - set(_KNOWN_ORDER))
    if unknown:
        # A plan job exists per known environment only: an unknown one would be listed as changed
        # and then planned by no job. Wire it into CI first (docs/how-to/add-environment.md).
        raise SystemExit(
            f"error: infra/envs/{', '.join(unknown)}: not a CI environment; add it to _KNOWN_ORDER and the workflows (docs/how-to/add-environment.md)"
        )
    return ordered_envs(names)
```

`test.sh` `unit)` adds, after the repository tests:

```bash
  # Each data product's own tests (bundles/<domain>/<product>/tests), with the product's pytest
  # settings (-c: pythonpath src) and the repository's environment; run from the root.
  for project in bundles/*/*/pyproject.toml; do
    [[ -d "$(dirname "$project")/tests" ]] || continue
    run uv run --frozen pytest -c "$project" --rootdir "$(dirname "$project")" "$(dirname "$project")/tests"
  done
```

Add to `docs/troubleshooting.md` the quoted error text (`error: infra/envs/… not a CI environment…`), so the error-quote test covers it. Update add-environment.md step 4 to say CI refuses the environment until `_KNOWN_ORDER` lists it.

- [ ] **Step 4: Run the tests**

Run: `uv run --frozen pytest tests/unit/test_changed_layers.py tests/unit/test_ci_scripts.py tests/contract/test_config_schemas.py tests/contract/test_docs.py -q`, then `bash ci/scripts/test.sh unit -k "orders or changed_layers"`
Expected: PASS; the sales/orders tests run.

---

### Task 6: Text corrections found by the writers

**Files** (each line verified on 2026-12-07):

1. `src/dataplatform/src/dataplatform/backfill/planner.py:7`, `.../backfill/log.py:4`: "a new run with `resume`" → "a new run (`restart` false, the default)".
2. `infra/README.md:190`: the Key Vault scope command becomes the `--json` form of `docs/troubleshooting.md:232-236`. That is `databricks secrets create-scope --json @<scope-file> --profile <your-profile>`, with the JSON shown: `scope`, `scope_backend_type: AZURE_KEYVAULT`, `backend_azure_keyvault {resource_id, dns_name}`.
3. `migration/lakebridge/README.md:11`: "Reconcile setup, step 2" → "step 1".
4. `bundles/platform-observability/README.md:8` and `resources/observability_views.job.yml:2`: drop "and by CI after each deploy". Nothing runs it after a deploy. Say "daily; run it after changing a view (`databricks bundle run observability_views`)". Re-check `docs/operations/observability.md` for the same claim.
5. `bundles/README.md` "Adopting existing jobs and pipelines": bind and the first deploy from CI as the target's deploy SP. A bind from a laptop stores the deployment state under the person's `root_path`, and the next CI deploy would create a duplicate. The same applies to `docs/how-to/adopt-existing-job.md`.
6. `.github/CODEOWNERS:20`: `@<<FILL_ME>>/grp-dbx-sales-owners`, the team the generated snippet names (the snippet's `your-org` is the template's placeholder).
7. s04 continuous mode: `src/pipelines/s04_streaming/README.md:23` and `bundles/reference-sources/resources/s04_streaming.pipeline.yml:5-6` now say: "For latency in seconds, run the pipeline from a continuous job (resource-library `continuous_pipeline.job.yml`), keep the pipeline triggered: the job allows standard mode, restarts and notifications". `continuous_pipeline.job.yml:1-2`: "deprecated" → "discouraged for new pipelines (not removed)". The pipeline-mode page is the register source.
8. `docs/decisions/ingestion.md:38`: Workday as "Workday Reports" (GA). Verify the HCM connector's status on Learn before naming it. If it is Beta: "Workday HCM [BETA]", with a register row.
9. `bundles/README.md` "conformance check": add "performance mode on jobs with serverless tasks" and "schemas only in dev (personal schemas)". Add "`--require-budget-policy`: opt in once usage policies are set per environment (layer 20 `usage_policies`)".
10. Root files of design §2: `.editorconfig` (LF, UTF-8, final newline, trim; indent 2 for YAML, HCL and JSON, 4 for Python; Markdown keeps trailing spaces off) and `CONTRIBUTING.md` (one page: branch, PR, `uv sync`, `bash ci/scripts/lint.sh`, `bash ci/scripts/test.sh unit`, standards pages, CODEOWNERS, no secrets or `<<FILL_ME>>` values committed). No `LICENSE`: the company chooses one. The root README says so.

- [ ] **Step 1:** Apply 1–10. Wrap Markdown at 100 characters; add flagged files to the register's "Used in".
- [ ] **Step 2:** Run `uv run --frozen pytest tests/contract/test_docs.py -q && bash ci/scripts/docs.sh && bash ci/scripts/lint.sh`. Expected: PASS. A new root `CONTRIBUTING.md` is not a README, so it needs no page. Link it from README.md and `docs/standards/pull-requests.md` only if the strict build keeps passing: repository links to non-pages render as code or as Git host links.

---

### Task 7: Decisions and design differences

**Files:** `PROGRESS.md` ("Decisions" rows marked "(Phase 8)"; follow-ups section; phase table), `docs/operations/observability.md` (data quality monitoring query, warehouse events), `docs/standards/production-readiness.md` (Event Hubs retention vs full refresh)

- [ ] **Step 1: Add one decision row each** (Where | Decision | Why):
  - IDENTIFIER: one per name part, deprecated concatenation refused by a contract test.
  - Cost attribution: usage tags, then job tags, then pipeline tags.
  - Performance mode: required on serverless jobs (conformance), default STANDARD.
  - Data quality monitoring:
    - the views job does not read `system.data_quality_monitoring`: it is metastore-wide, holds sample values, and is readable by account admins only, so a view would fail every environment until someone grants it;
    - `docs/operations/observability.md` shows the query (latest `status` per table) and the grant an account admin makes for a monitoring group;
    - design §8.3 named it as a source.
  - `system.compute.warehouse_events` and the audit tile (design §8.3, §10): not read. The warehouse query stats come from `system.query.history`. Audit is [PUBLIC PREVIEW], sensitive, and for security teams, so the observability page documents the query.
  - Budgets:
    - one per environment in layer 20, only with `usage_policies.enabled` (design: envs/_global);
    - budgets filter on usage policy tags, which exist only with usage policies;
    - prod has none until they are enabled.
  - Design vs repository, each a row:
    - §4.2 `enable_cmk` → `workspace.customer_managed_keys`;
    - §4.3 product schemas only in dev (personal);
    - §2/§8.2 no `grants`/`uc-volumes` modules (grants in uc-domain and layer 30);
    - §2 one Key Vault (access-policy mode);
    - §10 ABAC and the data-classification configuration documented only;
    - §11 item 14: six mandatory tags (`environment`, `product`);
    - SRA: no transit VNet, hub or browser-auth workspace;
    - CI knows dev, test and prod (a guard refuses others);
    - `budget_policy_id`, not `usage_policy_id` (CLI 1.30 schema: `usage_policy_id` PRIVATE_PREVIEW);
    - §8.1 option C impossible with one metastore per region;
    - §6.1/§10 deletion vectors are the platform default, with no DDL helper;
    - §2 backfill "full-refresh selection helpers": a selective refresh is a CLI or UI action, documented in s09 and run-backfill;
    - §5.5 the adoption script is a how-to, run from CI;
    - uc-domain `catalog_name` kept as the module's extension point for strategies B/C (not exposed by layer 30).
  - CI: the GitHub `terraform` workflow is not a required check (path filters: a required check that never reports blocks the pull request); Azure DevOps uses path-filtered build validation. Terraform and CD run independently after a merge: merge infrastructure first (pull-requests.md).
  - s04: `pipelines.reset.allowed = false` is not set on the reference bronze (sample data, the reset job relies on a full refresh); the production-readiness checklist asks for it on Event Hubs bronze tables whose retention is shorter than their history.
- [ ] **Step 2:** Remove the done follow-ups. Keep the first-CD-run checks (they need a workspace). Set phase 8 to "in progress, Task 8".

---

### Task 8: Consistency review, gates, review, finish

- [ ] **Step 1: Cross-references.**
  - `bash ci/scripts/docs.sh`: the strict build checks every docs and README link and anchor.
  - Then check links outside the site: every relative link in `*.md` not rendered as a page (PROGRESS.md, CONTRIBUTING.md, bundle and template READMEs under `templates/…/template/`).

    ```bash
    uv run --frozen python - <<'EOF'
    import re, pathlib
    root = pathlib.Path(".")
    bad = []
    for md in root.rglob("*.md"):
        if any(p in md.parts for p in (".venv", "site", ".cache", "node_modules")) or "{{" in str(md):
            continue
        for target in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", md.read_text(encoding="utf-8")):
            if "://" in target or target.startswith("mailto:"):
                continue
            if not (md.parent / target).exists():
                bad.append(f"{md}: {target}")
    print("\n".join(bad) or "all relative links resolve")
    EOF
    ```

    Expected: "all relative links resolve" (fix any line it prints).
- [ ] **Step 2: Configuration reference covers every variable.**
  - `uv run --frozen python ci/scripts/config_reference.py --check`.
  - `uv run --frozen pytest tests/contract/test_docs.py -q -k configuration`.
  - The test covers layer variables and shared bundle variables. Check by reading `docs/reference/configuration.md` that the template prompts, config schemas, versions and CI settings sections list every key of their files.
- [ ] **Step 3: Gates.**
  - `bash ci/scripts/lint.sh`
  - `bash ci/scripts/test.sh unit`
  - `DATABRICKS_CLI=… bash ci/scripts/test.sh bundles`
  - `bash ci/scripts/tf-check.sh`
  - `bash ci/scripts/docs.sh`
- [ ] **Step 4: Review.** One independent code review of the Phase 8 diff (requesting-code-review). Handle its findings with receiving-code-review, then rerun the gates.
- [ ] **Step 5: Finish.**
  - PROGRESS phase 8 "done"; the summary of what was done and what the first CD run must check (design §12: each phase ends with a summary).
  - Commit after the user's go-ahead.
  - Then finishing-a-development-branch.

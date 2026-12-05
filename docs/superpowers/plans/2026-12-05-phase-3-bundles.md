# Phase 3 — Bundles and Custom Template Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Shared bundle configuration, a validated resource library, the platform-observability bundle, a `databricks bundle init` template for data products and one example product generated from it, all passing `bundle validate --strict` for dev/test/prod.

**Architecture:** Every bundle includes `bundles/_shared/{targets,variables,permissions}.yml`, so targets, identities and conventions are defined once and bundles only set product values. Product bundles live at `bundles/<domain>/<product>/` and are stamped from `templates/data-product`. An offline test suite (`tests/bundles/`) starts a fake workspace API and validates every bundle, every template combination and the conformance rules without touching a real workspace.

**Tech Stack:** Databricks CLI ≥ 1.30 (direct engine), Declarative Automation Bundles YAML, Lakeflow Spark Declarative Pipelines (`pyspark.pipelines`), serverless jobs/pipelines/SQL, AI/BI dashboards, SQL alerts v2, pytest + local PySpark, Terraform (Task 1 touch-ups).

## Global Constraints

- `bundle.databricks_cli_version: ">= 1.30.0, < 2.0.0"` (the spec's `">=1.30.0, <2.0.0"` is rejected by the CLI; spacing is required), `bundle.engine: direct`.
- No DBFS paths, no Hive metastore, no `dlt` module, no `APPLY CHANGES`, no legacy pipeline `target`, no `presets.source_linked_deployment` (use `workspace.sync_mode`), no `client` in environments (use `environment_version`), no pipeline `continuous`/`trigger` flags (deprecated; wrap the pipeline in a continuous job).
- Serverless by default: jobs use `environments[].spec.environment_version` (variable, default `"6"`) and `performance_target: STANDARD`; pipelines use `serverless: true`, `catalog` + `schema`, `libraries: - glob: include:`.
- Resource files named `<name>.<type>.yml`, one job/pipeline per file.
- Production targets: `mode: production`, `run_as.service_principal_name` = environment run SP, explicit `workspace.root_path` under the deploying identity's home (never `/Workspace/Shared`), run SP in top-level `permissions`.
- Product bundles never define catalogs, external locations, secret scopes, cluster policies, SQL warehouses or connections (Terraform owns them).
- Placeholders: `<<FILL_ME>>` (or an example value with a `# <<FILL_ME>>` comment where the CLI must parse the value, e.g. workspace hosts). No company names, IDs or IPs.
- Preview features are flagged inline: usage (budget) policies `budget_policy_id` [PUBLIC PREVIEW], `system.access.audit` [PREVIEW]. Not used: `triggers:` list [BETA], `environment_variables` [BETA], task `compute` [PREVIEW], `usage_policy_id` on jobs [PRIVATE PREVIEW].

## Verified facts (CLI 1.30.0 schema and a spike against a fake API, 2026-12-05)

- `include: ../../_shared/*.yml` outside the bundle root works; variables declared there without a default can be given a default in the product's `databricks.yml`; `targets` merge by key.
- `sync.paths` outside the root works; the sync root becomes the common ancestor (repo root) and task/library paths are rewritten accordingly.
- `lookup: warehouse: "${bundle.target}-etl"` resolves; complex variable defaults may reference other variables.
- `git.branch: main` on prod does not fail `validate` on another branch (only `deploy`), so PR CI can validate prod.
- Production mode warns if the run_as identity is not in top-level permissions and recommends an explicit `root_path`; `--strict` turns warnings into errors.
- Serverless environment versions 1–6 are released; 6 (2026-09-03, Python 3.12, Databricks Connect 19) is the newest, supported to 2029-09.
- Usage policies are `databricks_budget_policy` in Terraform; jobs/pipelines reference them with `budget_policy_id`. The deployer needs the policy's user role.

## File structure

```text
.gitattributes                                  # LF everywhere (Windows developers)
bundles/
  README.md
  _shared/
    targets.yml        # dev / test / prod: host, mode, run_as, root_path, presets, sync_mode
    variables.yml      # convention variables (catalog, schemas, warehouse lookup, tags, env version...)
    permissions.yml    # top-level permissions per target
    resource-library/  # copy-ready snippets; validated as a bundle, never deployed
      databricks.yml
      README.md
      resources/*.yml  # job DAG, for_each, condition, run_job, triggers, pipeline (triggered/continuous),
                       # lakeflow connect, sql/dashboard/alert tasks, dbt, dashboard, alert, schema, volume
      src/             # tiny stub sources the snippets point at
  platform-observability/
    databricks.yml
    resources/         # views job, dashboard, alerts
    src/sql/*.sql      # CREATE OR REPLACE VIEW over system tables
    src/dashboards/platform_overview.lvdash.json
  sales/orders/        # example product, generated from the template (autoloader, dashboard)
templates/data-product/
  databricks_template_schema.json
  library/helpers.tmpl
  template/{{.domain}}/{{.product_name}}/...   # databricks.yml, resources, src, tests, README, CODEOWNERS/CI snippets
ci/scripts/check_bundle_conformance.py          # rules from design §5.3 (wired into CI in Phase 6)
tests/bundles/
  fake_workspace.py    # in-process fake of the few workspace APIs `bundle validate` calls
  conftest.py          # CLI discovery, repo copy with placeholders replaced, fake workspace fixture
  test_bundles.py      # every bundle × target validates --strict and passes conformance
  test_template.py     # every template option combination renders, validates, and its unit tests pass
infra/...              # Task 1 touch-ups
```

**Spec deviations:**
- `bundles/reference/` (deploys `src/` reference scenarios) moves to Phase 4, where its code is written; `migration/reconciliation` bundle stays in Phase 5.
- The template's `ingestion_pattern` offers `autoloader | lakeflow-connect | none` now; `jdbc | rest | metadata-driven` and `include_dbt` are added in Phase 4 together with the shared library they need.
- `just new-product` is added with the `justfile` in Phase 6; Phase 3 documents the `databricks bundle init` command.
- The DQ collector job goes to Phase 4 (it reads the pipeline event logs whose convention Phase 4 finalises); Phase 3 already publishes event logs to `<catalog>.ops`.

**Implementation notes (deviations decided while building, 2026-12-05/06):**
- **Personal dev schemas replace `schema_prefix`.** Each bundle declares its dev schemas under `targets.dev.resources.schemas` with product-scoped names (`${var.product}_silver`, `${var.product}_bronze_<source>`, ...); development mode prefixes them `dev_<user>_`, and the schema variables point at `${resources.schemas.<key>.name}`. Product scoping prevents two products of one domain (one catalog) from claiming the same schema. `bundle validate` leaves the reference unresolved, so the tests check a resolved `bundle plan -t dev`.
- **Tags via `presets.tags`** in `_shared/targets.yml`, not a complex `tags` variable (presets apply to every job and pipeline without per-resource wiring).
- **Variable precedence (CLI 1.30):** a default in an included `_shared/variables.yml` is not replaced by a bundle's top-level `variables.<x>.default`. Variables each product sets (`domain`, `product`, `cost_center`, `data_classification`, `owner_group`, `engineers_group`, `notification_emails`) therefore have no shared default; defaulted ones change per target. A test asserts resolved tags equal the template answers.
- **Dashboards use `dashboard_warehouse_id`** (`<env>-adhoc`, analysts have CAN_USE) because `embed_credentials: false` runs queries as the viewer; the template adds a `consumers_group` prompt with dashboard CAN_VIEW.
- **AUTO CDC sequences on a source column** (`sequence_column` prompt, autoloader only) plus the landing file's modification time, never on load time.
- **Engineers get CAN_VIEW in dev** (not CAN_MANAGE): dev jobs run as their deployer, so manage/run rights for the group would allow impersonation.
- **Lakeflow Connect gateway** is continuous in prod only; the trigger-pause preset of dev and test also clears `continuous` (verified with `bundle plan`). Layer 30 gained `CREATE_VOLUME` (run SP, engineers) for the gateway staging volume, and dev engineers got CAN_USE on `job-classic`, `lakeflow-connect-gateway` and `dev-etl`.
- **dbt snippet deferred** to Phase 4 (with `include_dbt`). `alert_task` is marked public preview.
- **Template layout:** `template/{{.product_name}}/...`, generated with `--output-dir bundles/<domain>` so the `../../_shared` includes resolve.
- **Extra tests:** `tests/bundles/test_dashboards.py` (static AI/BI checks: widget versions, field bindings, bare table names); pause states per target; disjoint dev schemas; rendered Python compiles. Root `ruff.toml` added for the repository's own Python.

## Tasks

### Task 1: Phase 2 touch-ups the bundles depend on
**Files:** `infra/layers/30-databricks-workspace/{main,variables,outputs}.tf`, `tests/layer30.tftest.hcl`, `infra/modules/account/usage-policies/{main,variables}.tf`, `infra/layers/20-databricks-account/{main,variables}.tf`, `infra/envs/*/{20,30}-*.tfvars`, `infra/README.md`, `.gitattributes`.
**Produces:** schema `ops` in every domain catalog; schema `observability` in the platform catalog; budget-policy user role for the deploy SP, run SP and listed groups; run SP in system-table readers; layer 30 output `bundle_settings` = `{ host, run_as_service_principal, deploy_service_principal, warehouse_names, catalogs }`.
- [x] Test first: extend `layer30.tftest.hcl` (every domain has `ops`; platform has `observability`; run SP among system readers when `manage_shared_objects`; `bundle_settings.host` equals workspace URL) → run → FAIL.
- [x] Add `ops` to the convention schemas (comment: pipeline event logs, run audit); add `ops` to the `extra_schemas` validation; replace platform's extra `ops` by `observability` in all tfvars.
- [x] Usage policies: verify the rule-set name (`accounts/<id>/budgetPolicies/<id>/ruleSets/default`, role `roles/budgetPolicy.user`) in the provider docs, add `databricks_access_control_rule_set` per policy with `users` (deploy/run SP + `policy_user_groups`), tfvars `policy_user_groups`.
- [x] Output `bundle_settings`; README "values for bundles/_shared/targets.yml".
- [x] `.gitattributes`: `* text=auto eol=lf`, `*.ps1 eol=crlf`, `*.lvdash.json text`.
- [x] fmt, validate, `terraform test` (layer 30, uc-domain), tflint, checkov, env checks (all 11) → PASS.

### Task 2: Offline test harness + conformance checker (tests first)
**Files:** `tests/bundles/{fake_workspace.py,conftest.py,test_bundles.py}`, `ci/scripts/check_bundle_conformance.py`.
**Interfaces:**
- `fake_workspace.serve() -> (url: str, stop: Callable)`: answers `GET /api/2.0/preview/scim/v2/Me`, `GET /api/2.0/sql/warehouses` (names `<env>-etl`, `<env>-adhoc`), `GET /api/2.0/workspace/get-status` (directory), `POST /api/2.0/workspace/mkdirs`; 404 for anything else.
- `conftest.repo(tmp_path_factory) -> Path`: copy of `bundles/`, `templates/`, `src/` (if present) into a git repo; hosts in `_shared/targets.yml` replaced by the fake URL; `<<FILL_ME>>` replaced by `00000000-0000-0000-0000-00000000000N`.
- `conftest.validate(bundle_dir: Path, target: str) -> dict`: runs `databricks bundle validate --strict -t <target> -o json` with an isolated config file (`DATABRICKS_CONFIG_FILE`) and dummy token; fails the test with the CLI's stderr.
- `check_bundle_conformance.check(config: dict, target: str) -> list[str]` (violations) and CLI `python ci/scripts/check_bundle_conformance.py <validate.json> <target>` (exit 1 on violations). Rules: prod/test `run_as` is a service principal; every job/pipeline/dashboard tag set contains `cost_center`, `domain`, `product`, `data_classification`; no resource types owned by Terraform (`catalogs`, `external_locations`, `secret_scopes`, `cluster_policies`, `sql_warehouses`); jobs without `environments` and pipelines without `serverless: true` need tag `classic_compute_reason`; pipelines publish an `event_log`.
- [x] Write `test_bundles.py` (parametrised over every `bundles/**/databricks.yml` × `dev,test,prod`) and unit tests for the checker → FAIL (no bundles).
- [x] Implement the fake workspace, conftest and checker. CLI from `DATABRICKS_CLI` (default `databricks`); skip with a clear reason if missing or < 1.30.

### Task 3: Shared configuration
**Files:** `bundles/_shared/{targets,variables,permissions}.yml`, `bundles/README.md`.
**Produces (variables every bundle can use):** `domain`, `product` (required), `catalog` = `${bundle.target}_${var.domain}`, `platform_catalog` = `${bundle.target}_platform`, `schema_prefix` (dev: `${workspace.current_user.short_name}_`, else empty), `silver_schema`, `gold_schema`, `ops_schema`, `landing_root` = `/Volumes/${var.catalog}/landing`, `warehouse_id` (lookup `${bundle.target}-etl`), `serverless_environment_version` = `"6"`, `performance_target` = `STANDARD`, `budget_policy_id` (empty = workspace default), `cost_center`, `data_classification`, `owner_group`, `engineers_group`, `platform_admins_group`, `run_as_service_principal`, `notification_emails` (complex list), `timezone`, `tags` (complex: domain, product, cost_center, data_classification, owner, managed_by).
**Targets:** `dev` (development, default, personal schemas, schedules paused by mode), `test` (production mode, run SP, schedules paused via `presets.trigger_pause_status: PAUSED`, CI-triggered runs), `prod` (production, run SP, `git.branch: main`). Permissions: platform admins CAN_MANAGE everywhere; engineers CAN_MANAGE in dev, CAN_RUN in test, CAN_VIEW in prod; run SP CAN_VIEW in test/prod.
- [x] Write the three files + README (structure, targets and identities, personal dev schemas, create a product, validate/deploy, adopting existing jobs: `bundle generate … --bind` / `bundle deployment bind`, engine note).

### Task 4: Resource library
**Files:** `bundles/_shared/resource-library/{databricks.yml,README.md,resources/*.yml,src/*}`.
- [x] Snippets (each one resource, keys prefixed `example_`, commented "why"): `multi_task_dag.job.yml` (retries, timeouts, health rules, notifications, parameters, queue, max concurrency), `for_each.job.yml`, `condition_and_run_job.job.yml`, `file_arrival.job.yml`, `table_update.job.yml`, `sql_tasks.job.yml` (sql file, dashboard task, alert task), `dbt.job.yml` (optional), `continuous_pipeline.job.yml` (continuous job wrapping a pipeline), `triggered.pipeline.yml`, `lakeflow_connect_gateway.pipeline.yml` + `lakeflow_connect_ingestion.pipeline.yml`, `classic_fallback.job.yml` (policy + `classic_compute_reason` tag), `example.dashboard.yml`, `example.alert.yml`, `managed_volume.volume.yml` (grants).
- [x] Bundle `databricks.yml` includes them for validation only; README says never deploy. Test picks it up automatically → PASS.

### Task 5: Platform-observability bundle
**Files:** `bundles/platform-observability/{databricks.yml,resources/*.yml,src/sql/*.sql,src/dashboards/platform_overview.lvdash.json}`.
- [x] Verify system-table columns in current docs (billing.usage, billing.list_prices, lakeflow.jobs/job_run_timeline/pipelines/pipeline_update_timeline, compute.warehouses, query.history).
- [x] Views in `${platform_catalog}.observability` (idempotent `CREATE OR REPLACE VIEW`, SQL file tasks on the etl warehouse, daily job): `v_cost_daily` (usage × list price, by workspace/sku/cost_center/domain/product/job/pipeline), `v_untagged_cost`, `v_job_runs`, `v_job_failures`, `v_pipeline_updates`, `v_warehouse_query_stats`.
- [x] Dashboard (cost trend, cost by domain, untagged cost, job failures, pipeline health, warehouse load) with `dataset_catalog`/`dataset_schema`.
- [x] Alerts v2: job failures (> 0 in 24 h), untagged cost (> threshold variable), daily cost above threshold.
- [x] Validate dev/test/prod --strict + conformance → PASS.

### Task 6: Data-product template + example product
**Files:** `templates/data-product/**`, `tests/bundles/test_template.py`, `bundles/sales/orders/**` (generated).
**Prompts:** `domain`, `product_name`, `source_system`, `owner_group`, `engineers_group`, `cost_center`, `data_classification` (public|internal|confidential|restricted), `ingestion_pattern` (autoloader|lakeflow-connect|none), `source_format` (json|csv|parquet, autoloader only), `connection_name` (lakeflow-connect only), `include_dashboard` (yes|no).
**Generates:** `databricks.yml` (includes shared files, product variables, dev personal schemas as target-scoped `resources.schemas`, budget policy placeholders), `resources/<product>.pipeline.yml` (serverless SDP, `root_path`, glob, `event_log` in ops), `resources/<product>.job.yml` (pipeline task, schedule, notifications, tags), Lakeflow Connect gateway + ingestion pipelines (lakeflow-connect), dashboard (optional), `src/pipeline/{bronze,silver,gold}.py` (`pyspark.pipelines`), `src/<product>_lib/transformations.py` (pure DataFrame functions), `tests/{conftest.py,test_transformations.py}` (local Spark), `README.md`, `CODEOWNERS.snippet`, `ci-paths.snippet`.
- [x] Write `test_template.py` (combinations: autoloader×{json,csv}×dashboard yes/no, lakeflow-connect, none) → FAIL.
- [x] Implement the template → generated bundles validate dev/test/prod --strict + conformance; generated unit tests pass with local PySpark.
- [x] Generate `bundles/sales/orders` (autoloader, json, dashboard yes, source `crm`) and commit it; `test_bundles.py` covers it.

### Task 7: Review and finish
- [x] Full gates: `pytest tests/bundles` (all), Phase 2 gates (Task 1 touched infra), yamllint-equivalent check via `python -c yaml.safe_load` on all YAML.
- [x] Independent code review (requesting-code-review), fix findings.
- [x] Commit; Phase 3 summary (values to fill, decisions, next: Phase 4).

## Verification commands

```bash
export DATABRICKS_CLI=<path to databricks ≥ 1.30>
uvx --with pyyaml --with pyspark pytest tests/bundles -q
cd bundles/sales/orders && databricks bundle validate --strict -t dev   # against a real workspace
```

# Phase 4 — ETL/ELT Reference Scenarios and Shared Library Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A tested shared library (`dataplatform` wheel built with uv), one runnable reference implementation per ETL/ELT scenario of design §6.2, the bundles that deploy them, the DQ collector deferred from Phase 3, and the data-product template extended with the library-based ingestion patterns — with `ruff`, `sqlfluff` and `pytest` (unit, contract, data quality, bundles) green.

**Architecture:** Business logic lives in pure `DataFrame -> DataFrame` functions (library or scenario `utilities/`), unit-tested on local Spark. Pipeline files under `src/pipelines/sNN_*/transformations/` only wire those functions to `pyspark.pipelines` decorators; a fake `dp` module lets contract tests import every pipeline file and check the declared graph (table names, expectations, configuration keys) without a workspace. `bundles/reference` deploys the self-contained scenarios (runnable on seeded files after Terraform); `bundles/reference-sources` deploys the scenarios that need a real source system (JDBC, REST, Event Hubs, Federation). Both build the wheel as a bundle artifact.

**Tech Stack:** Python 3.12 (serverless environment 6), uv workspace, PySpark 4.x locally, `pyspark.pipelines` / Lakeflow SQL, Python Data Source API, Delta MERGE, AI/BI metric views, dbt-databricks (optional), pytest, jsonschema, ruff, sqlfluff (dialect `databricks`), Databricks CLI ≥ 1.30 for bundle validation.

## Global Constraints

- No `import dlt`, no `APPLY CHANGES`, no `LIVE.` prefix, no DBFS paths, no Hive metastore, no mounts, no legacy pipeline `target`.
- Tables are managed Unity Catalog tables with `CLUSTER BY AUTO` (or explicit keys where access paths are known); no partitioning or Z-ORDER on new tables.
- No literals for catalogs, schemas, paths or hosts in code: pipelines read `spark.conf.get(...)` (pipeline `configuration`), jobs read job parameters; resolved by `dataplatform.common.config`.
- Audit columns `_ingested_at`, `_source_system`, `_source_file`, `_pipeline_update_id`, `_record_hash` come from one helper (`dataplatform.common.audit.add_audit_columns`).
- Secrets only from Key Vault-backed secret scopes (`dbutils.secrets.get`) or Unity Catalog connections / service credentials; never in configuration, logs or exceptions.
- Wheel runtime dependencies limited to what serverless environment 6 can install from PyPI (`pyyaml`); `requests`-free (stdlib `urllib`) so the REST framework is testable with a local HTTP server.
- Preview features flagged inline: Python Data Source API [status per Verified facts], pipeline `environment` [PREVIEW], usage policies [PUBLIC PREVIEW], Oracle/PostgreSQL CDC [BETA/PREVIEW], metric view joins [BETA].
- Placeholders `<<FILL_ME>>`; no company names, IDs or IPs (principle 9). Example domain: an FMCG beverages business (outlets, SKUs, orders, shipments) described generically.
- Every file complete and runnable; comments explain why, not what.

## Verified facts

Checked against docs.databricks.com / learn.microsoft.com on 2026-12-06 ("no label" = the page shows no status).

- `dp.create_auto_cdc_flow(target, source, keys, sequence_by, ..., apply_as_deletes, except_column_list, stored_as_scd_type, track_history_column_list, name, once)` and `dp.create_auto_cdc_from_snapshot_flow(target, source, keys, stored_as_scd_type, track_history_*, once, name)`; `source` may be a function `(latest_version: int | None) -> (DataFrame, version) | None` (returning None on the first call fails the update). No label.
- `dp.expect`, `expect_or_drop`, `expect_or_fail`, `expect_all`, `expect_all_or_drop`, `expect_all_or_fail` exist under `dp` (not in open-source PySpark 4.3: tests use a fake `dp`). **Expectations on a materialized view force a full refresh** → expectations go on streaming tables; MVs stay expectation-free where incremental refresh matters.
- `@dp.table(..., cluster_by_auto=True, private=...)`; `@dp.materialized_view(refresh_policy="incremental_strict")`; SQL `REFRESH POLICY {AUTO|INCREMENTAL|INCREMENTAL STRICT|FULL}` before `AS` — **Beta**. sqlfluff 4.6 cannot parse it, so refresh policies are set from Python.
- SQL: `CREATE FLOW f AS AUTO CDC INTO t FROM STREAM(s) KEYS (...) APPLY AS DELETE WHEN ... SEQUENCE BY ... COLUMNS * EXCEPT (...) STORED AS SCD TYPE 2 [TRACK HISTORY ON ...]`; snapshot form `AUTO CDC INTO t FROM SNAPSHOT (query) [WITH VERSION (query)] KEYS (...)`. sqlfluff parses the feed form.
- Parameters: Python `spark.conf.get("key")`, SQL `'${key}'`, from pipeline `configuration`.
- Pipeline `environment: dependencies: [...]` (pip requirement lines; official example `dist/*.whl` with a bundle-built artifact); `environment_version` there is Public Preview → not set. Jobs: `environments[].spec.dependencies` with `../dist/*.whl`-style paths (default-python template pattern). `sync.paths` outside the root works and must include `.`.
- Auto Loader: Excel `cloudFiles.format = "excel"` (DBR 17.1+, `dataAddress`, `headerRows`, streaming needs `cloudFiles.schemaEvolutionMode = "none"`); XML `"xml"` + `rowTag` (example uses `rescue`); `schemaEvolutionMode` ∈ addNewColumns | none | rescue | failOnNewColumns; `_rescued_data` default; `useManagedFileEvents` needs an external location with file events.
- Event Hubs via Kafka with UC service credential: `kafka.bootstrap.servers=<ns>.servicebus.windows.net:9093`, `subscribe`, `databricks.serviceCredential` (DBR 16.1+, serverless OK); do NOT set any `kafka.sasl.*` / `kafka.security.protocol`.
- Metric views: `CREATE OR REPLACE VIEW v WITH METRICS LANGUAGE YAML AS $$ version: 1.1 ... $$` (SQL warehouse / DBR 16.4+); keys `version, comment, source, filter, joins, dimensions (newer docs: fields, dimensions still accepted), measures`; `MEASURE(m)` in queries; joins Beta.
- Python Data Source API: `DataSource` (`name`, `schema`, `reader`, `simpleStreamReader`), `SimpleDataSourceStreamReader` (`initialOffset`, `read(start) -> (iter, offset)`, `readBetweenOffsets`, `commit`), `spark.dataSource.register`; DBR 15.4+/serverless env 2+; usable in pipelines. No label → flagged "status unconfirmed".
- Federation: `CREATE FOREIGN CATALOG c USING CONNECTION conn OPTIONS (database 'db')`; connection types `sqlserver`, `sqldw`. No label.
- `MERGE [WITH SCHEMA EVOLUTION] INTO ... WHEN NOT MATCHED BY SOURCE`; IDENTITY: BIGINT only, non-contiguous, disables concurrent transactions; `CLUSTER BY AUTO` needs UC managed table + predictive optimization (`CREATE OR REPLACE` without it turns it off).
- Lakeflow Connect query-based connectors: `ingestion_definition.connection_name` + `table_configuration.query_based_connector_config.cursor_columns`; SCD modes `SCD_TYPE_1|SCD_TYPE_2|APPEND_ONLY`.

## File structure

```text
pyproject.toml                      # uv workspace root: members, dev group, ruff/pytest config (replaces ruff.toml)
uv.lock
.sqlfluff                           # dialect databricks, placeholder templater for :param and ${conf}
src/
  dataplatform/                     # the wheel
    pyproject.toml                  # name dataplatform, version, deps [pyyaml], build backend hatchling
    README.md
    src/dataplatform/
      __init__.py                   # __version__
      common/{config,audit,naming,logging,secrets}.py
      quality/{rules,quarantine,event_log}.py
      ingestion/autoloader.py       # reader builder shared by s01, s08 and the template
      ingestion/jdbc/{watermark,extract}.py
      ingestion/rest/{client,pagination,datasource}.py
      ingestion/metadata_driven/{model,generator}.py
      cdc/merge.py
      backfill/planner.py
      reconcile/compare.py
  pipelines/
    s01_files_autoloader/{README.md,transformations/*.py}
    s03_saas_api/{README.md,transformations/orders_api.py}
    s04_streaming/{README.md,transformations/*.py}
    s05_cdc_scd/{README.md,transformations/{customers_scd.py,products_snapshot.py,outlets_scd.sql}}
    s06_silver/{README.md,transformations/*.py,utilities/cleansing.py}
    s07_gold/{README.md,transformations/*.py|*.sql,utilities/keys.py}
    s08_metadata_driven/{README.md,transformations/generate.py}
    s02_relational/{README.md,transformations/federated_outlets.sql}
  jobs/
    jdbc_incremental_extract.py, merge_upsert.py, backfill_driver.py, seed_reference_data.py, dq_collector.py
    sql/{metric_view_sales.sql,optimize_report.sql}
  config/
    sources/*.yml                   # metadata-driven source definitions (s08)
    quality/*.yml                   # reusable expectation rule sets (s06, s08)
    schemas/{source.schema.json,rule_set.schema.json}
  dbt/                              # OPTIONAL dbt-databricks project (delete if unused)
bundles/
  reference/                        # self-contained scenarios; integration-test target in Phase 6 (dev/test only)
  reference-sources/                # scenarios needing real sources (JDBC, REST, Event Hubs, Federation)
  platform-observability/           # + dq_collector job and DQ views/dashboard page
templates/data-product/             # + ingestion patterns jdbc | rest | metadata-driven, include_dbt
tests/
  conftest.py                       # local Spark fixture, fake dp module
  unit/                             # library + job + scenario utilities
  contract/                         # JSON schema of configs, pipeline graphs vs bundle configuration
  data_quality/                     # rule sets classify sample rows as intended
  bundles/                          # (Phase 3) + new bundles picked up automatically
infra/layers/30-databricks-workspace/  # foreign catalogs (federation); reference domain in dev/test tfvars
```

**Spec deviations (decided up front):**
- `docs/patterns/*.md` pages are written in Phase 7; each scenario folder gets a short `README.md` ("use when / avoid when / runs on") that Phase 7 turns into the pattern page.
- Lakeflow Connect (s02a) is not duplicated: the template's `lakeflow-connect` pattern and the resource-library snippets are the reference; `s02_relational/README.md` points to them.
- Reference scenarios are split over two bundles (self-contained vs. needs a source system) so the integration suite (Phase 6) never depends on external systems.
- Excel/XML ingestion are shown in s01 with their runtime caveats; Zerobus Ingest and Kafka direct are documented only (README of s04).

## Tasks

### Task 1: Workspace scaffolding and infra touch-ups
**Files:** `pyproject.toml`, `uv.lock`, `.sqlfluff`, delete `ruff.toml`, `.gitignore`, `tests/conftest.py`, `tests/bundles/{conftest.py,bundle_support.py,test_*.py}`, `infra/modules/workspace/uc-foreign-catalogs/*` (or extension of `uc-connections`), `infra/layers/30-databricks-workspace/{main,variables}.tf`, `tests/layer30.tftest.hcl`, `infra/envs/{dev,test}/30-databricks-workspace.tfvars`.
**Produces:** `uv sync` creates one dev environment for the whole repo; `uv run pytest tests/unit` etc.; shared fixtures `spark` (local, UTC, 1 shuffle partition) and `fake_dp` (records `table`, `materialized_view`, `temporary_view`, `create_streaming_table`, `create_auto_cdc_flow`, `create_auto_cdc_from_snapshot_flow`, `append_flow`, `expect*` calls); helpers of `tests/bundles` moved from `conftest.py` into `bundle_support.py` (no module named `conftest` imported by tests, so root and folder conftests coexist).
- [ ] Move ruff settings into `pyproject.toml` (`[tool.ruff]`), add `[tool.pytest.ini_options]` (testpaths, markers `spark`, `delta`), dev group: pytest, pyspark>=4.0,<5, pyyaml, jsonschema, ruff, sqlfluff.
- [ ] `.sqlfluff`: dialect `databricks`, templater `placeholder` with a regex matching `:name` and `${name}`; exclude rules that fight Lakeflow SQL (documented why).
- [ ] Refactor `tests/bundles` imports; all 79 bundle tests still pass.
- [ ] Layer 30: `foreign_catalogs` map (`connection`, `options`, `grants`) → `databricks_catalog` with `connection_name`; test + tfvars example (commented); `reference` domain (sources `files`, `erp`, `api`, `events`) in dev and test tfvars only. Phase 2 gates pass.

### Task 2: Library core — config, naming, audit, logging, secrets, Auto Loader reader
**Files:** `src/dataplatform/**/common/*`, `ingestion/autoloader.py`, `tests/unit/test_common_*.py`, `tests/unit/test_autoloader.py`.
**Interfaces (produced):**
- `config.setting(spark, key: str, default: str | None = None) -> str` (raises `MissingSettingError` naming the key when absent and no default); `config.qualified(catalog, schema, name) -> str` (backticks only when needed).
- `naming.snake_case(name) -> str`; `naming.standardize_column_names(df) -> DataFrame`.
- `audit.add_audit_columns(df, source_system: str, *, from_files: bool = False, update_id: str | None = None, hash_exclude: Sequence[str] = ()) -> DataFrame` adds `_ingested_at`, `_source_system`, `_source_file` (from `_metadata.file_path` when `from_files`), `_pipeline_update_id`, `_record_hash` (sha2-256 over sorted non-audit columns, NULL-safe).
- `audit.AUDIT_COLUMNS: tuple[str, ...]`.
- `logging.get_logger(name) -> logging.Logger` (single-line key=value records; secrets never formatted).
- `secrets.get_secret(scope, key) -> str` (dbutils via `databricks.sdk.runtime`, imported lazily).
- `autoloader.read_stream(spark, path, fmt, *, schema_hints=None, options=None, schema_evolution_mode=None) -> DataFrame` with per-format defaults (csv header, json multiLine off, excel/xml specifics, `inferColumnTypes`).
- [ ] Tests first (snake_case cases from the template incl. acronyms; hash stable under column order; hash changes when a value changes; NULL vs empty string differ; missing setting error message; reader options per format using a stub reader that records `.option()` calls) → FAIL → implement → PASS.

### Task 3: Library quality — rule sets, quarantine, event-log parsing
**Files:** `quality/{rules,quarantine,event_log}.py`, `src/config/quality/*.yml`, `src/config/schemas/rule_set.schema.json`, `tests/unit/test_quality_*.py`, `tests/data_quality/test_rule_sets.py`, `tests/contract/test_config_schemas.py`.
**Interfaces:** `Rule(name, constraint, action: Literal["warn","drop","fail"], description)`; `RuleSet(name, rules)`; `load_rule_set(path) -> RuleSet`; `RuleSet.expectations(action) -> dict[str, str]`; `apply(dp, rule_set) -> Callable` (decorator stacking `dp.expect_all`, `dp.expect_all_or_drop`, `dp.expect_all_or_fail`); `quarantine.split(df, rule_set) -> tuple[DataFrame, DataFrame]` (invalid rows carry `_failed_rules: array<string>`); `quarantine.evaluate(df, rule_set) -> DataFrame` (one boolean column per rule; used by DQ tests); `event_log.expectation_results(event_log_df) -> DataFrame` (one row per update × flow × expectation with passed/failed records).
- [ ] Rule-set YAML for outlets, orders, products; JSON schema; DQ tests feed good/bad sample rows and assert each rule's verdict; event-log test uses recorded `flow_progress` JSON samples.

### Task 4: Library ingestion — JDBC watermark, REST data source, metadata-driven model and generator
**Files:** `ingestion/jdbc/*`, `ingestion/rest/*`, `ingestion/metadata_driven/*`, `src/config/sources/*.yml`, `src/config/schemas/source.schema.json`, tests in `tests/unit/` and `tests/contract/`.
**Interfaces:** `jdbc.watermark.WatermarkWindow(low, high)`; `build_query(table, columns, watermark_column, window) -> str`; `partition_options(column, lower, upper, num_partitions) -> dict[str, str]`; `jdbc.extract.extract_increment(spark, url, table, ..., state_table) -> int` (reads window from and writes the new high mark to a Delta control table via MERGE); `rest.pagination.{PageNumber,Offset,NextLink,Cursor}` with `first() / next(response) -> request | None`; `rest.client.RestClient(base_url, headers, max_retries, backoff, rate_limit_per_sec).get(path, params) -> (status, headers, body)` retrying 429/5xx with `Retry-After`; `rest.datasource.RestDataSource` (short name `rest_api`, batch + `SimpleDataSourceStreamReader` with an offset = last cursor/updated-since); `metadata_driven.model.SourceDefinition` + `load_sources(directory) -> list[SourceDefinition]` (schema-validated, duplicate names rejected); `generator.register(dp, spark, source, settings)` declares bronze (Auto Loader) and silver (AUTO CDC SCD1/2 or MV) with the source's rule set.
- [ ] REST tests run the data source against a local `http.server` with pagination, a 429 with Retry-After and a 500 then success; secrets never appear in error text.
- [ ] Generator test uses `fake_dp` and asserts the graph per source definition.

### Task 5: Library cdc, backfill, reconcile
**Files:** `cdc/merge.py`, `backfill/planner.py`, `reconcile/compare.py`, tests.
**Interfaces:** `merge.latest_per_key(df, keys, sequence_by) -> DataFrame`; `merge.build_merge_sql(target, source_view, keys, columns, sequence_by, delete_condition=None, schema_evolution=False) -> str` (sequence guard makes reruns idempotent); `merge.merge_upsert(spark, df, target, keys, sequence_by, ...) -> None`; `planner.plan_windows(start: date, end: date, days: int) -> list[Window]`; `planner.parse_iso_date`; `reconcile.compare_counts`, `compare_aggregates(left, right, group_by, measures, tolerance)`, `compare_rows(left, right, keys, columns) -> ReconcileResult(matched, missing_left, missing_right, mismatched, sample)`.
- [ ] MERGE SQL tested as text and (marker `delta`, skipped without delta-spark) executed twice to prove idempotence.

### Task 6: Reference pipelines s01, s05, s06, s07, s08 + jobs + `bundles/reference`
**Files:** `src/pipelines/{s01,s05,s06,s07,s08}*/**`, `src/jobs/{seed_reference_data,merge_upsert,backfill_driver}.py`, `src/jobs/sql/*.sql`, `src/dbt/**`, `bundles/reference/**`, `tests/unit/test_scenario_*.py`, `tests/contract/test_pipeline_graphs.py`.
- [ ] Seed job writes deterministic sample files (csv/json/parquet, outlets/products/orders CDC feed and snapshots) to the landing volume; generator functions unit-tested.
- [ ] s01 bronze per format; s05 AUTO CDC SCD1 + SCD2 from feed (Python), SCD2 from snapshot, SQL variant; s06 cleansing/typing/dedup/conformance + rule-set expectations + quarantine table; s07 star schema with deterministic hash keys, inferred members for late dimensions, MVs (`REFRESH POLICY` per Verified facts), metric view SQL task; s08 generic pipeline over `src/config/sources`.
- [ ] Contract test: import every pipeline file with `fake_dp`, compare declared tables/expectations and `spark.conf` keys read with the pipeline `configuration` in `bundles/reference`.
- [ ] Bundle: artifact `dataplatform` (`uv build --wheel`), `sync.paths: [../../src]`, pipelines on serverless with the wheel in `environment.dependencies`, jobs (seed → pipelines → gold → metric view; merge upsert; backfill driver; optional dbt job), personal dev schemas per Phase 3 conventions; validates dev/test/prod; conformance passes.

### Task 7: Source-dependent scenarios s02, s03, s04 + `bundles/reference-sources`
**Files:** `src/pipelines/{s02,s03,s04}*/**`, `src/jobs/jdbc_incremental_extract.py`, `bundles/reference-sources/**`, tests.
- [ ] s02: JDBC watermark extract job (secrets from the scope; partitioned read), federated MV over a foreign catalog (SQL), README pointing to Lakeflow Connect pattern; s03: REST data source pipeline; s04: Event Hubs Kafka endpoint with UC service credential → bronze streaming table → silver with watermark and windowed aggregate.
- [ ] Bundle validates dev/test/prod; graph contract tests pass.

### Task 8: DQ collector (platform-observability) and template extensions
**Files:** `src/jobs/dq_collector.py` (or bundle-local copy), `bundles/platform-observability/resources/dq_collector.job.yml`, `src/sql/v_dq_*.sql`, dashboard page, `templates/data-product/**`, `tests/bundles/test_template.py`, regenerate `bundles/sales/orders`.
- [ ] DQ collector discovers `*_pipeline_event_log` tables in `ops` schemas via `system.information_schema.tables`, appends new expectation results incrementally (watermark per event log) to `<env>_platform.observability.dq_expectation_results`; unit-tested with sample event-log rows.
- [ ] Template: `ingestion_pattern` adds `jdbc`, `rest`, `metadata-driven` (library artifact path `../../../src/dataplatform`), `include_dbt`; new combinations in `test_template.py`; example unchanged except shared fixes.

### Task 9: Review and finish
- [ ] Gates: `uv run ruff check . && uv run ruff format --check .`, `uv run sqlfluff lint`, `uv run pytest tests/unit tests/contract tests/data_quality`, bundle tests, Terraform gates for layer 30.
- [ ] Independent code review (requesting-code-review), fix findings, commit, Phase 4 summary.

## Verification commands

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run sqlfluff lint src bundles
uv run pytest tests/unit tests/contract tests/data_quality -q
DATABRICKS_CLI=<cli ≥ 1.30> uv run pytest tests/bundles -q
```

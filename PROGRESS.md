# Build progress

Resume point for whoever continues this repository (person or assistant). The approved design is
[docs/superpowers/specs/2026-12-05-lakehouse-template-design.md](docs/superpowers/specs/2026-12-05-lakehouse-template-design.md);
each phase has a plan in [docs/superpowers/plans/](docs/superpowers/plans/). If this file and the
repository disagree, the repository wins.

| Phase | Status |
|---|---|
| 1 Design | done, approved |
| 2 Terraform | done, approved |
| 3 Bundles + custom template | done, approved |
| 4 ETL/ELT reference implementations + shared library | done, committed and pushed (plan: `2026-12-06-phase-4-etl-library.md`) |
| 5 Migration toolkit | done, committed and pushed (plan: `2026-12-06-phase-5-migration-toolkit.md`) |
| 6 CI/CD + tests | not started |
| 7 Documentation | not started |
| 8 Final consistency review | not started |

## Phase 4 tasks

| Task | Status | Notes |
|---|---|---|
| 1 Workspace scaffolding, infra touch-ups | done | uv workspace, fixtures, fake `dp`, foreign catalogs, `reference` domain |
| 2 Library core + Auto Loader reader | done | audit columns `_load_id` and `_source_file_modified_at` (repo differs from plan text) |
| 3 Library quality | done | |
| 4 Library ingestion (JDBC, REST, metadata-driven) | done | |
| 5 Library cdc, backfill, reconcile | done | + `merge_upsert(except_columns, create_target)`, `backfill.log.DeltaBackfillLog`, `Window.to_dict/parse`, `pending_windows`, `compare_column_hashes`; tolerance no longer applies to row counts |
| 6 Reference pipelines s01/s05/s06/s07/s08, jobs, `bundles/reference` | done | pipelines s01, s05-s08; jobs `reference_e2e`, `s01_file_arrival`, `s05_merge`, `s09_backfill`, `table_maintenance`, optional `dbt` (+ `src/dbt`); deviations below |
| 7 s02/s03/s04, `bundles/reference-sources` | done | s02 JDBC watermark job (classic) + federated MV; s03 REST data source pipeline; s04 Event Hubs (Kafka + service credential) with 5-minute windows; bundle validates dev/test/prod; deviations below |
| 8 DQ collector, template extensions | done | DQ collector: `src/jobs/dq_collector.py`, job `dq_collector` (collect -> `v_dq_update_results` -> `v_dq_failing_expectations`), dashboard page Data quality. Template: `ingestion_pattern` jdbc / rest / metadata-driven, `include_dbt`; `bundles/sales/orders` regenerated (README wording only) |
| 9 Gates, review, commit | done | gates green; code review findings fixed (decision rows from "Artifact build" on); committed in four commits and pushed |

## Phase 5 tasks

| Task | Status | Notes |
|---|---|---|
| 1 Test support | done | `tests/sql_script.py`: `statements`, `run`, `for_local_spark` (local Spark has no SIGNAL or persistent views: rewritten to `raise_error` and temporary views); fixture `script_module` |
| 2 Inventory templates, ADF inventory script | done | five header-only CSVs; `migration/adf/scripts/adf_inventory.py` (Git folder or ARM template); example factory with 8 pipelines |
| 3 Synapse inventory query, T-SQL examples | done | `inventory.sql`; examples 01–08; 02, 03, 06, 07 run locally as whole files, 01 and 08 their queries; 01, 04, 05, 08 as whole files on a workspace (Phase 6) |
| 4 Lakebridge templates, migration contract tests | done | `tests/contract/test_migration_assets.py` (T-SQL parse with `tsql`, CSV headers, Lakebridge keys and versions, links, wave files) |
| 5 Reconciliation job, wave schema | done | `migration/reconciliation/src/reconcile_wave.py`, `reconciliation_wave.schema.json`, `v_reconciliation_latest`; deviations below |
| 6 Reconciliation bundle, bundle tests | done | bundle `migration/reconciliation` (job per wave file); bundle tests scan `bundles/` and `migration/` |
| 7 Guides and templates | done | `docs/migration/{adf-mapping,synapse-mapping,phased-approach,reconciliation}.md`, `migration/cutover/{checklist,runbook-template}.md` |
| 8 Gates, review, finish | done; committed in four commits and pushed | two independent reviews (code; content against the docs) fixed: reconciliation `rows` columns, per-check errors, source-only columns, loader and schema agree case by case; ADF inventory (trigger minutes and state, activity runtimes, Web references, Power Query, empty folder); T-SQL examples return T-SQL's rows (collation, blank → 0, weeks, append-only keys); cutover keeps the Synapse loads through the hold period. Gates green: ruff, sqlfluff `src bundles migration`, 405 tests (1 skip: delta-spark), 148 bundle tests with CLI 1.30 |

## Decisions taken while building (differ from or add to the plan text)

| Where | Decision | Why |
|---|---|---|
| Pipeline configuration | Keys ending in `_schema` hold a schema name only; code reads `<schema>.<table>`, resolved in the pipeline's catalog | dev personal schemas (bundle test `test_dev_plan_uses_personal_schemas`); no catalog in code |
| Landing paths | `landing_path()` and `file_event_options()` live in `dataplatform.ingestion.autoloader`, shared by s01, s05, s08 | one implementation instead of one per scenario |
| s05 bronze | Python for both feeds, also for the SQL outlets scenario | one audit-column implementation (`add_audit_columns`) |
| Metric view | `src/jobs/metric_views/sales_metrics.yml` applied by `src/jobs/create_metric_views.py` (task `metric_views` of `reference_e2e`), not `src/jobs/sql/metric_view_sales.sql` | a view body cannot contain parameters; the job substitutes the gold schema and validates the YAML before `CREATE OR REPLACE VIEW ... WITH METRICS` |
| MERGE job | single sequence column `_change_order = struct(changed_at, change_seq)` | ties on `changed_at` are ordered the same way AUTO CDC orders them |
| Checkpoint volume | created at run time by the run SP (`CREATE VOLUME IF NOT EXISTS`), no bundle volume resource | the run SP has CREATE_VOLUME, the deploy SP does not; no Terraform change |
| Refresh policy | s07 materialized views keep the default AUTO; [BETA] INCREMENTAL STRICT documented in the s07 README, not set | the fact view's range join may not be incrementalizable; a strict policy would fail refreshes |
| Table maintenance | `src/jobs/sql/optimize_report.sql` is a report (`<ops>.table_maintenance_report`) of predictive optimization, own daily job `reference_table_maintenance`, not a step of `reference_e2e` | predictive optimization replaces OPTIMIZE/VACUUM jobs; its records arrive up to ~12 h late |
| dbt (optional) | `src/dbt` + `reference_dbt` (dbt task with `warehouse_id`, so a generated profile; table-update trigger on gold); linted from `src/dbt` with the jinja templater (root `.sqlfluffignore` skips every `dbt/` folder, also generated products') | sqlfluff accepts a templater only from the working directory's config |
| Resource library | links to the working examples above instead of copying them (`dbt_task` snippet of design §5.2) | no duplicate snippets to keep in step |
| SQL file tasks | contract test `tests/contract/test_sql_tasks.py`: every task passes exactly the `:markers` its file reads | a missing parameter only fails on the warehouse, after deploy |
| s02 JDBC compute | `reference_s02_jdbc_extract` runs on a classic job cluster (`job-classic` policy, `classic_compute_reason` tag) with URL + secret-scope credentials | design §3.1 names JDBC extraction as the classic fallback; serverless reads databases only through UC connections. UC JDBC connection (GA DBR 19+) documented as the serverless alternative: provider 1.146 cannot create JDBC connections |
| s02 Federation keys | pipeline configuration `source_catalog` / `source_schema` (not `foreign_*`) | `source_schema` is the bundle tests' marker for "read, never written" (personal-schema check) |
| s03 status | streaming Python data source flagged [STATUS UNCONFIRMED] in the README; batch reader in a job is the fallback | the docs page had no release label (2026-12) |
| s04 example data | cooler telemetry (temperature, door state per minute) rather than orders | a genuine streaming source in FMCG; shows watermark + windows |
| DQ collector discovery | tables named `*_event_log` in `ops` schemas and personal dev schemas `*_ops`, in catalogs `<env>_*` (`--catalog-prefix`) | event logs are `<product>_<pipeline>_event_log` (not only `*_pipeline_event_log`); dev bundles publish to personal schemas |
| DQ collector increments | watermark per event log in `dq_collector_watermarks` via the existing `DeltaWatermarkStore` (new `comment` field) and `next_window` (60-minute overlap); insert-only MERGE keyed on event log + event id + dataset + expectation; `expectation_results` gained `event_id` | re-read overlap without double counting; no second watermark implementation |
| DQ views | `v_dq_*` live in the `dq_collector` job (after collect), read the results table unqualified after `USE CATALOG/SCHEMA IDENTIFIER(:x)` | a view body cannot contain parameters; a view resolves unqualified names against the creation-time catalog/schema. The table must exist first, so collect always creates it |
| platform-observability sync | bundle now syncs `../../src/jobs` and builds the `dataplatform` wheel | the collector is a shared job script using the shared library |
| Template library patterns | jdbc / rest / metadata-driven build the `dataplatform` wheel (artifact path `../../../src/dataplatform`) and install it (pipeline `environment.dependencies` [PREVIEW] for rest and metadata-driven, task library for jdbc); jdbc's `extract` task runs the shared `src/jobs/jdbc_incremental_extract.py` (`sync.paths`) | one implementation of each pattern, as in `bundles/reference-sources`; no library code copied into products |
| Template rest silver | bronze keeps the raw JSON (`record`); `parse_records` in `<product>_lib` types it with `RECORD_FIELDS` before AUTO CDC | the API's field list is product logic, unit-tested on local Spark; bronze stays replayable when fields change |
| Template metadata-driven | `config/sources/<product>.yml` + `config/quality/<product>.yml` and `sources.py` (no bronze.py / silver.py); `config_root = ${workspace.file_path}/config` | more sources are more YAML files; the template test validates them against the shared JSON schemas |
| Template dbt | `src/dbt` (`<domain>_<product>` project, model `<product>_by_month` on gold) + `<product>_dbt.job.yml` (table update trigger on `<product>_by_day`), same shape as `reference_dbt`; README lints it with `uv run --project ../../../../.. sqlfluff` | a product folder has its own uv project without sqlfluff; the repository's root project carries the linters |
| Template ci-paths | library patterns add `src/dataplatform/**`, jdbc also `src/jobs/jdbc_incremental_extract.py` | a library change must run the product's CI |
| Generated imports | `dataplatform` imports sort with `pyspark` (third-party) in products | products install the library as a wheel; only `<product>_lib` is first-party there |
| Artifact build | every bundle and the template build the wheel with `uv build --wheel --clear --out-dir dist` | `src/dataplatform` is a uv workspace member: a plain `uv build` writes to the root `dist/`, while the bundle installs `<path>/dist/*.whl`; `--clear` drops stale wheels so the glob matches one file (`tests/contract/test_artifacts.py`) |
| MERGE NULLs | delete condition wrapped in `coalesce((...), false)`; rows with a NULL key are left out of the MERGE; `tie_breakers` removed | `NOT (NULL)` is NULL, so a NULL `op` skipped every clause; a NULL key never matches and would insert again on every re-run; one struct sequence column already orders ties |
| Reconcile | NULL-safe full outer join on the keys (`eqNullSafe`); duplicates compared as a per-key multiset of row hashes; an aggregate is a mismatch when only one side is NULL | NULL keys and duplicate rows were reported as differences (or hidden) |
| Backfill planner | `plan` refuses more than 48 KiB of task values before it writes anything (raise `window_days` or split the range) | the Jobs limit on task values and `for_each` inputs; failing after the log insert left orphan windows |
| JDBC watermark key | high mark keyed by the target bronze table (`JdbcSource.watermark_key`); passwords refused in the URL and in `--option` | two products extracting one source table into their own bronze tables must not share a mark; job parameters are visible on the job page |
| REST offset | records equal to the offset are re-delivered and absorbed by AUTO CDC; no batch unless something is newer; a numeric `start` is parsed; template setting `api_incremental_field` (the API's spelling) separate from silver's `sequence_column` | a record changed in the same second after a fetch was lost; the API's field name and silver's snake_case name differ |
| s04 device clocks | rule `CLOCK_RULE` drops readings whose device time is ahead of `enqueued_at` | one global watermark per query: a clock running ahead would make every later reading "late" |
| SCD2 untracked columns | the generator never tracks audit columns, `_rescued_data` or `sequence_by`; contract test `test_sql_scd2_flows_never_track_load_columns` for the SQL flows | each load (or a rescued-data change) opened a new version |
| DQ collector | skips views named `*_event_log`; session time zone UTC; dashboard labels say "Expectation failures" (a record failing two expectations counts twice) | a view over an event log doubled its results; watermarks are timestamp text |
| Template metadata-driven paths | landing folder `<source>/<product>/<name>` (one per definition, side by side); no expectation on the sequence column | Auto Loader reads subfolders, so one definition's folder must not contain another's; the generator leaves rows without a sequence out before expectations run |
| Template tests | generated pipelines are imported with the fake `dp` (configuration keys both ways, datasets, flows); the jdbc task's parameters go through the script's parser; the dev check reads `--<x>-schema=` job arguments (the DQ collector's `--ops-schema`, a search pattern, is exempt) | wiring between bundle YAML and code was only checked by eye |
| Migration guides (Phase 5) | written in `docs/migration/`; `migration/**/README.md` link to them | design §2: the source of truth lives in `docs/`; Phase 7 adds the nav |
| ADF examples | no new Databricks YAML: each example pipeline's equivalent is an existing reference resource, linked from `migration/adf/README.md` and named by the inventory script's `suggested_target` | one validated implementation per pattern |
| T-SQL lint | `synapse.sql` and `inventory.sql` excluded from the repository `databricks` sqlfluff lint (`.sqlfluffignore`), parsed with the `tsql` dialect by the contract test | one dialect per sqlfluff run |
| Synapse reconciliation | own job (`reconcile_wave.py` on `dataplatform.reconcile`) reading Synapse through the foreign catalog, not Lakebridge Reconcile | Lakebridge Reconcile has no Synapse source; it stays documented for SQL Server / Oracle sources |
| Reconciliation results | `<env>_platform.reconciliation.reconciliation_results` (personal schema in dev); columns `check_name` (not `check`, an SQL keyword) and `only_in_source` / `only_in_target` (the library's left/right); one MERGE per run, a retried run replaces its own rows | the platform catalog already holds cross-domain operational data; retries must not duplicate rows |
| Reconciliation checks | default `counts`, `aggregates` (with `group_by` or `measures`), `column_hashes`; `rows` only when it is the only check or a cheaper one failed, restricted to the non-key columns whose hashes differ (the listed `columns` when only a key differs); a check that cannot run ends the table with an `error` row after the results of the checks before it, and the other tables are still checked; the run fails after writing | `rows` reads and joins every filtered row; a failure in `rows` must not hide the `counts` result that triggered it; the failure mail names the tables, the report keeps the details |
| Reconciliation columns | without a `columns` list, a Synapse column missing on the target fails `column_hashes` (`_status` `only_in_source`); a `column_mapping` source column that does not exist is an error, not a silent no-op; the wave loader and the JSON schema are tested on one table of cases | a dropped column passed silently; the schema and the loader had drifted |
| Wave casts | the example wave has no `casts`; the guide says a cast moves the aggregates from Synapse to Spark | Federation pushes `CAST` down in filters only |
| Reconciliation report | `v_reconciliation_latest` = every check of each table's latest run (+ `table_passed`), refreshed by task `report_view` with `run_if: ALL_DONE`; notebook `reconciliation_report.py` | latest per check would keep an old failed `rows` result after the table reconciled |
| Reconciliation bundle | `migration/reconciliation` (outside `bundles/`), includes `../../bundles/_shared/*.yml`; one job per wave file, key `reconciliation_<wave>`, daily schedule (presets pause it outside prod); deleting the wave file is the decommission step | the toolkit's lifetime ends with the migration; the bundle tests scan both roots |
| ADF complexity | complex: a data flow (incl. Power Query), an activity to rewrite or unknown, nesting depth 3+, or more than 15 activities; medium: depth 2, more than 5 activities, or branching (Web, Until, Switch, variables); simple otherwise | a planning class for waves, not an effort estimate; Lakebridge Analyzer gives the detailed one |
| T-SQL collation | examples and guide use `UNICODE_CI_RTRIM` for `_CI_AS` semantics (also on `DISTINCT`, `ORDER BY`, the `string_agg` delimiter); `UTF8_LCASE` documented as the faster choice where values carry no trailing spaces | `UTF8_LCASE` keeps `'online ' <> 'online'` (checked on Spark 4.3); RTRIM modifiers exist for `UNICODE`/locale collations only |
| Identity keys example | 08 creates the dimension once and loads it with an insert-only MERGE (`xxhash64(product_id)`, Unknown member `-1`, NULL ids left out); facts `LEFT JOIN` + `coalesce(-1)` | a `CREATE OR REPLACE` rebuild dropped members facts still referenced |
| Cutover | the cutover moves the consumers, not the loads: ADF keeps loading Synapse and reconciliation keeps running through the hold period; only the hybrid ADF triggers stop and consumers' Synapse read access is revoked; the Synapse loads stop at decommission | a rollback to a Synapse that stopped loading would serve stale reports |
| Lakebridge names | `reconcile.yml` and the table configuration's file name keep the dev names (`dev_erp_sqlserver`, `dev_sales`), not placeholders; transformations map NULL to `'_null_recon_'` | the file name is looked up as `recon_config_<dialect>_<connection>_<report_type>.json` (Lakebridge source), so it cannot hold a placeholder; a transformation replaces Reconcile's NULL handling |
| Foreign catalog grants | the run SP needs `USE_CATALOG`, `USE_SCHEMA`, `SELECT` on `<env>_synapse_dw`; added to the commented `foreign_catalogs` examples of test/prod (`<<FILL_ME>>`) | the reconciliation job runs as the run SP |

## Follow-ups for Phase 8 (consistency review)

- `IDENTIFIER(:a || '.' || :b)` (string concatenation inside IDENTIFIER) is deprecated from Databricks
  Runtime 18.0 in favour of `IDENTIFIER(:a).IDENTIFIER(:b).name`; the Phase 3 views and
  `optimize_report.sql` use the old form (still supported on SQL warehouses). Switch all files together.
- Design §8.3 lists `system.data_quality_monitoring.table_results` among the observability sources;
  no view reads it yet (the DQ page covers pipeline expectations only).

## Follow-ups for Phase 6 (CI/CD + tests)

- s04: a streaming test of late and early (clock-ahead) readings against the 5-minute windows.
- `dataplatform.cdc.merge`: a MERGE execution test on Delta (`delta` marker); the unit tests check
  the statement text.
- Workspace suite: run the Synapse examples that need a workspace as whole files (01 with
  `CLUSTER BY AUTO`, 04 `MERGE`, 05 SQL script with `SIGNAL` / `GET DIAGNOSTICS` / `REPLACE WHERE`,
  08 `CLUSTER BY AUTO` dimension), and 07 unmodified (local runs rewrite `SIGNAL`). This settles the [STATUS UNCONFIRMED] flag on
  compound statements in a SQL file task, and `EXECUTE IMMEDIATE ... INTO` a script-local variable.
- Reconciliation: one end-to-end run against a federated Synapse (pushdown of `counts` and
  `aggregates` checked with `EXPLAIN`, `tinyint` values above 127, `char(n)` padding).
- Reconciliation: a Delta test of `write_results` (`delta` marker): a retried run replaces its own
  rows; the unit tests check the rows and the statement.
- Lakebridge: the documented commands (`analyze`, `transpile`, `reconcile`) were not executed here;
  run them once on a sample export, and settle whether `remote_query` still needs the workspace
  preview (Lakebridge's docs) or only DBR 18.3+ (the Databricks reference).

## Follow-ups for Phase 7 (documentation)

- Add `docs/migration/*.md` to the MkDocs nav and cross-link them from the getting-started pages.

## How to verify

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run sqlfluff lint src bundles migration
(cd src/dbt && uv run sqlfluff lint .)   # dbt models: jinja templater
uv run pytest tests/unit tests/contract tests/data_quality -q
DATABRICKS_CLI=<path to databricks CLI >= 1.30> uv run pytest tests/bundles -q
terraform fmt -check -recursive infra && tflint --recursive   # plus `terraform validate` per root
```

The Databricks CLI on PATH may be older than 1.30; bundle tests then skip. A 1.30.0 binary was
used for Phases 3–4 (download from the CLI's GitHub releases).

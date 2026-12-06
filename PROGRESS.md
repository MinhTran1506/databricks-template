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
| 4 ETL/ELT reference implementations + shared library | **in progress** (plan: `2026-12-06-phase-4-etl-library.md`) |
| 5 Migration toolkit | not started |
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
| 9 Gates, review, commit | in progress | gates green; code review done, findings fixed (decision rows from "Artifact build" on); commit awaits the user's go-ahead |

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

## How to verify

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run sqlfluff lint src bundles
(cd src/dbt && uv run sqlfluff lint .)   # dbt models: jinja templater
uv run pytest tests/unit tests/contract tests/data_quality -q
DATABRICKS_CLI=<path to databricks CLI >= 1.30> uv run pytest tests/bundles -q
terraform fmt -check -recursive infra && tflint --recursive   # plus `terraform validate` per root
```

The Databricks CLI on PATH may be older than 1.30; bundle tests then skip. A 1.30.0 binary was
used for Phases 3–4 (download from the CLI's GitHub releases).

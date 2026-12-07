# dataplatform

Shared Python library of the data platform. It holds what every pipeline and job would otherwise
write again: settings and names, audit columns, data-quality rules, ingestion readers (Auto Loader,
JDBC, REST, metadata-driven), idempotent MERGE, backfill windows and reconciliation. Bundles build it
as a wheel on every deploy and install it where their code runs, so a product never copies library
code.

## Rules of the library

- **Pure functions over DataFrames and small, explicit frameworks.** Nothing runs at import time
  (no Spark session, no I/O), so modules import cleanly in unit tests, pipelines and jobs alike.
- **PySpark is not a dependency.** The Databricks runtime provides it; installing PySpark on
  serverless would shadow Databricks Connect. The only runtime dependency is `pyyaml`. Every
  dependency is installed on every pipeline and job that uses the wheel, so keep the list short.
- **No hard-coded catalogs, schemas, paths or secrets.** Callers pass settings (pipeline
  `configuration`, job parameters); `common.config.setting` fails early with the missing key's name.
- **Inside a pipeline, use the declarative feature first** (AUTO CDC, expectations, Auto Loader).
  The library wraps them with platform defaults and only adds code for what they do not cover
  (MERGE in jobs, watermark extracts, backfill windows).

## Modules

| Module | What it does | Used by |
|---|---|---|
| `common.config` | `setting(spark, key, default)` reads pipeline configuration; `qualified(*parts)` quotes UC names | every pipeline and job |
| `common.audit` | `add_audit_columns`: `_ingested_at`, `_source_system`, `_source_file`, `_source_file_modified_at`, `_load_id`, `_record_hash` | every bronze table (s01, s03, s04, s05, template) |
| `common.naming` | `standardize_column_names`: snake_case from silver on (bronze keeps the source names) | s06 |
| `common.logging` | `log_event`: one `event key=value` line per event, credential-like keys redacted | every job in `src/jobs` |
| `common.secrets` | `get_secret(scope, key)` from the Key Vault-backed scope (same scope name in every environment) | s03, the JDBC extract, template rest |
| `ingestion.autoloader` | `read_stream` with format defaults (csv, json, xml, excel, parquet, avro, orc, text, binaryFile), `landing_path`, `file_event_options` | s01, s05, `merge_upsert` job, metadata-driven definitions |
| `ingestion.jdbc` | `next_window` / `build_query` (watermark + overlap, pushed-down query), `extract_increment`, watermark stores (`DeltaWatermarkStore`) | `src/jobs/jdbc_incremental_extract.py` (s02, template jdbc), `dq_collector` |
| `ingestion.rest` | `RestClient` (retries, Retry-After, rate limit, redacted errors), pagination strategies, the `rest_api` Python data source (batch and streaming) | s03, template rest |
| `ingestion.metadata_driven` | `load_sources` (YAML definitions in `config/sources`, validated as they load; the contract tests also check them against `src/config/schemas`), `register` (bronze Auto Loader + silver AUTO CDC per definition) | s08, template metadata-driven |
| `quality.rules` | YAML rule sets (`warn`, `drop`, `fail`) applied as expectations: `apply`, `streaming_table_expectations` | s06, s08, template metadata-driven |
| `quality.quarantine` | `split`: kept rows and rejected rows with `_failed_rules`, from the same verdicts as the expectations | s06 |
| `quality.event_log` | `expectation_results`: passed and failed records per expectation from a pipeline event log | `dq_collector` (bundle `platform-observability`) |
| `cdc.merge` | `latest_per_key` + `merge_upsert`: re-runnable Delta MERGE for jobs outside pipelines | `merge_upsert` job (s05) |
| `backfill` | `plan_windows` / `pending_windows` (half-open date windows), `DeltaBackfillLog` (resume after a failure) | `backfill_driver` job (s09) |
| `reconcile` | `compare_counts`, `compare_aggregates`, `compare_rows`, `compare_column_hashes`: cheapest check first | migration parallel runs (see `src/pipelines/s02_relational/README.md`) |

Each module's docstring explains the pattern, its limits and the alternative; the reference
scenarios in `src/pipelines` and `src/jobs` are the worked examples.

```python
# A pipeline source file (spark is injected by the pipeline runtime).
from dataplatform.common.config import setting
from dataplatform.quality.rules import load_rule_set, streaming_table_expectations

ORDERS = load_rule_set(f"{setting(spark, 'config_root').rstrip('/')}/quality/orders.yml")
dp.create_streaming_table(name="order_lines", cluster_by_auto=True, **streaming_table_expectations(ORDERS))
```

## How bundles use it

A bundle that imports the library declares the artifact and installs the wheel it builds:

```yaml
artifacts:
  dataplatform:
    type: whl
    build: uv build --wheel --clear --out-dir dist
    path: ../../src/dataplatform            # ../../../src/dataplatform from bundles/<domain>/<product>
```

| Runs on | Install |
|---|---|
| serverless pipeline | `environment.dependencies: [<path>/src/dataplatform/dist/*.whl]` ([PREVIEW] pipeline environments) |
| serverless job task | `environments[].spec.dependencies`, same path |
| classic job cluster (JDBC extract) | task `libraries: [{whl: <path>/src/dataplatform/dist/*.whl}]` |

The paths are relative to the resource file. Examples: `bundles/reference`,
`bundles/reference-sources`, `bundles/platform-observability`, and products generated with
`ingestion_pattern` jdbc, rest or metadata-driven.

Keep both build flags. This package is a member of the repository's uv workspace, where a plain
`uv build` writes the wheel to the workspace root's `dist/`, not to `src/dataplatform/dist`, and the
deploy then fails with "no matching files". `--clear` removes the wheel of an earlier version, which
`dist/*.whl` would match as well (two versions of one package fail to install).
`tests/contract/test_artifacts.py` runs every bundle's build command in a copy of the workspace.

## Develop

From the repository root (a uv workspace with this package as a member):

```bash
uv sync                                         # .venv with the library (editable) and the dev tools
uv run pytest tests/unit tests/data_quality -q  # local Spark (Java 17 or 21); delta tests skip without delta-spark
uv run ruff check . && uv run ruff format --check .
(cd src/dataplatform && uv build --wheel --clear --out-dir dist)   # what the bundles run on deploy
```

- Unit tests live in `tests/unit` (`test_<module>.py`); rule sets are pinned in `tests/data_quality`.
  Pipeline code is tested through the fake `pyspark.pipelines` module in `tests/fake_dp.py`, and SQL
  that a function sends to Spark through `tests/recording_session.py`.
- A change here reaches every product on its next deploy. Keep functions backwards compatible, or
  change every caller in the same pull request (`grep -rn "from dataplatform" src bundles templates`).
  Products generated with a library pattern run CI for `src/dataplatform/**` (their entry in
  `ci/bundle-paths.yml`, pasted from `ci-paths.snippet`).

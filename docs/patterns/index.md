# Patterns: the reference scenarios

Every ETL/ELT pattern of the platform exists once as runnable, tested code: the ten reference
scenarios of the design (§6.2). Each page says what the scenario builds, when to use it and when
not, and links to the code. Products reuse a pattern through the data product template's
`ingestion_pattern`, the shared library (s10), or by following a scenario's shape.

| Scenario | Primary implementation | Fallback documented | Runs as (bundle resource) |
|---|---|---|---|
| [s01 Files](../../src/pipelines/s01_files_autoloader/README.md) | Auto Loader into bronze streaming tables (CSV, JSON, Parquet, Excel, XML): schema hints, schema evolution, `_rescued_data`, managed file events; file arrival trigger | `COPY INTO` for a one-off bulk load | `bundles/reference`: pipeline `reference_s01_files`, job `reference_s01_file_arrival` |
| [s02 Relational sources](../../src/pipelines/s02_relational/README.md) | Lakeflow Connect (SQL Server CDC and change tracking, query-based connectors); Lakehouse Federation read-through; JDBC watermark extract | ADF copy through a self-hosted integration runtime during the transition; SAP through SAP Business Data Cloud or ADF landing files | `bundles/reference-sources`: pipeline `reference_s02_relational` (Federation), job `reference_s02_jdbc_extract` (classic job cluster); Lakeflow Connect: resource library snippets |
| [s03 SaaS and APIs](../../src/pipelines/s03_saas_api/README.md) | Lakeflow Connect where a connector exists; otherwise the `rest_api` Python data source with pagination, rate limits, retries and offsets ([STATUS UNCONFIRMED] streaming reader) | a plain job with the library's `RestClient` for a one-off pull; the batch reader in a scheduled job | `bundles/reference-sources`: pipeline `reference_s03_api` |
| [s04 Streaming](../../src/pipelines/s04_streaming/README.md) | Event Hubs through its Kafka endpoint, authenticated by a Unity Catalog service credential, into a streaming table with watermarks and 5-minute windows | another Kafka cluster with the same code; Zerobus Ingest for producers that push | `bundles/reference-sources`: pipeline `reference_s04_streaming` |
| [s05 CDC and SCD](../../src/pipelines/s05_cdc_scd/README.md) | AUTO CDC into SCD type 1 and type 2 from change feeds; AUTO CDC FROM SNAPSHOT | idempotent `MERGE` in a job (`dataplatform.cdc`) for a table the pipeline does not own | `bundles/reference`: pipeline `reference_s05_cdc`, job `reference_s05_merge` |
| [s06 Silver](../../src/pipelines/s06_silver/README.md) | cleansing, typing, deduplication, conformance; expectations from YAML rule sets (warn, drop, fail); quarantine | — | `bundles/reference`: pipeline `reference_s06_silver` |
| [s07 Gold](../../src/pipelines/s07_gold/README.md) | star schema with deterministic hash keys, SCD 2 dimensions, inferred members for late-arriving dimensions, materialized views, metric views | `GENERATED ALWAYS AS IDENTITY` keys when dense integers are needed | `bundles/reference`: pipeline `reference_s07_gold`, task `metric_views` of `reference_e2e` |
| [s08 Metadata-driven](../../src/pipelines/s08_metadata_driven/README.md) | one generic pipeline declaring bronze and silver for every definition in `src/config/sources/*.yml` | a pipeline per source, in code (s06) | `bundles/reference`: pipeline `reference_s08_metadata` |
| [s09 Backfill and reprocessing](s09-backfill.md) | parameterized, resumable date-range backfill job; selective full refresh of pipeline tables | — | `bundles/reference`: job `reference_s09_backfill` |
| [s10 Shared library](s10-shared-library.md) | the `dataplatform` wheel, built with uv and deployed as a bundle artifact | Poetry | artifact `dataplatform` of every bundle that installs it |

The decision guides compare the options across scenarios: [ingestion](../decisions/ingestion.md),
[change data and SCD](../decisions/change-data.md),
[pipeline, job or dbt](../decisions/orchestration.md),
[metadata-driven or per source](../decisions/metadata-driven.md).

## Reading a pattern page

The pages of s01 to s08 are the READMEs next to their code (`src/pipelines/<scenario>/README.md`),
rendered here; s09 and s10 have no folder of their own and are written in this section. Each page
has the same parts:

| Part | What it tells you |
|---|---|
| Opening table | the datasets or tasks the scenario builds, with their kind and role |
| **Use when** / **Avoid when** | the situations the pattern fits, and what to use instead when it does not |
| **Runs on** | the compute and the bundle resource that deploys it |
| Settings | the pipeline configuration keys or job parameters, set by the bundle per target |
| Things to know | behavior that matters in production: ordering, reprocessing, limits, pitfalls |

The code of every scenario is unit-tested on local Spark in `tests/unit` (a module per scenario or
library module), and the self-contained scenarios end to end by `tests/integration` after the
deploy to test; s09 and s10 list their tests.

Status flags (`[PREVIEW]`, `[BETA]`, `[STATUS UNCONFIRMED]`) mark features that are not generally
available; the [feature-status register](../reference/feature-status.md) lists each one with its
check date and source.

## How the reference bundles deploy them

Two bundles deploy the scenarios, both into the reference domain (catalog `<env>_reference`), which
Terraform layer 30 creates in dev and test only. Their prod target exists because every bundle
shares `bundles/_shared/targets.yml`; it is validated, never deployed.

| Bundle | Scenarios | Needs | Deployed by |
|---|---|---|---|
| [bundles/reference](../../bundles/reference/databricks.yml) | s01, s05, s06, s07, s08, s09; the Synapse SQL examples, table maintenance, optional dbt | nothing outside the workspace: the `seed` task of `reference_e2e` writes sample files into the landing volume | each engineer to dev; CI to test, where it is the integration suite |
| [bundles/reference-sources](../../bundles/reference-sources/databricks.yml) | s02, s03, s04 | a real source per scenario: connection values (`<<FILL_ME>>` in `databricks.yml`), the secret scope, foreign catalog and service credential of layer 30, serverless network access (layer 20) | each engineer to dev; CI to test |

Both sync the repository's `src/` folder (pipelines, jobs, configuration) and build the
`dataplatform` wheel on every deploy. In dev every engineer deploys a personal copy: names prefixed
`[dev <user>]`, schedules paused, tables in personal schemas `dev_<user>_reference_<layer>`; the
landing volume is shared.

`reference_e2e` runs the self-contained scenarios in dependency order:

```mermaid
flowchart LR
  seed --> s01["s01 files"]
  seed --> s05["s05 CDC"]
  seed --> s08["s08 metadata-driven"]
  seed --> merge["s05 MERGE job"]
  s01 --> s06["s06 silver"]
  s05 --> s07["s07 gold"]
  s06 --> s07
  s07 --> mv["metric views"]
  s07 --> s09["s09 backfill"]
```

`reference_reset` empties the domain, seeds the first batch again and fully refreshes every
pipeline, so a run starts from known data. In test, CI runs the reset, then `reference_e2e` with
one seed batch and again with two, and checks the tables after each run
([tests/integration](../../tests/integration/test_reference_e2e.py), [CI/CD](../../ci/README.md)).

From the repository root:

```bash
uv run just validate bundles/reference              # offline, as CI validates it
uv run just deploy bundles/reference <your-profile>  # your dev target
cd bundles/reference
databricks bundle run reference_e2e -t dev --profile <your-profile>
```

The same checks run against your dev deployment with
`uv run just integration <stage> <your-profile> dev_<user>_reference_` (stages `reset`, `e2e-1`,
`e2e-2`, `sql-examples`). A reset in dev empties the shared dev landing volume for every developer.

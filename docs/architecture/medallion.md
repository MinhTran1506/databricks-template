# Medallion layers

Data moves through the schemas of its domain catalog in one direction: files land in a volume,
bronze keeps each record as received, silver makes it correct and current, gold shapes it for the
people and tools that read it. Each layer is a schema that Terraform creates
([Unity Catalog](unity-catalog.md)); the tables in it come from the products' pipelines. The
reference scenarios in `src/pipelines` show every step, and `bundles/reference` and
`bundles/reference-sources` deploy them into the `reference` domain.

```mermaid
flowchart LR
  files["Files: exports, drops, ADF copies"] --> landing["landing volumes"]
  landing -->|"Auto Loader"| bronze["bronze per source"]
  db["Databases, APIs, Event Hubs"] -->|"Lakeflow Connect, Federation, JDBC, REST, Kafka"| bronze
  bronze -->|"typing, rules, AUTO CDC"| silver["silver"]
  silver -.->|"rejected rows"| quarantine["quarantine table"]
  silver -->|"materialized views"| gold["gold"]
  gold --> readers["Dashboards, Genie, Power BI"]
  bronze -.->|"event logs"| ops["ops"]
  silver -.-> ops
  gold -.-> ops
```

## The layers

| Layer | Schema | What it holds | How it is built |
|---|---|---|---|
| landing | `landing` (volumes `landing.<source>`) | files as the source delivered them | written by source systems, file drops or ADF; products only read |
| bronze | `bronze_<source>` | every record as received, append-only, with the audit columns `_ingested_at`, `_source_system`, `_source_file`, `_source_file_modified_at`, `_load_id`, `_record_hash` (`dataplatform.common.audit`) and `_rescued_data` for what did not fit | streaming tables; the source's own names and types, so bronze can be replayed |
| silver | `silver` | typed, snake_case, deduplicated and conformed rows that passed the rules: the current version (SCD type 1) or the history (SCD type 2) per key | streaming tables with AUTO CDC and expectations from YAML rule sets |
| gold | `gold` | star schemas, aggregates and metric views for reporting | materialized views, refreshed incrementally on serverless where the engine can |
| ops | `ops` | each pipeline's event log, run audit, maintenance and backfill records | published by every pipeline (`event_log`), written by jobs |

The example product follows the same path: `bundles/sales/orders` reads JSON from
`/Volumes/<env>_sales/landing/crm/orders/` into `bronze_crm.orders` (Auto Loader), keeps the latest
row per `order_id` in `silver.orders` (AUTO CDC) and aggregates it into `gold.orders_by_day`
([its README](../../bundles/sales/orders/README.md)).

## The reference scenarios by layer

| Scenario | Into bronze | Silver | Gold |
|---|---|---|---|
| [s01 Files](../../src/pipelines/s01_files_autoloader/README.md) | Auto Loader over CSV, JSON, Parquet, XML, Excel: `bronze_files.s01_*`, one table per feed | | |
| [s02 Relational](../../src/pipelines/s02_relational/README.md) | Lakeflow Connect (resource library), a federated materialized view in `bronze_erp`, the JDBC watermark job | | |
| [s03 SaaS and APIs](../../src/pipelines/s03_saas_api/README.md) | REST API through the library's `rest_api` data source ([STATUS UNCONFIRMED] as a streaming source): `bronze_api.s03_orders_api`, raw JSON | `s03_orders` (SCD 1) | |
| [s04 Streaming](../../src/pipelines/s04_streaming/README.md) | Event Hubs through the Kafka endpoint and a service credential: `bronze_events.s04_cooler_events` | `s04_cooler_temperature_5min` (5-minute windows) | |
| [s05 CDC and SCD](../../src/pipelines/s05_cdc_scd/README.md) | change feeds and daily snapshots: `bronze_erp.s05_customer_changes`, `s05_outlet_changes` | `s05_customers_current` (SCD 1), `s05_customers_history`, `s05_outlets_history`, `s05_products_history` (SCD 2) | |
| [s06 Silver](../../src/pipelines/s06_silver/README.md) | reads the s01 order lines | `s06_order_lines` (SCD 1) and `s06_order_lines_quarantine` | |
| [s07 Gold](../../src/pipelines/s07_gold/README.md) | | reads s05 and s06 | `dim_date`, `dim_outlet` (SCD 2), `dim_product`, `fact_order_lines`, `agg_sales_daily`; metric view `sales_metrics` |
| [s08 Metadata-driven](../../src/pipelines/s08_metadata_driven/README.md) | one generic pipeline over `src/config/sources/*.yml`: `bronze_files.crm_outlets`, `erp_products` | `outlets` (SCD 2), `products` (SCD 1) | |

Each scenario's README says when to use it and when not; the [patterns](../patterns/index.md)
section adds the backfill (s09) and the shared library (s10).

## Rules and quarantine

Silver is where data is checked. The rules live in YAML rule sets (`src/config/quality/*.yml`),
reviewed by data stewards and pinned by the tests in `tests/data_quality`, and the library applies
them as pipeline expectations (`dataplatform.quality.rules`):

| Action | The row | Where it shows |
|---|---|---|
| `warn` | is kept and counted | the event log, the data quality dashboard |
| `drop` | is left out of the silver table; s06 copies it to the quarantine table with `_failed_rules` and `_quarantined_at` (`dataplatform.quality.quarantine`) | the event log, the quarantine table |
| `fail` | stops the update | a failed pipeline update |

The quarantine keeps the rejected rows next to the silver table, where data stewards can read why
each one failed. Expectations belong on streaming tables, where the rows a `drop` rule rejects
reach the quarantine as they arrive. A materialized view with expectations still refreshes
incrementally, except when it reads a view that has expectations, or has a `drop` expectation and
`NOT NULL` columns. [Data quality](../standards/data-quality.md) is the standard.

## Operational data

Every pipeline publishes its event log to its domain's `ops` schema as
`<product>_<pipeline>_event_log`; the conformance check fails a pipeline without one. The
`dq_collector` job of [platform-observability](../../bundles/platform-observability/README.md)
collects the expectation results of all of them every hour into `<env>_platform.observability`,
where the platform dashboard reads them. Jobs keep their own records in `ops` too: the backfill
log of s09, the MERGE job's checkpoints (a volume), the predictive optimization report of
`reference_table_maintenance`. In dev all of it goes to the personal schemas
(`dev_<user>_<product>_ops`).

## What runs where

Pipelines build the tables; jobs orchestrate them and do the imperative work a pipeline cannot do
(design §6.1).

| Workload | Kind | Compute | In the reference |
|---|---|---|---|
| bronze, silver and gold tables | Lakeflow Spark Declarative Pipelines, triggered | serverless | `reference_s01_files`, `reference_s05_cdc`, `reference_s06_silver`, `reference_s07_gold`, `reference_s08_metadata`; `reference_s02_relational`, `reference_s03_api`, `reference_s04_streaming` (for latency in seconds, run the pipeline from a continuous job, [continuous_pipeline.job.yml](../../bundles/_shared/resource-library/resources/continuous_pipeline.job.yml), and keep it triggered: Databricks discourages the pipeline's own continuous mode for new pipelines, without removing it; see [Triggers](../decisions/triggers.md)) |
| order of the pipelines, events that start them | Lakeflow Jobs: pipeline tasks, a file-arrival trigger, a table-update trigger | serverless | `reference_e2e` (seed, pipelines in dependency order, metric views, backfill), `reference_s01_file_arrival`, the optional `reference_dbt` |
| incremental JDBC extract | job | classic job cluster (`job-classic` policy): JDBC with secret-scope credentials does not run on serverless | `reference_s02_jdbc_extract` |
| MERGE into a table no pipeline owns | job | serverless | `reference_s05_merge` |
| date-range backfill | job (`for_each` over windows) | serverless | `reference_s09_backfill` |
| SQL files: reports, converted Synapse examples | job, SQL file tasks | serverless SQL warehouse (`<env>-etl`) | `reference_table_maintenance`, `reference_sql_examples` |

Jobs also run the work around the pipelines: the seed and reset of the reference data, the metric
view DDL (`create_metric_views.py`), the reconciliation of a migration wave. The decision guides
[pipeline, job or dbt](../decisions/orchestration.md) and [compute](../decisions/compute.md) explain
the choice.

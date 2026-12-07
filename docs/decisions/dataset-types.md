# Dataset types

**Question.** Which kind of dataset should a table or an intermediate step be: a streaming table, a
materialized view, a view, a temporary view inside a pipeline, or a plain Delta table written by a
job?

**Recommendation.** Inside pipelines, use streaming tables for data that arrives once per row
(bronze, and the AUTO CDC targets of silver), materialized views for joins and aggregates over whole
tables (gold), and temporary views for intermediate steps. Use Unity Catalog views (and metric
views) for logic evaluated at read time that holds no data. Use a plain Delta table only when a
job, not a pipeline, has to write it.

## Decision tree

```mermaid
flowchart TD
    Q1{"Is it an intermediate step read only by datasets of the same pipeline?"}
    Q1 -->|yes| TV["Temporary view"]
    Q1 -->|no| Q2{"Can a Lakeflow pipeline own the result?"}
    Q2 -->|yes| Q3{"Does each input row arrive once: files, events, a change feed?"}
    Q3 -->|yes| ST["Streaming table"]
    Q3 -->|"no: joins, aggregates, full re-reads"| MV["Materialized view"]
    Q2 -->|"no: written by a job or other writers"| Q4{"Must the result be stored?"}
    Q4 -->|"no: computed when queried"| V["View or metric view"]
    Q4 -->|yes| T["Delta table written by a job"]
```

## Options compared

| Option | Use when | Avoid when | Status |
|---|---|---|---|
| **Streaming table** | bronze from files, events, APIs or Lakeflow Connect; AUTO CDC targets (SCD 1 and 2); each input row is processed once, in order of arrival | the query joins or aggregates whole tables whose rows change; the source rewrites rows in place without a change feed | GA |
| **Materialized view** | gold: dimensions, facts, aggregates; a federated source re-read in full; the result stays correct when any input changes, refreshed incrementally on serverless where the engine can | each row must be processed once in arrival order; sub-minute freshness; expectations on a view it reads, or `drop` expectations with `NOT NULL` columns (both force a full recompute) | GA; `REFRESH POLICY`, `INCREMENTAL STRICT` included, GA (no banner) |
| **View** (Unity Catalog `CREATE VIEW`; metric view `WITH METRICS`) | logic evaluated at read time over governed tables: governed measures (metric views), views over system tables, a "latest run" report | expensive queries that are read often (materialize them); a body that needs query parameters (a view cannot hold them) | GA; metric views GA (no banner) |
| **Temporary view** (inside a pipeline) | renaming, typing and filtering before AUTO CDC or a quarantine split; one input for several datasets without storing it | anything outside the pipeline must read it: it is not published | GA |
| **Delta table written by a job** | targets a pipeline cannot own (a `MERGE` from a job, tables other writers touch), windows rewritten by a backfill, control and audit tables (watermarks, backfill log, reconciliation results, reports) | data a pipeline could maintain: you then own checkpoints, ordering, idempotency and schema changes | GA |

## In this template

| Kind | Where |
|---|---|
| Streaming table | bronze with Auto Loader, `@dp.table` ([order_lines_csv.py](../../src/pipelines/s01_files_autoloader/transformations/order_lines_csv.py)); AUTO CDC targets with `dp.create_streaming_table` ([customers_scd.py](../../src/pipelines/s05_cdc_scd/transformations/customers_scd.py)) and `CREATE OR REFRESH STREAMING TABLE` ([outlets_scd.sql](../../src/pipelines/s05_cdc_scd/transformations/outlets_scd.sql)); silver and quarantine ([order_lines.py](../../src/pipelines/s06_silver/transformations/order_lines.py)); 5-minute windows (s04) |
| Materialized view | the s07 star schema: `@dp.materialized_view` ([fact_order_lines.py](../../src/pipelines/s07_gold/transformations/fact_order_lines.py)) and `CREATE OR REFRESH MATERIALIZED VIEW` ([agg_sales_daily.sql](../../src/pipelines/s07_gold/transformations/agg_sales_daily.sql)); the federated outlet master ([federated_outlets.sql](../../src/pipelines/s02_relational/transformations/federated_outlets.sql)) |
| Temporary view | `@dp.temporary_view` before AUTO CDC ([order_lines_typed.py](../../src/pipelines/s06_silver/transformations/order_lines_typed.py), `s05_customer_cdc_feed`, `s03_orders_parsed`, `s04_cooler_readings`); `CREATE TEMPORARY VIEW` in SQL (`s05_outlet_cdc_feed`) |
| View | metric view `sales_metrics` ([sales_metrics.yml](../../src/jobs/metric_views/sales_metrics.yml), created by [create_metric_views.py](../../src/jobs/create_metric_views.py)); system-table views and `v_dq_*` of [platform-observability](../../bundles/platform-observability/README.md); `v_reconciliation_latest` ([reconciliation](../../migration/reconciliation/README.md)) |
| Delta table written by a job | `s05_customers_merged` ([merge_upsert.py](../../src/jobs/merge_upsert.py)), `s09_sales_by_outlet_day` and its backfill log ([backfill_driver.py](../../src/jobs/backfill_driver.py)), `s02_order_lines_jdbc` and `jdbc_watermarks` ([jdbc_incremental_extract.py](../../src/jobs/jdbc_incremental_extract.py)), `table_maintenance_report` ([optimize_report.sql](../../src/jobs/sql/optimize_report.sql)) |

Every table is a managed Unity Catalog table with `CLUSTER BY AUTO`
([Table layout](table-layout.md)). Materialized views keep the default `REFRESH POLICY AUTO`; the
[s07 README](../../src/pipelines/s07_gold/README.md) explains why `INCREMENTAL STRICT` is
documented but not set.

**Alternatives not used here.** Views published from a pipeline (`CREATE VIEW` in pipeline SQL, GA
with no banner, Unity Catalog pipelines in the default publishing mode): no expectations and no
streaming reads. Streaming tables and materialized views created in Databricks SQL outside a
pipeline (GA): for SQL-only teams on a warehouse; this template keeps every dataset in a pipeline,
so one event log covers it.

## Costs and pitfalls

- Materialized views refresh incrementally only on serverless; classic compute recomputes them in
  full (design §6.1). Row tracking on the source (`delta.enableRowTracking`, set on
  `s06_order_lines`) lets the gold views refresh incrementally. Window functions without
  `PARTITION BY` force a full refresh ([s07](../../src/pipelines/s07_gold/README.md)).
- A streaming table reads each source row once: a correction upstream does not reach it unless it
  arrives as a new row (use AUTO CDC to apply it) or the table is fully refreshed.
- A full refresh of a bronze streaming table re-reads every landing file still in the volume
  ([s05](../../src/pipelines/s05_cdc_scd/README.md)).
- Expectation counts of a temporary view are reported once per dataset that reads it
  ([s04](../../src/pipelines/s04_streaming/README.md)).
- A view runs with its owner's privileges: the platform-observability views are owned by the run
  service principal, so readers need no access to `system.*`, but the owner does. Only prod grants
  system tables (`manage_shared_objects`): to its own run service principal and to the
  `system_table_readers` of its tfvars, which must list the test run service principal for the
  test views to work ([access model](../governance/access-model.md)).

## Related

- [Pipeline, job or dbt](orchestration.md), [Change data and SCD](change-data.md),
  [Table layout](table-layout.md)
- Patterns: [S1 files](../../src/pipelines/s01_files_autoloader/README.md),
  [S6 silver](../../src/pipelines/s06_silver/README.md),
  [S7 gold](../../src/pipelines/s07_gold/README.md)
- Official documentation:
  [materialized views and streaming tables](https://learn.microsoft.com/en-us/azure/databricks/sql/mv-st/),
  [views in pipelines](https://learn.microsoft.com/en-us/azure/databricks/ldp/developer/ldp-sql-ref-create-view),
  [refresh policy](https://learn.microsoft.com/en-us/azure/databricks/sql/language-manual/sql-ref-syntax-ddl-create-materialized-view-refresh-policy)

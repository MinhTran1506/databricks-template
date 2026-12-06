# Resource library

Copy-ready resource snippets for data-product bundles. Every file is one resource, commented with
*why* each setting is there. The folder is a bundle only so CI validates every snippet against the
current CLI schema (`bundle validate --strict` for dev, test and prod): **never deploy it**.

| Snippet | Use it for |
|---|---|
| `multi_task_dag.job.yml` | the default orchestration job: tasks, retries, timeouts, duration warning, notifications, parameters, queueing, schedule |
| `for_each.job.yml` | one task per item (region, table, backfill month) with bounded parallelism |
| `condition_and_run_job.job.yml` | branching on a parameter; reusing another job |
| `file_arrival.job.yml` | starting when files land in a landing volume |
| `table_update.job.yml` | starting when upstream Unity Catalog tables change |
| `sql_tasks.job.yml` | SQL file, dashboard refresh and alert evaluation in one job |
| `continuous_pipeline.job.yml` + `streaming.pipeline.yml` | always-on streaming (a continuous job wraps the pipeline) |
| `triggered.pipeline.yml` | the default ETL pipeline: serverless, Unity Catalog, glob sources, event log |
| `lakeflow_connect_gateway.pipeline.yml`, `lakeflow_connect_ingestion.pipeline.yml`, `lakeflow_connect.job.yml` | database ingestion with Lakeflow Connect (SQL Server shown) |
| `classic_fallback.job.yml` | the exception: classic job cluster under a Terraform policy, with the mandatory `classic_compute_reason` tag |
| `example.dashboard.yml` | an AI/BI dashboard kept as code |
| `example.alert.yml` | a SQL alert (alerts v2) with a notification destination |
| `managed_volume.volume.yml` | a product-owned managed volume with Unity Catalog grants |
| `databricks.yml` (`targets.dev.resources.schemas`) | personal dev schemas |

Working examples elsewhere in the repository, validated with their bundles:

| Example | Use it for |
|---|---|
| `bundles/reference/resources/dbt.job.yml` (+ `src/dbt`) | optional dbt task on serverless: generated profile, pinned adapter, table-update trigger |
| `bundles/reference/resources/s09_backfill.job.yml` | date-range backfill: plan, condition, for-each windows |
| `bundles/reference/resources/table_maintenance.job.yml` | SQL file task writing a report table (predictive optimization) |

Paths in the snippets are relative to `resources/`; `src/` holds tiny stub sources so validation is
real. When you copy a snippet, also copy the variables it uses from this bundle's `databricks.yml`.

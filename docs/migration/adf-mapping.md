# Azure Data Factory → Databricks

An ADF pipeline does two jobs at once: it moves data (Copy, data flows) and orchestrates
(triggers, control flow, dependencies). On Databricks they split. Data movement becomes ingestion
(Lakeflow Connect, Auto Loader, JDBC jobs) and Lakeflow Spark Declarative Pipelines (SDP) that
write Unity Catalog tables directly. Orchestration becomes a Lakeflow job: a DAG of tasks with
triggers, parameters, retries and notifications.

Convert pipelines by pattern, not activity by activity: the
[ADF examples](../../migration/adf/README.md) show each common pattern next to its reference
implementation. The inventory script (`migration/adf/scripts/adf_inventory.py`) suggests a target
per pipeline with the wording of the tables below. The order of the work is in
[phased-approach.md](phased-approach.md).

## Activities

| ADF activity | Databricks equivalent | Notes | Example |
|---|---|---|---|
| `Copy` | by source: Lakeflow Connect, Auto Loader (s01), JDBC watermark job (s02), rest_api data source (s03) | Databases (SQL Server): Lakeflow Connect where it supports the source, else the JDBC watermark job. Files: Auto Loader. SaaS/REST: a Lakeflow Connect connector, else the REST data source. A copy into staging followed by a load step becomes one ingestion step that writes bronze. | [`pl_sqlserver_incremental`, `pl_landing_files`](../../migration/adf/README.md#examples) |
| `ExecuteDataFlow` | SDP pipeline (s06) | Derived columns and filters become `SELECT` expressions, window and aggregate transformations become window functions (`QUALIFY`) and `GROUP BY`, alter row becomes `AUTO CDC` or `MERGE`, sinks become streaming tables and materialized views, assertions become expectations. | [`pl_clean_orders`](../../migration/adf/examples/factory/pipeline/pl_clean_orders.json) → [s06](../../src/pipelines/s06_silver) |
| `ExecuteWranglingDataflow` | SDP pipeline or SQL (Power Query has no equivalent) | Rewrite the Power Query steps by hand. | — |
| `ExecutePipeline` | run_job task | Or merge the child's tasks into the parent job when nothing else calls it. `wait on completion = false` has no equivalent: start the job from a trigger instead. | [`pl_daily_orchestration`](../../migration/adf/examples/factory/pipeline/pl_daily_orchestration.json) |
| `ForEach` | metadata-driven pipeline (s08) or for_each task | Ingestion of many tables: one pipeline driven by YAML configuration (s08). Other work: a `for_each` task over a JSON list (job parameter, task value or SQL task rows); `batchCount` → `concurrency`. | [`pl_metadata_driven_copy`](../../migration/adf/examples/factory/pipeline/pl_metadata_driven_copy.json) → [s08](../../bundles/reference/resources/s08_metadata.pipeline.yml), [for_each](../../bundles/_shared/resource-library/resources/for_each.job.yml) |
| `IfCondition` | condition task | `condition_task` compares two values (job parameters, task values); downstream tasks depend on its `true` or `false` outcome. | [condition + run_job](../../bundles/_shared/resource-library/resources/condition_and_run_job.job.yml) |
| `Switch` | chained condition tasks | One condition task per case, each depending on the `false` outcome of the one before; a case's tasks depend on its `true` outcome, the default case's on the last `false`. | — |
| `Until` | loop inside a Python task (jobs have no loop) | Poll with a bounded number of attempts and a timeout; often a file arrival or table update trigger removes the need. | — |
| `Wait` | not needed: triggers and task dependencies do the waiting | | — |
| `Lookup` | SQL or Python task that sets task values | A SQL task's rows feed a `for_each` task (`{{tasks.<task>.output.rows}}`, at most 1,000 rows and 48 KB); a Python task sets values with `dbutils.jobs.taskValues.set` for `{{tasks.<task>.values.<key>}}`. Often the lookup disappears: a watermark lookup is the JDBC job's watermark store, a control table lookup is the s08 configuration. | [`pl_daily_orchestration`](../../migration/adf/examples/factory/pipeline/pl_daily_orchestration.json) |
| `GetMetadata` | Python task (volume listing) or file arrival trigger | | — |
| `Validation` | file arrival trigger | | [s01 file arrival](../../bundles/reference/resources/s01_file_arrival.job.yml) |
| `SetVariable` | task values | Within one task, a variable of the task's code. | — |
| `AppendVariable` | task values (JSON list) | | — |
| `Filter` | for_each input built by a Python task | | — |
| `Delete` | Python task (volume file operations) or a retention job | Files in landing volumes: lifecycle rules on the storage account are cheaper. | — |
| `Fail` | raise_error() in SQL, an exception in Python | In a SQL script, `SIGNAL` with the message. | [07_loop_over_tables](../../migration/synapse/examples/07_loop_over_tables/databricks.sql) |
| `SqlServerStoredProcedure` | SQL file task (procedure converted to a SQL script) | Convert the procedure ([synapse-mapping.md](synapse-mapping.md)); a watermark procedure is replaced by the JDBC job's watermark store. | [05_stored_procedure](../../migration/synapse/examples/05_stored_procedure/databricks.sql) |
| `Script` | SQL file task | SQL file tasks take named parameters (`:catalog`). | [`pl_sales_backfill`](../../migration/adf/examples/factory/pipeline/pl_sales_backfill.json) → [s09](../../bundles/reference/resources/s09_backfill.job.yml) |
| `Web` | Python task (HTTP call) or a job notification webhook | Failure and success alerts are job notifications (email, or a notification destination: Teams, Slack, webhook); calls to other APIs are a Python task. | [`pl_daily_orchestration`](../../migration/adf/examples/factory/pipeline/pl_daily_orchestration.json) |
| `WebHook` | Python task with a callback, or a job started through the Jobs API | | — |
| `AzureFunctionActivity` | Python task (port the function or call it over HTTP) | | — |
| `Custom` | Python wheel task | Port the Batch code to a wheel; classic compute only when serverless cannot run it. | — |
| `DatabricksNotebook` | notebook task in the job (the orchestration moves into the job) | | — |
| `DatabricksSparkPython` | Python script task | | — |
| `DatabricksSparkJar` | JAR task | | — |
| `DatabricksJob` | hybrid phase: ADF runs the Databricks job; retire the ADF pipeline at cutover | The Databricks Job activity runs an existing job by ID with job parameters; the job runs on serverless, as the jobs of this repository do. | [`pl_hybrid_run_databricks_job`](../../migration/adf/examples/factory/pipeline/pl_hybrid_run_databricks_job.json) |
| `ExecuteSSISPackage` | rewrite as a pipeline or job (Lakebridge Analyzer reads SSIS) | | — |

Activities the inventory does not know are reported as `review manually`.

## Triggers

| ADF trigger | Databricks equivalent | Notes |
|---|---|---|
| `ScheduleTrigger` | job schedule (quartz cron, time zone) | One schedule per job: a trigger starting several pipelines becomes one job with several tasks, or one schedule per job. |
| `TumblingWindowTrigger` | backfill job (s09) per window | Windows, dependencies and reruns of a window: the [backfill job](../../bundles/reference/resources/s09_backfill.job.yml) plans the windows and replaces each one idempotently. |
| `BlobEventsTrigger` | file arrival trigger | On a Unity Catalog volume or external location path. |
| `CustomEventsTrigger` | table update or file arrival trigger, or Jobs API run-now | A table update trigger starts a job when Unity Catalog tables change. Other events: an Event Grid subscriber calls the Jobs API `run-now`. |

## Everything else

| ADF | Databricks | Notes |
|---|---|---|
| Pipeline parameters | job parameters | Passed to every task; referenced as `{{job.parameters.<name>}}`. |
| Global parameters | bundle variables | Per environment in the bundle targets, not in the code. |
| System variables (`@pipeline().RunId`, trigger time) | dynamic value references | `{{job.run_id}}`, `{{job.parameters.<name>}}`, task values; see the Databricks "Dynamic value references" page. |
| Expressions (`@concat`, `@formatDateTime`) | SQL or Python in the task | |
| Datasets | Unity Catalog tables and volumes | No separate object: tasks and pipelines name tables (`catalog.schema.table`) and volume paths. |
| Linked services | Unity Catalog connections, external locations, service credentials | Terraform layer 30 (`connections`, `foreign_catalogs`, `additional_external_locations`, `service_credentials`). Secrets stay in Key Vault, read through the `keyvault` secret scope; never in code or parameters. |
| Azure integration runtime | serverless compute | |
| Self-hosted integration runtime | Lakeflow Connect gateway or classic compute in the workspace's network | Lakeflow Connect's database gateway runs on classic compute and reaches on-premises sources over ExpressRoute or VPN; so can a JDBC job on classic compute. Serverless reaches Azure resources through private endpoints (network connectivity configurations). |
| SSIS integration runtime | — | Packages are rewritten. |
| Concurrency, retries, timeouts | `max_concurrent_runs`, `queue`, task `max_retries`, `timeout_seconds` | Health rules alert on long runs. |
| Monitoring (ADF monitor, Azure Monitor alerts) | job runs, `system.lakeflow` tables, the `platform-observability` bundle | Failure notifications per job; cost and failure dashboards and alerts across jobs. |
| Git integration, ARM templates, `adf_publish` | Git folders, Declarative Automation Bundles, CI deploys | `databricks bundle validate` / `deploy` per environment ([bundles/README.md](../../bundles/README.md)). |
| Data flow debug | notebooks, pipeline development mode | |

## The hybrid phase

While waves migrate, ADF can keep its triggers and run migrated jobs through the Databricks Job
activity, authenticating with the factory's managed identity. It is a bridge, not a target: when
a wave cuts over, the job gets its own schedule or trigger and the ADF pipeline and trigger are
deleted ([migration/adf/README.md](../../migration/adf/README.md#4-the-hybrid-phase),
[phased-approach.md](phased-approach.md#the-hybrid-phase)).

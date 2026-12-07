# Azure Data Factory → Lakeflow Jobs and pipelines

Tools and worked examples for moving ADF pipelines to Lakeflow Jobs, Lakeflow Spark Declarative
Pipelines and Lakeflow Connect. The activity-by-activity mapping (triggers, parameters, linked
services, integration runtimes, monitoring, CI/CD) is in
[docs/migration/adf-mapping.md](../../docs/migration/adf-mapping.md); the order of the work, with
the hybrid phase, in [docs/migration/phased-approach.md](../../docs/migration/phased-approach.md).

## 1. Export the factory

The inventory script reads the factory as JSON, so it needs no access to Azure. Use either:

- the **Git folder** of the factory's collaboration branch (`pipeline/`, `dataset/`,
  `linkedService/`, `trigger/`, `dataflow/`, `integrationRuntime/`; folder names are matched
  without case), or
- an **ARM export**: `ARMTemplateForFactory.json` from *Manage → ARM template → Export ARM
  template*, from the publish branch (`adf_publish`), or built with
  `npm run build export <rootFolder> <factoryId>` (package `@microsoft/azure-data-factory-utilities`).

## 2. Inventory

```bash
python migration/adf/scripts/adf_inventory.py <factory folder | ARMTemplateForFactory.json> --output adf_pipelines.csv
```

One row per pipeline in the columns of [inventory/adf_pipelines.csv](../inventory/adf_pipelines.csv)
(described in [inventory/README.md](../inventory/README.md)): activities including those nested in
ForEach, If Condition, Switch and Until, datasets, linked services, integration runtimes (a
self-hosted runtime marks an on-premises source), triggers and schedule (or the pipelines that call
it), a complexity class and a suggested Databricks target. The script uses the Python standard
library only. Lakebridge Analyzer also reads ADF ([lakebridge/README.md](../lakebridge/README.md))
and reports complexity per pipeline; use both.

## 3. Convert by pattern, not activity by activity

Most ADF pipelines are one of a few patterns, and each pattern has an equivalent in this
repository that is already validated and tested. Convert the pattern, then delete the ADF objects
it replaces: an ADF Copy into a staging folder followed by a Synapse load becomes one ingestion
pipeline that writes bronze directly.

## 4. The hybrid phase

While waves migrate, ADF can keep its triggers and run migrated Databricks jobs with the
**Databricks Job activity** (`"type": "DatabricksJob"`, `typeProperties.jobId` and
`jobParameters`; the job runs on serverless; the linked service authenticates with the factory's
managed identity, `authentication: "MSI"` + `workspaceResourceId`). The example
`pl_hybrid_run_databricks_job` does this. Retire it at the wave's cutover: give the job its own
schedule or trigger and delete the ADF pipeline and trigger. Every deployment target has its own
job, so the job ID differs per environment: set it in the factory's CI/CD (an ARM template
parameter override or a global parameter per environment) instead of editing the pipeline by hand.
The example leaves it as `<<FILL_ME>>`.

## Examples

[examples/factory](examples/factory) is an ADF Git folder with one pipeline per pattern (generic
FMCG names, `<<FILL_ME>>` for environment values). Its Databricks equivalents are the reference
implementations, not copies:

| ADF pipeline | What it does | Databricks equivalent |
|---|---|---|
| `pl_sqlserver_incremental` | Lookup the old watermark, Copy changed rows from the ERP (SQL Server, self-hosted IR), stored procedure writes the new watermark | Lakeflow Connect: template option `ingestion_pattern=lakeflow-connect` ([gateway](../../bundles/_shared/resource-library/resources/lakeflow_connect_gateway.pipeline.yml), [ingestion](../../bundles/_shared/resource-library/resources/lakeflow_connect_ingestion.pipeline.yml), [job](../../bundles/_shared/resource-library/resources/lakeflow_connect.job.yml)); where it does not apply, the JDBC watermark job [s02_jdbc_extract.job.yml](../../bundles/reference-sources/resources/s02_jdbc_extract.job.yml) ([script](../../src/jobs/jdbc_incremental_extract.py)) |
| `pl_landing_files` + `tr_landing_files` (storage event) | On each new outlet CSV file, copy the landing folder to staging as Parquet (the whole folder: ADF keeps no checkpoint) | Auto Loader pipeline [s01_files.pipeline.yml](../../bundles/reference/resources/s01_files.pipeline.yml) started by a file arrival trigger, [s01_file_arrival.job.yml](../../bundles/reference/resources/s01_file_arrival.job.yml) |
| `pl_metadata_driven_copy` → `pl_copy_one_table` | Lookup the control table, ForEach table run a child pipeline that copies it | Metadata-driven pipeline [s08_metadata.pipeline.yml](../../bundles/reference/resources/s08_metadata.pipeline.yml), one YAML file per source in [src/config/sources](../../src/config/sources); for work that is not ingestion, a [for_each task](../../bundles/_shared/resource-library/resources/for_each.job.yml) |
| `pl_clean_orders` (`df_clean_orders`) | Mapping data flow: type the raw orders, keep the latest version per order | SDP pipeline [s06_silver.pipeline.yml](../../bundles/reference/resources/s06_silver.pipeline.yml) ([code](../../src/pipelines/s06_silver)) |
| `pl_daily_orchestration` + `tr_daily_0600` (schedule) | Execute two pipelines, Lookup a row count, If Condition → Web alert, Web alert when any step fails (failure or skip of the last step) | Multi-task job [reference_e2e.job.yml](../../bundles/reference/resources/reference_e2e.job.yml) (schedule, dependencies, notifications); a [condition task + run_job](../../bundles/_shared/resource-library/resources/condition_and_run_job.job.yml) for the If Condition; failure mails are job notifications |
| `pl_sales_backfill` + `tr_sales_tumbling` (tumbling window) | Rebuild the daily summary of one window with a Synapse script | Backfill job [s09_backfill.job.yml](../../bundles/reference/resources/s09_backfill.job.yml) ([driver](../../src/jobs/backfill_driver.py)): plans the windows, then a for_each task replaces each one |
| `pl_hybrid_run_databricks_job` + `tr_hybrid_0630` | ADF keeps the schedule and runs a migrated job (Databricks Job activity) | The job itself (here `reference_e2e`); retired at cutover |

The inventory of this factory is a unit test
([tests/unit/test_adf_inventory.py](../../tests/unit/test_adf_inventory.py)): its suggested target
for each pipeline is the equivalent above.

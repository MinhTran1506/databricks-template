# Pipeline, job or dbt

**Question.** Where does the logic of a data flow live: in a Lakeflow Spark Declarative Pipeline, in
the tasks of a Lakeflow Job, or in dbt models? Jobs also start the other two, so the question is
where the transformation is written, not what schedules it.

**Recommendation.** Write ingestion and transformation (bronze, silver, gold) as serverless Lakeflow
Spark Declarative Pipelines, and start every pipeline from a Lakeflow Job that holds the trigger,
retries and notifications. Use imperative job tasks only for what a pipeline cannot express: JDBC
watermark extraction, an idempotent `MERGE` into a table no pipeline owns, backfill orchestration,
reconciliation and external side effects (design §6.1). dbt is optional: keep existing dbt models
for the reporting layer, on top of the gold tables.

## Decision tree

```mermaid
flowchart TD
    Q1{"Does the step build tables from sources: ingest, cleanse, join, aggregate?"}
    Q1 -->|"no: control flow, side effects, reports"| JOB["Job tasks: Python, SQL file, for_each, condition, run_job"]
    Q1 -->|yes| Q2{"Can one pipeline own the target table, with no other writers?"}
    Q2 -->|no| MERGE["Job task with an idempotent MERGE"]
    Q2 -->|yes| Q3{"Is it an existing dbt model that a team keeps maintaining?"}
    Q3 -->|yes| DBT["dbt task in a job, reading gold"]
    Q3 -->|no| PIPE["Lakeflow pipeline, started by a job"]
```

## Options compared

| Option | Use when | Avoid when | Status |
|---|---|---|---|
| **Lakeflow Spark Declarative Pipeline** (recommended) | tables built from sources: Auto Loader into bronze streaming tables, AUTO CDC in silver, materialized views in gold; you want incremental processing, expectations, lineage and an event log without writing checkpoints or ordering | the target table has other writers (AUTO CDC targets can only be written by their pipeline); the step is control flow or calls an external system; logic loops over metadata decided at run time | GA |
| **Lakeflow Job tasks** (Python script, SQL file, `for_each`, `condition`, `run_job`) | orchestration of pipelines and tasks; JDBC watermark extraction; `MERGE` into a job-owned table; date-range backfills; reconciliation; maintenance reports; API calls and other side effects | re-implementing what a pipeline does: hand-written checkpoints, incremental state and dependency order between tables | GA |
| **dbt** (dbt Core in a `dbt_task`, optional) | a team already maintains dbt models, often the reporting layer of a Synapse migration, and keeps them on the gold tables | new ingestion and silver logic: dbt models run as batch SQL on a warehouse, without streaming tables, AUTO CDC or pipeline expectations | GA (`dbt_task`); dbt platform task [PUBLIC PREVIEW] |

## In this template

**Pipelines.** Every reference scenario is a serverless, triggered pipeline:
[s01 files](../../bundles/reference/resources/s01_files.pipeline.yml),
[s05 CDC](../../bundles/reference/resources/s05_cdc.pipeline.yml),
[s06 silver](../../bundles/reference/resources/s06_silver.pipeline.yml),
[s07 gold](../../bundles/reference/resources/s07_gold.pipeline.yml),
[s08 metadata-driven](../../bundles/reference/resources/s08_metadata.pipeline.yml), and in
`bundles/reference-sources` the
[Federation](../../bundles/reference-sources/resources/s02_relational.pipeline.yml),
[REST](../../bundles/reference-sources/resources/s03_api.pipeline.yml) and
[Event Hubs](../../bundles/reference-sources/resources/s04_streaming.pipeline.yml) pipelines. The
code follows the editor layout (`transformations/`, `utilities/`) and keeps business logic in pure
functions that unit tests import ([s06 silver](../../src/pipelines/s06_silver/README.md)).

**Jobs.**

- [reference_e2e](../../bundles/reference/resources/reference_e2e.job.yml) orchestrates the
  scenarios in dependency order: seed, the pipelines (`pipeline_task`), the metric views
  (`spark_python_task`) and the MERGE and backfill jobs (`run_job_task`).
- [s01_file_arrival](../../bundles/reference/resources/s01_file_arrival.job.yml) starts the s01
  pipeline when files land: a job that holds nothing but a trigger and a pipeline task.
- Imperative jobs, each for a reason a pipeline cannot cover:
  [MERGE into a job-owned table](../../bundles/reference/resources/s05_merge.job.yml)
  ([merge_upsert.py](../../src/jobs/merge_upsert.py)),
  [JDBC watermark extract](../../bundles/reference-sources/resources/s02_jdbc_extract.job.yml)
  ([jdbc_incremental_extract.py](../../src/jobs/jdbc_incremental_extract.py)),
  [date-range backfill](../../bundles/reference/resources/s09_backfill.job.yml) (`condition_task` +
  `for_each_task`),
  [maintenance report](../../bundles/reference/resources/table_maintenance.job.yml) (SQL file
  task), the [reconciliation jobs](../../migration/reconciliation/README.md) and the data
  quality collector of [platform-observability](../../bundles/platform-observability/README.md).
- The [resource library](../../bundles/_shared/resource-library/README.md) has the default
  orchestration job (`multi_task_dag.job.yml`: retries, timeouts, duration warning, queueing,
  parameters) and the `for_each`, condition and `run_job` snippets.

**dbt (optional).** [dbt.job.yml](../../bundles/reference/resources/dbt.job.yml) runs the project in
`src/dbt` with a `dbt_task` (`dbt build`) on the `<env>-etl` warehouse, started by a table update
trigger on the gold tables. Delete the job, `src/dbt` and `tests/contract/test_dbt_project.py` if no
team uses dbt. Products get the same shape with the template's `include_dbt` answer.

**Data products.** The [data product template](../../templates/data-product/README.md) generates one
pipeline (bronze, silver, gold) and one job that starts it; `bundles/sales/orders` is a generated
example.

## Costs and pitfalls

- A pipeline started by a job runs in the job's serverless performance mode; a manual start runs
  performance optimized. See [Compute](compute.md).
- Do not chain pipelines by aligning schedules in time: put them in one job with `depends_on`
  (`reference_e2e`) or start the downstream job with a table update trigger (`dbt.job.yml`). See
  [Triggers](triggers.md).
- Expectations belong on streaming tables, where the rows a `drop` rule rejects reach the
  quarantine. A materialized view with expectations still refreshes incrementally, except when it
  reads a view that has expectations, or has a `drop` expectation and `NOT NULL` columns
  ([s06](../../src/pipelines/s06_silver/README.md)).
- Notebooks only where interactivity matters (the migration reconciliation report); scheduled work
  runs Python files and SQL files that the linters and tests cover.

## Related

- [Dataset types](dataset-types.md), [Change data and SCD](change-data.md),
  [Metadata-driven or per source](metadata-driven.md)
- Patterns: [S5 CDC and SCD](../../src/pipelines/s05_cdc_scd/README.md),
  [S9 backfill](../patterns/s09-backfill.md)
- Official documentation:
  [dbt task](https://learn.microsoft.com/en-us/azure/databricks/jobs/tasks/dbt),
  [pipeline mode](https://learn.microsoft.com/en-us/azure/databricks/ldp/concepts/pipeline-mode)

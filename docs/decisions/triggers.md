# Triggers

**Question.** Does a pipeline run triggered (process what has arrived, then stop) or continuously;
and what starts a job: a schedule, files arriving, upstream tables changing, or another job?

**Recommendation.** Triggered pipelines, started by a job. Start the job by the event that makes new
work: a file arrival trigger for landing folders, a table update trigger for downstream products, a
schedule for sources that must be polled (databases, APIs, Lakeflow Connect ingestion). Continuous
only where latency in seconds is worth always-on compute, and then as a continuous job that runs the
pipeline, not the pipeline's own continuous mode.

## Decision tree

```mermaid
flowchart TD
    Q1{"Must new data be processed within seconds, all day?"}
    Q1 -->|yes| CONT["Continuous job running a triggered pipeline"]
    Q1 -->|no| Q2{"What signals new work?"}
    Q2 -->|"files land in a volume"| FA["File arrival trigger"]
    Q2 -->|"upstream Unity Catalog tables change"| TU["Table update trigger"]
    Q2 -->|"nothing: the source must be polled, or a time of day"| SCH["Schedule (cron)"]
    Q2 -->|"another job, CI or an engineer"| NONE["No trigger: run_job_task or bundle run"]
```

## Options compared

| Option | Use when | Avoid when | Status |
|---|---|---|---|
| **Triggered pipeline** (default) | almost every pipeline: each update processes what arrived since the last one and stops, so compute runs only while there is work | latency in seconds is required all day | GA |
| **Continuous job** running the pipeline | streaming with latency in seconds (an Event Hubs feed that drives alerts); restarts, notifications and the job's performance mode come with the job | data that is read a few times a day: always-on compute for nothing | GA (no banner) |
| Pipeline `continuous: true` | Lakeflow Connect ingestion gateways, which must run continuously | new pipelines: Databricks recommends a continuous job instead, and the built-in mode always runs performance optimized | GA; discouraged for new pipelines (not removed) |
| **File arrival trigger** | files land in a volume folder: run when they arrive instead of polling | sources that are not files in a Unity Catalog volume or external location | GA (no banner) |
| **Table update trigger** | a downstream job (another product, dbt, a report) runs when its upstream tables change, without aligning schedules | the upstream changes constantly and the downstream needs no such freshness (a schedule is cheaper) | GA (no banner) |
| **Schedule** (`quartz_cron_expression`) | polled sources (JDBC, REST, Lakeflow Connect ingestion), daily reports, maintenance | an event exists that says when there is work | GA |
| **No trigger** | jobs started by other jobs (`run_job_task`), by CI or by an engineer (end-to-end runs, backfills, resets) | production loads that nobody would start | GA |
| `triggers:` list form in bundles | — (not used) | the template uses the single `trigger:` and `schedule:` fields | [BETA] |

## In this template

| Trigger | Where |
|---|---|
| Triggered pipelines | every pipeline in `bundles/reference` and `bundles/reference-sources`; the [s04 Event Hubs pipeline](../../bundles/reference-sources/resources/s04_streaming.pipeline.yml) too, so each update reads what the Event Hub received since the last one |
| Continuous | [continuous_pipeline.job.yml](../../bundles/_shared/resource-library/resources/continuous_pipeline.job.yml) + [streaming.pipeline.yml](../../bundles/_shared/resource-library/resources/streaming.pipeline.yml) in the resource library: a continuous job (`task_retry_mode: ON_FAILURE`) around a pipeline without `continuous`. The [gateway snippet](../../bundles/_shared/resource-library/resources/lakeflow_connect_gateway.pipeline.yml) is the one place `continuous: true` is set |
| File arrival | [s01_file_arrival](../../bundles/reference/resources/s01_file_arrival.job.yml) (batches bursts: `min_time_between_triggers_seconds: 300`, `wait_after_last_change_seconds: 120`); the template's job for `autoloader` and `metadata-driven` ([bundles/sales/orders](../../bundles/sales/orders/README.md)) |
| Table update | [dbt.job.yml](../../bundles/reference/resources/dbt.job.yml) on three gold tables (`ANY_UPDATED`, waits for the pipeline update to finish); [table_update.job.yml](../../bundles/_shared/resource-library/resources/table_update.job.yml) snippet; the template's dbt job |
| Schedule | [JDBC extract](../../bundles/reference-sources/resources/s02_jdbc_extract.job.yml) (hourly), [table maintenance](../../bundles/reference/resources/table_maintenance.job.yml) (daily), [Lakeflow Connect schedule](../../bundles/_shared/resource-library/resources/lakeflow_connect.job.yml) (every 30 minutes); the template's job for `jdbc`, `rest`, `lakeflow-connect` and `none` ([template](../../templates/data-product/README.md)) |
| No trigger | [reference_e2e](../../bundles/reference/resources/reference_e2e.job.yml) (CI or an engineer), which starts the MERGE and backfill jobs with `run_job_task` |

**Pause per environment.** Schedules and triggers are paused outside prod by the target presets in
[targets.yml](../../bundles/_shared/targets.yml): development mode pauses them in dev, test sets
`trigger_pause_status: PAUSED`, prod `UNPAUSED`. In dev and test, start runs with
`databricks bundle run`. The same preset deploys the gateway with `continuous` off in dev and test.

**File events.** Terraform layer 30 enables file events on the landing external location
([main.tf](../../infra/layers/30-databricks-workspace/main.tf), `enable_file_events = true`), so
file arrival triggers and Auto Loader's managed file events scale to large folders.

## Costs and pitfalls

- **No overlapping updates.** Jobs that start pipelines set `max_concurrent_runs: 1` and
  `queue.enabled: true`: a trigger that fires during a run queues the next run instead of skipping
  it.
- **Late windows in triggered streaming.** A window aggregate is written once the watermark has
  passed it, so in triggered mode the newest windows appear in a later update
  ([s04](../../src/pipelines/s04_streaming/README.md)).
- **Performance mode.** A continuous job can run in `STANDARD` mode; the pipeline's built-in
  continuous mode cannot. Jobs started by file arrival or table update triggers to process data
  promptly may be worth `PERFORMANCE_OPTIMIZED` ([Compute](compute.md)).
- **Lakeflow Connect.** Ingestion pipelines cannot run continuously; the gateway captures changes
  between their scheduled runs, so the schedule sets the freshness of bronze.
- **Time zones.** Schedules use the `timezone` variable (default UTC, `<<FILL_ME>>`).
- **Trailing slash.** A file arrival `url` is a volume folder and ends with `/`.

## Related

- [Pipeline, job or dbt](orchestration.md), [Compute](compute.md), [Ingestion](ingestion.md)
- [Resource library](../../bundles/_shared/resource-library/README.md)
- Official documentation:
  [pipeline mode](https://learn.microsoft.com/en-us/azure/databricks/ldp/concepts/pipeline-mode),
  [continuous jobs](https://learn.microsoft.com/en-us/azure/databricks/jobs/continuous),
  [file arrival triggers](https://learn.microsoft.com/en-us/azure/databricks/jobs/file-arrival-triggers),
  [table update triggers](https://learn.microsoft.com/en-us/azure/databricks/jobs/trigger-table-update)

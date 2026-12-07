# platform-observability

Platform-wide cost and reliability monitoring from Unity Catalog **system tables**, owned by the
platform team. It deploys:

| Resource | What it does |
|---|---|
| job `observability_views` | creates the system-table views below in `<env>_platform.observability` (daily; after changing a view, run it with `databricks bundle run observability_views`) |
| job `dq_collector` | hourly: collects the expectation results of every published pipeline event log into `dq_expectation_results`, then creates the `v_dq_*` views (see [Data quality](#data-quality)) |
| dashboard `platform_overview` | **Cost** page: trend by Databricks product, cost by domain and environment, untagged cost. **Reliability** page: job failures, pipeline updates, SQL warehouse queueing. **Data quality** page: expectation failures per day by domain (a record failing two expectations counts twice), expectations failing now. Global environment and domain filters |
| alert `job_failures` | failed / errored / timed-out job runs in the last 24 hours (hourly) |
| alert `untagged_cost` | yesterday's cost without `cost_center` / `domain` / `product` tags above `untagged_cost_threshold` |
| alert `daily_cost` | yesterday's total cost above `daily_cost_threshold` |

| View | Grain | Source |
|---|---|---|
| `v_cost_daily` | day × workspace × SKU × product × workload × cost tags; usage and list-price cost (USD) | `system.billing.usage`, `system.billing.list_prices`, `system.lakeflow.jobs`, `system.lakeflow.pipelines` |
| `v_untagged_cost` | same, only usage missing a mandatory tag, with the missing tag names | same |
| `v_job_runs` | one row per job run, outcome of the last attempt, duration, job tags (90 days) | `system.lakeflow.job_run_timeline`, `system.lakeflow.jobs` |
| `v_job_failures` | failed runs with failed task keys (30 days) | + `system.lakeflow.job_task_run_timeline` |
| `v_pipeline_updates` | one row per pipeline update, outcome, duration, pipeline tags (90 days) | `system.lakeflow.pipeline_update_timeline`, `system.lakeflow.pipelines` |
| `v_warehouse_query_stats` | day × SQL warehouse: queries, failures, p50/p95 latency, queueing, bytes read (90 days) | `system.query.history`, `system.compute.warehouses` |
| `v_dq_update_results` | pipeline update × dataset × expectation: passed and failed records, failure rate, pipeline tags (90 days) | `dq_expectation_results`, `system.lakeflow.pipelines` |
| `v_dq_failing_expectations` | expectations with failed records in the latest update (with records) of each pipeline and dataset | `v_dq_update_results` |

## Data quality

Every pipeline publishes its event log to its domain's ops schema (`event_log` in the bundle; the
conformance check requires it). The `dq_collector` job (`src/jobs/dq_collector.py`, shared library
`dataplatform.quality.event_log`):

1. finds the event logs in `system.information_schema.tables`: tables named `*_event_log` in the
   `ops` schemas (and personal dev schemas `*_ops`) of this environment's catalogs (`<env>_*`);
2. reads each one's `flow_progress` events added since its watermark (`dq_collector_watermarks`),
   re-reading 60 minutes before it so late events are not missed;
3. inserts the expectation results with an insert-only MERGE on event log, event id, dataset and
   expectation, so a re-read or repeated run never counts an event twice, then moves the watermark;
4. (re)creates `v_dq_update_results` and `v_dq_failing_expectations`.

One event log that cannot be read does not stop the others: the job collects the rest, creates the
views and then fails, naming it. Counted are **drop** and **warn** expectations; a **fail**
expectation stops the update at its first failing record, so it shows as a failed pipeline update
on the Reliability page instead. Data quality *monitoring* of tables (`system.data_quality_monitoring`,
anomaly detection) is a separate, table-level feature; this page covers the pipelines' own rules.

## How access works

- System tables are readable only by the identities in layer 30 `system_table_readers` of the
  managing environment (prod), plus prod's run service principal, added automatically. That list
  also holds the test run service principal and, for dev, the engineers' group: system-table grants
  are made from prod only.
- The views are created by the job, so in test and prod they are **owned by the run service principal**.
- A view runs with its owner's privileges on the tables it reads. Dashboard viewers therefore need
  `SELECT` on the views only, never on `system.*`.
- Grant the views to readers with Terraform: `grants` on the `observability` entry of the platform
  domain's `extra_schemas` (layer 30). Without it, only the platform engineers group reads them.
- The dashboard uses `embed_credentials: false`: every viewer queries with their own permissions.
- In dev, the views are created by and owned by the developer, so developing this bundle needs
  system-table access (add the platform engineers' group to `system_table_readers` in the prod
  tfvars).

## Things to know

- **Scope:** `system.billing` is global (every workspace of the account, all regions);
  `system.lakeflow` and `system.query` hold the workspaces in the same region as the querying
  workspace. Each environment's deployment shows the same data; filter on `environment` (tag) or
  `workspace_id`. Use the prod deployment day to day.
- **List price, not your price:** cost is `usage_quantity × list price` in USD. It is right for
  trends, shares and alerts, not for invoice reconciliation (use the Azure cost export for that).
- **Latency:** billing records arrive within about 12 hours, lakeflow and query records within about
  1 hour. The cost alerts therefore check *yesterday*, at 14:00 in `timezone`.
- **Cost tags** come from the usage record first: cluster tags (Terraform cluster policies) on
  classic compute, warehouse tags (Terraform), and the usage policy's tags on serverless usage
  ([PUBLIC PREVIEW]). Serverless usage does not carry the job's or the pipeline's own tags, so
  `v_cost_daily` and `v_untagged_cost` fall back to the latest tags of the job (`job_id`) and then
  of the pipeline (`dlt_pipeline_id`) in `system.lakeflow`: the mandatory bundle tags
  (`_shared/targets.yml`). `system.lakeflow` holds this region's workspaces only, so usage of
  another region keeps the usage record's tags. `v_untagged_cost` shows what is left.
- **Statement text** of SQL queries is deliberately not exposed (it can contain personal data).
- **Views and names:** a view body cannot contain query parameters. The system-table views are
  self-contained (they read `system.*` only). The `v_dq_*` views read this schema's tables by
  unqualified name after `USE CATALOG` / `USE SCHEMA`: a view resolves such names against the
  catalog and schema in use when it is created, not against the reader's.
- **Reading every domain's event logs:** the jobs run as the environment's run service principal,
  which holds `SELECT` on every domain catalog (layer 30). In dev, `dq_collector` runs as the
  developer and collects the event logs the developer can read.

## Values to fill in

| Variable | Where | Value |
|---|---|---|
| `cost_center` | `databricks.yml` | platform team cost center |
| `alert_destination_id` | `databricks.yml` | notification destination ID (Settings > Notifications > Notification destinations) |
| `daily_cost_threshold` | `databricks.yml` | daily budget line in USD (list price) |
| `untagged_cost_threshold` | `databricks.yml` | tolerated untagged cost per day in USD |
| `notification_emails` | `databricks.yml` (optional) | e-mail list for job failures of this bundle |

## Deploy and run

```bash
cd bundles/platform-observability
databricks bundle validate --strict -t dev
databricks bundle deploy -t dev
databricks bundle run observability_views -t dev     # creates the views in dev_platform.dev_<user>_observability
databricks bundle run dq_collector -t dev            # collects DQ results, creates the v_dq_* views
```

Test and prod are deployed by CI. Alerts are paused in dev and test (`alert_pause_status`) and run
in prod.

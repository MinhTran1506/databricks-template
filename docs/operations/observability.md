# Observability

The platform is watched from Unity Catalog **system tables** and the pipelines' own **event logs**,
not from agents or exported logs. The [platform-observability](../../bundles/platform-observability/README.md)
bundle, owned by the platform team, turns them into views in `<env>_platform.observability`, a
dashboard and SQL alerts. Every job and pipeline also notifies its own team when it fails.

```mermaid
flowchart LR
  ST["System tables: billing, lakeflow, query, compute"] --> J1["job observability_views (daily)"]
  EL["Pipeline event logs in each domain's ops schema"] --> J2["job dq_collector (hourly)"]
  J1 --> V["Views in the platform catalog"]
  J2 --> R["dq_expectation_results"] --> V
  V --> D["Dashboard platform_overview"]
  V --> A["SQL alerts"] --> N["Notification destination"]
```

The system tables hold every workspace of the account (billing) or of the region (jobs, pipelines,
queries), so each environment's deployment shows the same data; the prod deployment is the one
people use, dev and test exist to change it safely. How access works (the views run with their
owner's rights, viewers need `SELECT` on the views only) is in the bundle's
[README](../../bundles/platform-observability/README.md#how-access-works).

## What the bundle reads

Design §8.3 names the sources; this is what the repository reads today.

| Source | View | Shown on | Status |
|---|---|---|---|
| `system.billing.usage` × `system.billing.list_prices`, with `system.lakeflow.jobs` and `system.lakeflow.pipelines` for the job and pipeline tags | [`v_cost_daily`](../../bundles/platform-observability/src/sql/v_cost_daily.sql), [`v_untagged_cost`](../../bundles/platform-observability/src/sql/v_untagged_cost.sql) | Cost page; `daily_cost`, `untagged_cost` alerts | read |
| `system.lakeflow.jobs`, `job_run_timeline`, `job_task_run_timeline` | [`v_job_runs`](../../bundles/platform-observability/src/sql/v_job_runs.sql), [`v_job_failures`](../../bundles/platform-observability/src/sql/v_job_failures.sql) | Reliability page; `job_failures` alert | read |
| `system.lakeflow.pipelines`, `pipeline_update_timeline` | [`v_pipeline_updates`](../../bundles/platform-observability/src/sql/v_pipeline_updates.sql) | Reliability page | read |
| `system.query.history`, `system.compute.warehouses` | [`v_warehouse_query_stats`](../../bundles/platform-observability/src/sql/v_warehouse_query_stats.sql) | Reliability page (warehouse queueing) | read |
| published pipeline event logs | [`v_dq_update_results`](../../bundles/platform-observability/src/sql/v_dq_update_results.sql), [`v_dq_failing_expectations`](../../bundles/platform-observability/src/sql/v_dq_failing_expectations.sql) | Data quality page | read (see [Data quality results](#data-quality-results)) |
| `system.storage.predictive_optimization_operations_history` | report table `table_maintenance_report` per catalog ([optimize_report.sql](../../src/jobs/sql/optimize_report.sql)) | none (a table to query) | read by the reference bundle's `reference_table_maintenance` job; [PUBLIC PREVIEW] |
| `system.access.audit` | none | none | not read; [PUBLIC PREVIEW] |
| `system.compute.warehouse_events` | none | none | not read |
| `system.data_quality_monitoring.table_results` | none | none | not read |

The views look back 30 to 90 days (jobs, pipelines, queries, DQ) or 395 days (cost). The bundle
README lists their grain; the SQL files explain each choice in their header comments.

The two jobs that build the views:

- `observability_views` (one SQL task per view, so a broken view fails alone) runs daily at 05:00
  in `timezone`; CD deploys the bundle but does not start the job. After changing a view, run your
  dev copy from `bundles/platform-observability`
  (`databricks bundle run observability_views -t dev --profile <your-profile>`). In prod a changed
  view appears with the next daily run, or start the job from the UI; in test the target presets
  pause the schedule, so start it there from the UI.
- `dq_collector` runs hourly (minute 20) and creates the `v_dq_*` views after collecting.

## Data quality results

Every pipeline publishes its event log to its domain's ops schema (`event_log` in the pipeline
resource; [check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py) fails a pipeline
without one). The [`dq_collector`](../../src/jobs/dq_collector.py) job finds those tables, reads
the `flow_progress` events added since its last run (one watermark per event log, 60 minutes of
overlap), and inserts the expectation results into `dq_expectation_results` with an insert-only
MERGE, so a repeated run never counts an event twice. One unreadable event log does not stop the
others: the job collects the rest, creates the views, then fails and names it.

- Counted are `warn` and `drop` expectations. A `fail` expectation stops the update, so it shows as
  a failed update in `v_pipeline_updates` and in the pipeline's failure notification instead.
- A record failing two expectations counts twice; the dashboard labels say "Expectation failures".
- Results reach the dashboard within about an hour of a triggered update.

The rules themselves, and when to use each action, are in the
[data quality standard](../standards/data-quality.md).

## Data quality monitoring

Anomaly detection (data quality monitoring, enabled per schema or catalog in Catalog Explorer; GA,
no banner) checks the freshness and completeness of tables and writes its results to
`system.data_quality_monitoring.table_results` (GA, no banner). The views job does not read that
table: it is metastore-wide, holds sample values and is readable only by account admins, so a view
over it would fail in every environment until someone grants it. Query it directly, for example
the latest status of each monitored table of a catalog:

```sql
SELECT catalog_name, schema_name, table_name, status,
       freshness.status AS freshness, completeness.status AS completeness, event_time
FROM system.data_quality_monitoring.table_results
WHERE catalog_name = 'prod_sales'
QUALIFY row_number() OVER (PARTITION BY table_id ORDER BY event_time DESC) = 1
ORDER BY status = 'Unhealthy' DESC, schema_name, table_name;
```

`status` is `Healthy`, `Unhealthy` or `Unknown`. To let a monitoring group read the results, an
account admin grants them; weigh the sample values the table holds before doing so:

```sql
GRANT USE CATALOG ON CATALOG system TO `<<FILL_ME>>`;
GRANT USE SCHEMA ON SCHEMA system.data_quality_monitoring TO `<<FILL_ME>>`;
GRANT SELECT ON TABLE system.data_quality_monitoring.table_results TO `<<FILL_ME>>`;
```

References:
[results table](https://learn.microsoft.com/en-us/azure/databricks/admin/system-tables/data-quality-monitoring),
[anomaly detection](https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/data-quality-monitoring/anomaly-detection/).

## Dashboard

[`platform_overview`](../../bundles/platform-observability/resources/platform_overview.dashboard.yml)
has three pages with global environment and domain filters:

| Page | Shows |
|---|---|
| Cost | cost per day by Databricks product, cost by domain and environment, untagged cost and the top untagged workloads |
| Reliability | job failures with their failed tasks, pipeline updates, SQL warehouse load and queueing |
| Data quality | expectation failures per day by domain, expectations failing now, results per update |

It runs on the `<env>-adhoc` warehouse (`dashboard_warehouse_id`) with `embed_credentials: false`:
each viewer queries with their own permissions. Terraform declares no grant on the `observability`
schema: readers get `SELECT` on the views through the platform catalog's grant to the platform
engineers group (`domains.platform.engineers_group`). To let another group read them, FinOps for
example, add `grants` (principal to privileges, such as `USE_SCHEMA` and `SELECT`) to the
`observability` entry of `domains.platform.extra_schemas` in the environment's
`30-databricks-workspace.tfvars`, and `USE_CATALOG` on the platform catalog through
`extra_catalog_grants` ([variables.tf](../../infra/layers/30-databricks-workspace/variables.tf)).

## Alerts and notification destinations

Three SQL alerts query the views and notify one **notification destination**, `alert_destination_id`
in the bundle's [databricks.yml](../../bundles/platform-observability/databricks.yml): an e-mail
list, a Microsoft Teams channel or a webhook into an ITSM tool, created once by a workspace admin
(Settings > Notifications > Notification destinations;
[Databricks docs](https://learn.microsoft.com/en-us/azure/databricks/admin/workspace-settings/notification-destinations)).

| Alert | Fires when | Schedule |
|---|---|---|
| [`job_failures`](../../bundles/platform-observability/resources/job_failures.alert.yml) | a job run of this environment (or a job without an `environment` tag) failed, errored or timed out in the last 24 hours; notifies again when it clears | hourly |
| [`daily_cost`](../../bundles/platform-observability/resources/daily_cost.alert.yml) | yesterday's list-price cost exceeds `daily_cost_threshold` | 14:00 |
| [`untagged_cost`](../../bundles/platform-observability/resources/untagged_cost.alert.yml) | yesterday's cost without `cost_center`, `domain` or `product` exceeds `untagged_cost_threshold` | 14:00 |

Alerts run in prod only: `alert_pause_status` is `PAUSED` in dev and test
([targets.yml](../../bundles/_shared/targets.yml)), because development mode does not pause
alerts. Billing records arrive within about 12 hours, job and query records within about an hour,
so the cost alerts check yesterday and `job_failures` is a safety net behind the jobs' own mails.

## Job and pipeline notifications

Each team hears about its own workloads directly, without the system-table delay:

| Setting | Where | Effect |
|---|---|---|
| `email_notifications.on_failure` | every job of the repository | mail to `notification_emails` when a run fails |
| `health.rules` `RUN_DURATION_SECONDS` + `on_duration_warning_threshold_exceeded` | the [multi-task job snippet](../../bundles/_shared/resource-library/resources/multi_task_dag.job.yml), the [template's job](../../templates/data-product/README.md), [sales/orders](../../bundles/sales/orders/resources/orders.job.yml) | mail when a run takes longer than the warning (3600 s), well before its timeout (7200 s) |
| `notification_settings` | same | no mail for skipped or cancelled runs |
| `notifications` with `on-update-failure`, `on-update-fatal-failure`, `on-flow-failure` | every pipeline, e.g. [s06_silver.pipeline.yml](../../bundles/reference/resources/s06_silver.pipeline.yml) | mail when an update or a flow fails |

`notification_emails` is a list of distribution lists, never personal mailboxes
([variables.yml](../../bundles/_shared/variables.yml)); every bundle sets its own. Jobs notify by
e-mail only: no job uses `webhook_notifications`, so a Teams channel or ITSM tool hears about a job
failure through the hourly `job_failures` alert.

## Not covered yet

- **`system.data_quality_monitoring.table_results`**: design §8.3 lists it, no view reads it
  ([data quality monitoring](#data-quality-monitoring)), and the
  [system-schemas module](../../infra/modules/workspace/system-schemas/variables.tf) neither
  enables nor grants that schema. Data quality on the dashboard covers the pipelines' expectations
  only, not table-level monitoring (freshness, completeness, anomaly detection). A follow-up in
  [PROGRESS.md](../../PROGRESS.md) tracks it.
- **`system.access.audit`** [PUBLIC PREVIEW]: the `access` schema is enabled and readable by
  `system_table_readers` (prod layer 30), but no view or dashboard tile reads it: audit events are
  sensitive (who did what, from which address) and meant for security teams, not for every reader
  of the dashboard. Query it directly (example below), including the account-level events
  (`service_name = 'accounts'`) that
  [infra/README.md](../../infra/README.md#isolation-trade-off-account-admin) suggests reviewing.
- **`system.compute.warehouse_events`** (starts, stops, scaling; GA, no banner): not read; the
  warehouse statistics of `v_warehouse_query_stats` come from `system.query.history`.
- **No alert on data quality or on pipeline updates** as such: data quality is a dashboard page;
  a failed pipeline update reaches on-call through its own notification, and through
  `job_failures` when a job ran it.
- **Predictive optimization** is reported per catalog only by the reference bundle's
  `reference_table_maintenance` job; product catalogs have no such report unless a product copies
  the job.

An audit query a security team might run, who looked up the sales gold tables in the last week
(workspace-level events are regional, account-level events global):

```sql
SELECT event_time, user_identity.email, action_name,
       request_params['full_name_arg'] AS table_name, source_ip_address
FROM system.access.audit
WHERE event_date >= current_date() - INTERVAL 7 DAYS
  AND service_name = 'unityCatalog'
  AND action_name = 'getTable'
  AND request_params['full_name_arg'] LIKE 'prod_sales.gold.%'
ORDER BY event_time DESC;
```

# platform-observability

Platform-wide cost and reliability monitoring from Unity Catalog **system tables**, owned by the
platform team. It deploys:

| Resource | What it does |
|---|---|
| job `observability_views` | creates the views below in `<env>_platform.observability` (daily, and by CI after each deploy) |
| dashboard `platform_overview` | **Cost** page: trend by Databricks product, cost by domain and environment, untagged cost. **Reliability** page: job failures, pipeline updates, SQL warehouse queueing. Global environment and domain filters |
| alert `job_failures` | failed / errored / timed-out job runs in the last 24 hours (hourly) |
| alert `untagged_cost` | yesterday's cost without `cost_center` / `domain` / `product` tags above `untagged_cost_threshold` |
| alert `daily_cost` | yesterday's total cost above `daily_cost_threshold` |

| View | Grain | Source |
|---|---|---|
| `v_cost_daily` | day × workspace × SKU × product × workload × cost tags; usage and list-price cost (USD) | `system.billing.usage`, `system.billing.list_prices` |
| `v_untagged_cost` | same, only usage missing a mandatory tag, with the missing tag names | same |
| `v_job_runs` | one row per job run, outcome of the last attempt, duration, job tags (90 days) | `system.lakeflow.job_run_timeline`, `system.lakeflow.jobs` |
| `v_job_failures` | failed runs with failed task keys (30 days) | + `system.lakeflow.job_task_run_timeline` |
| `v_pipeline_updates` | one row per pipeline update, outcome, duration, pipeline tags (90 days) | `system.lakeflow.pipeline_update_timeline`, `system.lakeflow.pipelines` |
| `v_warehouse_query_stats` | day × SQL warehouse: queries, failures, p50/p95 latency, queueing, bytes read (90 days) | `system.query.history`, `system.compute.warehouses` |

## How access works

- System tables are readable only by the identities in Terraform layer 30 `system_table_readers`
  (plus the run service principal, added automatically).
- The views are created by the job, so in test and prod they are **owned by the run service principal**.
- A view runs with its owner's privileges on the tables it reads. Dashboard viewers therefore need
  `SELECT` on the views only, never on `system.*`.
- Grant the views to readers with Terraform (layer 30 grants on the `platform` catalog / `observability` schema).
- The dashboard uses `embed_credentials: false`: every viewer queries with their own permissions.
- In dev, the views are created by and owned by the developer, so developing this bundle needs
  system-table access (add the platform engineers to `system_table_readers` in dev).

## Things to know

- **Scope:** `system.billing` is global (every workspace of the account, all regions);
  `system.lakeflow` and `system.query` hold the workspaces in the same region as the querying
  workspace. Each environment's deployment shows the same data; filter on `environment` (tag) or
  `workspace_id`. Use the prod deployment day to day.
- **List price, not your price:** cost is `usage_quantity × list price` in USD. It is right for
  trends, shares and alerts, not for invoice reconciliation (use the Azure cost export for that).
- **Latency:** billing records arrive within about 12 hours, lakeflow and query records within about
  1 hour. The cost alerts therefore check *yesterday*, at 14:00 in `timezone`.
- **Cost tags** come from the mandatory bundle tags (`_shared/targets.yml`) on jobs and pipelines,
  from usage policies on serverless notebooks, from cluster tags (Terraform cluster policies) and
  from warehouse tags (Terraform). `v_untagged_cost` shows what is left.
- **Statement text** of SQL queries is deliberately not exposed (it can contain personal data).
- **Views are self-contained** (each reads system tables only): a view body cannot contain query
  parameters, so one view cannot refer to another by a parameterized name.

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
```

Test and prod are deployed by CI. Alerts are paused in dev and test (`alert_pause_status`) and run
in prod.

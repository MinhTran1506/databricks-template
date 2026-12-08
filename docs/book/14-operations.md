# Chapter 14: Operations

## What you'll learn

- Where the platform's signals come from: each workload's own notifications, and the Unity Catalog
  system tables and pipeline event logs behind the platform-wide views.
- How the `platform-observability` bundle turns system tables into views, a dashboard and three
  SQL alerts, and why it is built from views rather than copied tables.
- How the repository keeps cost down by default, and how to read what is left.
- How to tell whether a materialized view refreshed incrementally or recomputed everything.
- The order of moves when a job, a pipeline, a deployment or a Terraform apply fails.

The earlier chapters built and deployed the platform. This one is about running it. The reference
pages are the [operations overview](../operations/index.md), [observability](../operations/observability.md),
[cost controls](../operations/cost-controls.md) and the [runbooks](../operations/runbooks.md). This
chapter explains how they fit together and why they are designed the way they are.

## Who operates what

Operations follow the same split as the code:

| Area | Owner | Changed through |
|---|---|---|
| the observability bundle: views, dashboard, alerts, the data-quality collector | platform team (`grp-dbx-platform-admins`) | pull request, CD |
| SQL warehouses, cluster policies, secret scopes, system schemas and their readers, usage policies | platform team | pull request, Terraform pipeline ([Chapter 4](04-infrastructure.md)) |
| CI/CD pipelines, approvals, runners | platform team | pull request, plus the CI system's settings ([Chapter 13](13-cicd-testing.md)) |
| a data product's jobs, pipelines, notifications and rule sets | the product team (its `owner_group`) | pull request, CD |
| the reconciliation jobs of the migration waves | migration team | pull request, CD ([Chapter 11](11-migration.md)) |

Who may act where comes from `bundles/_shared/permissions.yml` ([Chapter 12](12-governance-security.md)). In dev, engineers own
the copies they deploy. In test, they can run and repair. In prod, they can only view, so the
platform team or a new CI run repairs and reruns there. Every fix, in every environment, is a pull
request. Nothing in test or prod is changed by hand.

## Two kinds of signals

A failure reaches people along two paths, on purpose:

```mermaid
flowchart LR
  w["jobs and pipelines"] -->|"email_notifications,<br/>pipeline notifications"| team["the product team's<br/>distribution list"]
  w --> st[("system tables:<br/>billing, lakeflow, query")]
  w --> el[("pipeline event logs<br/>in each ops schema")]
  st -->|"observability_views, daily"| v["views in<br/>&lt;env&gt;_platform.observability"]
  el -->|"dq_collector, hourly"| v
  v --> dash["platform_overview<br/>dashboard"]
  v --> al["SQL alerts (prod)"] --> dest["notification destination:<br/>e-mail, Teams or ITSM"]
```

- **Direct notifications** are fast. Every job sends `email_notifications.on_failure` to its bundle's
  `notification_emails`. Generated products also have a `health` rule that warns when a run passes
  3,600 seconds, well before the 7,200-second timeout stops it. Every pipeline sends its update and
  flow failures (`on-update-failure`, `on-update-fatal-failure`, `on-flow-failure`), except the
  Lakeflow Connect gateway and ingestion pipelines, which send update failures only. The product
  team hears within minutes, without anyone in between.
- **Platform-wide views** are slow but complete. System tables lag (billing by up to about 12 hours,
  jobs and queries by about an hour), but they hold every workload, including those that nobody
  configured well: a job created by hand, a job whose notification list is wrong. The views feed a
  dashboard for trends and three alerts as a safety net.

!!! warning "Pitfall"
    Jobs notify by e-mail only: no job uses `webhook_notifications`. A Microsoft Teams channel or an
    ITSM tool hears about job failures only through the hourly `job_failures` alert, which runs in
    prod only. And `notification_emails` must be distribution lists, never personal mailboxes:
    people change teams, distribution lists stay. Until someone fills them in, the defaults are
    `<<FILL_ME>>` placeholders such as `platform-oncall@example.com`.

## The observability bundle

`bundles/platform-observability` deploys two jobs, one dashboard and three alerts
([bundle README](../../bundles/platform-observability/README.md)):

| Resource | Does | When |
|---|---|---|
| job `observability_views` | creates the six views over system tables, one SQL task per view | daily, 05:00 |
| job `dq_collector` | collects every pipeline's expectation results, then creates the two `v_dq_*` views ([Chapter 10](10-quality-backfill-reconciliation.md)) | hourly, minute 20 |
| dashboard `platform_overview` | Cost, Reliability and Data quality pages, with environment and domain filters | on demand |
| alert `job_failures` | failed, errored or timed-out job runs in the last 24 hours | hourly |
| alert `daily_cost` | yesterday's list-price cost above `daily_cost_threshold` | daily, 14:00 |
| alert `untagged_cost` | yesterday's cost without `cost_center`, `domain` or `product` above `untagged_cost_threshold` | daily, 14:00 |

Times are in the bundle's `timezone`. The views answer three questions:

| Question | Views | System tables |
|---|---|---|
| What does it cost, and who pays? | `v_cost_daily`, `v_untagged_cost` | `system.billing.usage`, `system.billing.list_prices`, with `system.lakeflow.jobs` and `pipelines` for their tags |
| What failed, and how long do runs take? | `v_job_runs`, `v_job_failures`, `v_pipeline_updates` | `system.lakeflow` job and task run timelines, pipeline update timeline |
| Are the SQL warehouses big enough? | `v_warehouse_query_stats` | `system.query.history`, `system.compute.warehouses` |
| Do the pipelines' rules hold? | `v_dq_update_results`, `v_dq_failing_expectations` | the collected event logs ([Chapter 10](10-quality-backfill-reconciliation.md)), with `system.lakeflow.pipelines` for the pipelines' tags |

These system tables are GA (no banner): Microsoft Learn shows no preview label for them.

### Why views, not copies

A view holds no data, so a run of `observability_views` costs seconds of warehouse time, and the
numbers are always as fresh as the system tables. The job runs daily anyway, so a dropped or edited
view repairs itself. One task per view means a broken view fails alone and the others are still
refreshed. Nothing runs the job after a deployment, so after changing a view, run your dev copy:

```bash
cd bundles/platform-observability
databricks bundle run observability_views -t dev --profile <your-profile>
```

In prod, a changed view appears with the next daily run, or when the platform team starts the job.

A view body cannot contain query parameters, so each view's location comes in through the SQL file
task (`IDENTIFIER(:catalog).IDENTIFIER(:schema).v_cost_daily`), and the views read only
`system.*` or, for the `v_dq_*` views, tables of their own schema (plus `system.lakeflow.pipelines`).

### Who can read them

System tables are sensitive: billing shows every team's spend, query history shows who queried what.
So the bundle relies on a Unity Catalog rule. **A view reads its tables with its owner's
privileges.** In test and prod the jobs run as the run service principal, so the views it creates
are owned by it. Only the identities in layer 30's `system_table_readers` of prod (the run service
principals among them) need `SELECT` on the system tables. Dashboard viewers need `SELECT` on the
views only, never on `system.*`. The dashboard sets `embed_credentials: false`, so each viewer
queries with their own permissions.

To let another group (FinOps, for example) read the views, add `grants` to the `observability`
entry of `domains.platform.extra_schemas` in the environment's `30-databricks-workspace.tfvars`,
plus `USE_CATALOG` through `extra_catalog_grants`. Without them, only the platform engineers group
reads the views.

!!! warning "Pitfall"
    In dev, the views are created by and owned by you, so developing this bundle needs `SELECT` on
    the system schemas yourself. System-table grants are made from prod only (they apply to the
    whole metastore), so add the platform engineers' group to `system_table_readers` in the prod
    tfvars.

### Every deployment sees the same data

`system.billing` holds every workspace of the account, in every region. `system.lakeflow` and
`system.query` hold the workspaces in the region of the querying workspace. So the dev, test and
prod deployments of the bundle show the same rows in the views over system tables. The `v_dq_*`
views are the exception: each deployment's DQ collector reads only the event logs of its own
environment's catalogs (`--catalog-prefix=${bundle.target}_`). People use the prod deployment, and dev and test
exist to change the bundle safely. To see one environment, filter on the `environment` tag or on
`workspace_id`.

## Cost: what it costs and who pays

`v_cost_daily` multiplies usage by the **list price** at the time of use, in USD. That is right for
trends, shares and alerts, not for invoices: use the Azure cost export to reconcile with what the
company pays.

The harder question is attribution. A usage record carries tags, but which ones depends on the
compute: cluster tags on classic compute, warehouse tags on a SQL warehouse, and on serverless only
the tags of its usage policy. Serverless usage does **not** carry the job's or the pipeline's own
tags. Most of this platform runs on serverless, so the view falls back:

```sql
coalesce(
    nullif(trim(u.custom_tags['cost_center']), ''),
    nullif(trim(j.tags['cost_center']), ''),
    nullif(trim(p.tags['cost_center']), '')
) AS cost_center,
...
FROM system.billing.usage AS u
LEFT JOIN latest_jobs AS j
    ON u.workspace_id = j.workspace_id
        AND u.usage_metadata.job_id = j.job_id
LEFT JOIN latest_pipelines AS p
    ON u.workspace_id = p.workspace_id
        AND u.usage_metadata.dlt_pipeline_id = p.pipeline_id
```

- The usage record's own tag wins (`u.custom_tags`). A blank value counts as missing (`nullif(trim(...), '')`).
- Then the job's tags. `latest_jobs` is the newest row of each job in `system.lakeflow.jobs`, an
  SCD type 2 history. A deleted job keeps its last tags, so its past usage stays attributed.
- Then the pipeline's tags, the same way.
- The same rule applies to `domain`, `product` and `environment`.

This is why the six mandatory tags of `bundles/_shared/targets.yml` matter ([Chapter 6](06-bundles.md)): they are
what the cost lands on. `v_untagged_cost` shows what is still missing `cost_center`, `domain` or
`product`. Usually that is a cluster or warehouse made by hand, or a job created outside a bundle.
Fix the source: the view has no exception list.

!!! warning "Pitfall"
    `system.lakeflow` holds this region's workspaces only, so the job and pipeline fallback does not
    reach usage of another region: that usage keeps only its usage record's tags. And the
    `daily_cost` alert sums `v_cost_daily` without a filter: it watches the **whole account**, every
    workspace in every region, not one environment. Set `daily_cost_threshold` for the account, or
    add a `workspace_id` filter to the alert if the account hosts other teams.

A first query to try, the month so far by domain, product and Databricks product:

```sql
SELECT domain, product, billing_origin_product, sum(list_cost) AS list_cost_usd
FROM prod_platform.observability.v_cost_daily
WHERE usage_date >= trunc(current_date(), 'MM')
GROUP BY ALL
ORDER BY list_cost_usd DESC;
```

## The alerts

The three alerts are SQL alerts over the views. `job_failures` shows the pattern:

```yaml
job_failures:
  display_name: "Platform: failed job runs in the last 24 hours (${bundle.target})"
  warehouse_id: ${var.warehouse_id}
  query_text: |
    SELECT count(*) AS failed_runs
    FROM ${var.catalog}.${var.observability_schema}.v_job_failures
    WHERE end_time >= current_timestamp() - INTERVAL 24 HOURS
      AND (environment = '${bundle.target}' OR environment IS NULL)
  evaluation:
    comparison_operator: GREATER_THAN
    ...
    empty_result_state: UNKNOWN
    notification:
      notify_on_ok: true
      subscriptions:
        - destination_id: ${var.alert_destination_id}
  schedule:
    quartz_cron_schedule: "0 0 * * * ?" # hourly
    timezone_id: ${var.timezone}
    pause_status: ${var.alert_pause_status}
```

- The query counts the failed runs of this environment, **plus** the jobs without an `environment`
  tag. Those were created by hand or by a legacy tool, so nobody else watches them.
- `notify_on_ok: true` sends a second message when the count drops back to zero. Because the query
  counts the failures of the last 24 hours, that message comes 24 hours after the last failure, not
  when the job is repaired. The alert sets no `retrigger_seconds`, so while it stays triggered, a
  further failure sends no new message: the job's own failure e-mails cover those.
- `subscriptions` notify one **notification destination**, `alert_destination_id`: an e-mail list,
  a Teams channel or an ITSM webhook. A workspace admin creates it once (Settings > Notifications >
  Notification destinations) and puts its ID in the bundle's `databricks.yml`.
- `pause_status` is `PAUSED` in dev and test (`alert_pause_status` in `bundles/_shared/targets.yml`),
  so the alerts run in prod only. Development mode pauses job schedules but not alerts, so the
  variable does it explicitly. And the cost alerts would report the same account-wide numbers from
  every environment.

The cost alerts look at **yesterday**, at 14:00, because billing records take up to about 12 hours
to arrive. `job_failures` is a safety net behind the jobs' own mails, which are faster. The bundle
`alert` and `dashboard` resources show no preview label on the
[bundle resources page](https://learn.microsoft.com/en-us/azure/databricks/dev-tools/bundles/resources).

!!! warning "Pitfall"
    Do not edit the dashboard in the prod workspace. A deployment fails when the workspace copy
    differs from the one it deployed. Author the change in the UI of your dev deployment, then copy
    the definition back into the repository from the bundle folder with
    `databricks bundle generate dashboard --resource platform_overview --force -t dev --profile <your-profile>`
    (the pattern of `bundles/_shared/resource-library/resources/example.dashboard.yml`), and open a
    pull request. `tests/bundles/test_dashboards.py` checks the JSON offline.

## What is not watched yet

The design names more sources than the bundle reads. The gaps are deliberate, and each is
documented in [observability, not covered yet](../operations/observability.md#not-covered-yet):

- **Table-level data quality monitoring** (anomaly detection, freshness and completeness, GA (no banner))
  writes to `system.data_quality_monitoring.table_results`. No view reads it: the table is
  metastore-wide, holds sample values and is readable only by account admins. Query it directly.
- **`system.access.audit`** [PUBLIC PREVIEW] is enabled and readable by `system_table_readers`, but
  no view reads it. Audit events (who did what, from which address) are for security teams, not for
  every dashboard reader.
- **No alert on data quality or on pipeline updates as such.** A failed pipeline update reaches
  on-call through its own notification, and through `job_failures` when a job started it.
- **Table maintenance** is reported only for the reference catalog, by `reference_table_maintenance`
  over `system.storage.predictive_optimization_operations_history` [PUBLIC PREVIEW] ([Chapter 10](10-quality-backfill-reconciliation.md)).
  A product that wants the report copies the job.

## Cost controls: cheap by default

Cost is kept down by **defaults that a pull request would have to change**, not by reviews after
the fact. A deviation is a visible line in a diff, and most are caught by the conformance check
([Chapter 6](06-bundles.md)):

| Control | Defined in | Enforced by |
|---|---|---|
| serverless jobs and pipelines | each job and pipeline | the conformance check: classic compute needs a `classic_compute_reason` tag |
| performance mode `STANDARD` | `performance_target` in `bundles/_shared/variables.yml` | the conformance check refuses a job with serverless tasks and no `performance_target` |
| six mandatory tags | `presets.tags` in `bundles/_shared/targets.yml` | the conformance check |
| usage policies and account budgets [PUBLIC PREVIEW] | layer 20 `usage_policies` | an opt-in check (`--require-budget-policy`); budgets only send e-mail |
| cluster policies | layer 30 `cluster_policies` | the policy: node types, worker cap, fixed tags |
| SQL warehouse size and auto-stop | layer 30 `sql_warehouses` | module validations: at least 5 minutes, never "never stop" |
| cost views and alerts | `platform-observability` | `daily_cost`, `untagged_cost` |

### Performance mode

Serverless jobs run in one of two modes. `STANDARD` starts in about four to six minutes and uses
fewer DBUs. `PERFORMANCE_OPTIMIZED` starts in under a minute and uses more. Databricks' default,
when the field is left out, is performance-optimized. This template's default is `STANDARD`,
because most of its work is scheduled batch, where a few minutes of start-up cost nothing.

Choose performance-optimized for jobs where latency matters: file-arrival and table-update triggers
that must process new data promptly, jobs that run every few minutes. Set it per environment
(`targets.<target>.variables.performance_target`) or on one job. A product's top-level
`variables.performance_target.default` has no effect, because the shared default wins ([Chapter 6](06-bundles.md)).

!!! warning "Pitfall"
    A serverless pipeline runs in the mode of the **job that starts it**. An update started by hand,
    from the UI or with `databricks bundle run <pipeline key>`, runs performance-optimized. To
    measure what a pipeline costs in production, look at the runs its job started:
    `product_features.performance_target` in `system.billing.usage` records the mode of each run.

### Usage policies and budgets

[PUBLIC PREVIEW] Serverless **usage policies** (formerly "serverless budget policies") stamp custom
tags on serverless usage, the only tags those records carry. They help where a workload has no tags
of its own, such as a serverless notebook. Bundle jobs and pipelines do not depend on them, because
the cost views fall back to the job's and pipeline's tags. Layer 20 creates the policies, and
**account budgets** come with the same variable (`usage_policies.budget`). A budget sends e-mail
when a workspace's monthly list-price spend passes its limit. It never stops a workload.

As shipped, both are on in dev and test and **off in prod** (`enabled = false` in
`infra/envs/prod/20-databricks-account.tfvars`), following the design rule "preview features are off
in prod until GA". Prod's spend is watched by the `daily_cost` alert in the meantime.

### Warehouses

The serverless warehouses of layer 30 (`<env>-etl` and `<env>-adhoc` everywhere, plus `<env>-bi` in
prod) start in seconds, so a short auto-stop costs almost no latency. Size them from
`v_warehouse_query_stats`:

- Sustained queueing means too few clusters: raise `max_num_clusters`.
- Slow queries without queueing mean a larger size, or a fix in the query or in the table layout.

Change the size in the environment's `30-databricks-workspace.tfvars`, through the Terraform
pipeline. The [cost controls page](../operations/cost-controls.md#sql-warehouses-sizing-and-auto-stop)
lists the shipped sizes.

## Did the materialized view refresh incrementally?

A materialized view on serverless tries an **incremental refresh**: it processes what changed in its
sources since the last refresh. On classic compute it always recomputes everything. [Chapter 9](09-transformation.md) showed
what the reference gold views do to stay incremental (row tracking on their source, equality
joins); the [cost controls page](../operations/cost-controls.md) adds window functions with
`PARTITION BY`. In operations, the question is whether it worked, because a fallback to a full
recompute does not fail anything. Under the default refresh policy the only signals are the
technique in the event log, the Incrementalization column of the pipeline's Tables panel, and a
longer, more expensive update.

Every pipeline here publishes its event log as a table, so the choice can be queried
(`planning_information` events, as Microsoft Learn's
[incremental refresh page](https://learn.microsoft.com/en-us/azure/databricks/ldp/incremental-refresh)
describes):

```sql
SELECT timestamp, origin.flow_name, message
FROM <catalog>.<ops_schema>.<product>_<pipeline>_event_log
WHERE event_type = 'planning_information'
ORDER BY timestamp DESC
LIMIT 20;
```

A message reads like `Flow 'sales' has been planned to be executed as ROW_BASED.`

| Technique | Means |
|---|---|
| `FULL_RECOMPUTE` | everything was recomputed |
| `NO_OP` | nothing changed in the sources, nothing was done |
| `ROW_BASED`, `PARTITION_OVERWRITE`, `WINDOW_FUNCTION`, `APPEND_ONLY`, `GROUP_AGGREGATE`, `GENERIC_AGGREGATE` | an incremental refresh with that technique |

The event's details also list each technique the planner considered, with `is_chosen` and the
`incrementalization_issues` that ruled the others out (for example `ROW_TRACKING_NOT_ENABLED`).

What to do with a full recompute depends on why:

- **The view cannot be incremental** (an unsupported operator, row tracking off on a source): fix the
  query or the source table.
- **The planner chose to recompute** (`INCREMENTAL_PLAN_REJECTED_BY_COST_MODEL`, for example because
  most source rows changed): that is a cost decision, not an error. Often the upstream write is the
  cause. An overwrite (`replaceWhere`, `INSERT OVERWRITE`) gives every rewritten row a new row ID, so
  they all look changed. A `MERGE` that updates only changed rows keeps the changeset small.
- **A silent full recompute would be a cost incident** for a large fact: set a refresh policy on that
  view. `REFRESH POLICY INCREMENTAL STRICT` makes the refresh fail instead. The s07 views keep the
  default `AUTO`, which Learn recommends for most workloads. The page shows no preview label for
  refresh policies.

## Runbooks: the order of moves

The [runbooks](../operations/runbooks.md) are written for the moment something is red. Each one has
the symptoms, what to check first, and the steps in order. Three rules hold for all of them:

1. **Fix through Git.** A code, rule-set or Terraform fix is a pull request, and CD or the Terraform
   pipeline takes it to test and prod.
2. **Prod is run by the platform team.** Engineers view prod. The platform team, or a new CI run,
   repairs and reruns there.
3. **Never re-run a CI run of `main`.** Start a new one ([Chapter 13](13-cicd-testing.md)).

```mermaid
flowchart TB
  s{"what told you?"} -->|"job failure mail,<br/>job_failures alert"| fj["Failed job run"]
  s -->|"pipeline failure mail"| fp["Failed pipeline update"]
  fp -->|"state cannot follow a change"| fr["Pipeline full refresh"]
  s -->|"a date range must be reloaded"| bf["Backfill"]
  s -->|"reconciliation job failed"| rc["Reconciliation failure"]
  s -->|"a merged change broke test or prod"| rb["Deployment rollback"]
  s -->|"CD or Terraform stopped at an approval"| ap["Approval timed out"]
  s -->|"state lock, half-applied plan"| tf["Terraform state lock"]
  s -->|"a credential changes"| sr["Secret rotation"]
```

What makes each of them work:

- **A failed job run** is classified first: transient, code or data, or access. A transient error
  is repaired: `databricks jobs repair-run <run-id> --rerun-all-failed-tasks --profile <your-profile>`
  reruns only the failed tasks. Tasks marked safe to retry already had one retry
  (`max_retries: 1`), so a failure after it is rarely transient.
- **A failed pipeline update** is read from its event log (`WHERE level = 'ERROR'`). The kind of
  error decides the step. An Auto Loader `UnknownFieldException` means a new column: run again
  ([Chapter 8](08-ingestion.md)). A `fail` expectation means data the rules say must stop the load ([Chapter 10](10-quality-backfill-reconciliation.md)). A
  state incompatibility after a deliberate change means a selective full refresh. Offsets no longer
  available mean the source's retention ran out.
- **A full refresh** empties a table and its checkpoints and rebuilds it from what the sources hold
  **now**. Rehearse it in dev with
  `databricks bundle run <pipeline key> --full-refresh <table> -t dev --profile <your-profile>`. In
  test and prod, start it by pipeline ID with a `full_refresh_selection`, never "refresh all" as a
  first step.
- **A rollback** is a revert. `git revert <merge-commit>` goes through a pull request, CD and the
  prod approval like any change. A redeployment does not take data back: the data a bad version
  wrote is repaired separately (a selective full refresh, a backfill, or `RESTORE TABLE` for a plain
  Delta table).
- **A stale Terraform lock** is removed with `terraform force-unlock <lock-id>`, by an identity that
  may write the environment's state, after making sure nothing runs. A half-applied plan is fixed
  forward: the next run plans from the current state.
- **A secret rotation** sets a new version of the **same** Key Vault secret name, so no code changes.
  Jobs read it at their next start. A continuously running pipeline keeps the old value until it
  restarts. For connections (Federation, Lakeflow Connect), increment `secret_version` in the tfvars
  so Terraform pushes the new value.

!!! warning "Pitfall"
    A full refresh can lose data for good. Rows the source no longer holds do not come back: events
    past the Event Hubs retention, landing files that were deleted, a CDC feed or an API that keeps
    only recent changes. Silver rebuilt from a raw bronze is safe; bronze rebuilt from an expired
    source is not. The repository sets `pipelines.reset.allowed = false` on no table, so nothing
    stops a full refresh of a bronze table. Consider setting it on bronze tables whose source does
    not keep history.

!!! warning "Pitfall"
    In test and prod, `databricks bundle run` and `bundle summary` from your machine do not find the
    deployed jobs and pipelines: CI deployed them as the deploy service principal, under its own
    deployment state. Look them up by name instead:
    `databricks jobs list --name <job-name> --profile <your-profile>` or
    `databricks pipelines list-pipelines --filter "name LIKE '%<name>%'" --profile <your-profile>`,
    then act on the ID.

**What has not run yet.** The observability bundle validates for every target in the bundle tests,
and its dashboard JSON and SQL are checked offline. It has not been deployed to a real workspace, so the
views, the alerts and the dashboard have not met real system tables yet. The first prod deployment
is the moment to check the thresholds, the notification destination and the grants.

## Key takeaways

- Every workload notifies its own team directly. The platform-wide views, dashboard and alerts over
  system tables are slower, complete, and a safety net.
- The observability bundle is views, not copies: always fresh, self-repairing daily, and readable
  without access to `system.*`, because a view reads its tables with its owner's privileges.
- Cost is list price, attributed by tags: the usage record's first, then the job's, then the
  pipeline's. The mandatory bundle tags are what serverless cost lands on.
- Cost stays low by default: serverless in `STANDARD` mode, mandatory tags, cluster policies,
  warehouses that stop quickly. A deviation is a line in a pull request.
- A materialized view that falls back to a full recompute fails nothing: watch its
  `planning_information` events, and use `INCREMENTAL STRICT` where a silent recompute would hurt.
- Runbooks: fix through Git, the platform team acts in prod, never re-run `main`, and treat every
  full refresh as a possible data loss.
- Next, [Chapter 15](15-walkthroughs.md) puts the whole book to work in five hands-on walkthroughs.

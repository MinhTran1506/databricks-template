# Cost controls

Cost is kept down by defaults, not by reviews: serverless compute in its cheaper mode for batch,
mandatory tags on everything that runs, policies around the few classic exceptions, small SQL
warehouses that stop quickly, and views and alerts that show what is left. Each control is code in
this repository; a deviation is a visible line in a pull request.

| Control | Defined in | Enforced by |
|---|---|---|
| Serverless jobs and pipelines | jobs (`environments`, or SQL tasks on a serverless warehouse) and pipelines (`serverless: true`) | [check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py): classic compute needs a `classic_compute_reason` tag |
| Performance mode `STANDARD` | `performance_target` in [variables.yml](../../bundles/_shared/variables.yml) | the shared default; the conformance check refuses a job with serverless tasks that does not set `performance_target` |
| Mandatory tags | `presets.tags` in [targets.yml](../../bundles/_shared/targets.yml) | the conformance check |
| Usage policies [PUBLIC PREVIEW] | layer 20 `usage_policies`; bundle variable `budget_policy_id` | opt-in check `--require-budget-policy` |
| Account budgets [PUBLIC PREVIEW] | layer 20 `usage_policies.budget` | e-mail alerts only |
| Cluster policies | layer 30 `cluster_policies` | the policy (allowed sizes, worker cap, fixed tags) |
| SQL warehouse size and auto-stop | layer 30 `sql_warehouses` | module validations |
| Cost views and alerts | [platform-observability](../../bundles/platform-observability/README.md) | `daily_cost`, `untagged_cost` alerts |

The choice between serverless, classic and all-purpose compute, and of warehouse type and size, is
the [compute decision guide](../decisions/compute.md); this page is how the repository keeps that
choice cheap.

## Serverless by default

Jobs run on serverless environments (`environments[].spec.environment_version`, variable
`serverless_environment_version`), pipelines with `serverless: true`. There is no cluster to size,
patch or forget to stop, and the cost views attribute the usage to the job's or pipeline's tags
([mandatory tags](#mandatory-tags-for-cost-attribution)).

Classic compute is the documented exception for what serverless cannot run (custom native
libraries, GPUs, init scripts, JDBC extraction in the workspace network): a job with a job cluster
or a classic pipeline needs the tag `classic_compute_reason`, or the conformance check fails the
pull request. Lakeflow Connect gateways always run on classic compute and are exempt. The
[classic fallback snippet](../../bundles/_shared/resource-library/resources/classic_fallback.job.yml)
shows the shape; the one reference job on classic is the s02 JDBC extract
([s02_jdbc_extract.job.yml](../../bundles/reference-sources/resources/s02_jdbc_extract.job.yml)).

## Performance mode: STANDARD or PERFORMANCE_OPTIMIZED

Serverless jobs run in one of two modes
([Databricks docs](https://learn.microsoft.com/en-us/azure/databricks/compute/serverless/performance-modes)):

| Mode | Starts in | Cost | Use for |
|---|---|---|---|
| `STANDARD` (this template's default) | typically 4 to 6 minutes | fewer DBUs, same price per DBU | scheduled batch, backfills, one-time loads, reconciliation |
| `PERFORMANCE_OPTIMIZED` (Databricks' default when the field is omitted) | typically under a minute | more DBUs | latency-sensitive jobs, file-arrival and table-update triggers that must process new data promptly, jobs that run every few minutes |

- Every job with serverless tasks sets `performance_target: ${var.performance_target}`, default
  `STANDARD` in [variables.yml](../../bundles/_shared/variables.yml): the jobs of the reference,
  observability and reconciliation bundles, the job of a generated data product
  ([sales/orders](../../bundles/sales/orders/resources/orders.job.yml), and the template it comes
  from) and the job snippets of the resource library.
  [check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py) refuses a job with
  serverless tasks (notebook, Python script, wheel, JAR or dbt tasks, or any pipeline task: the
  pipeline runs in the job's mode) that lacks the field, because without it the job runs
  performance-optimized. Jobs with only SQL tasks on a warehouse or only classic job clusters have
  no performance mode and need none.
- A serverless pipeline runs in the mode of the job that starts it: the reference pipelines run in
  `STANDARD` through `reference_e2e`, a product's pipeline through its job. An update started by
  hand (the UI, or `databricks bundle run <pipeline key>`) runs performance-optimized.
- To change every job of a bundle that references the variable in one environment, set
  `targets.<target>.variables.performance_target: PERFORMANCE_OPTIMIZED` where startup time
  matters more than cost; to make one job faster, set the value on that job resource.
  A product's top-level `variables.performance_target.default` has no effect: the shared default
  wins ([variable precedence](../../bundles/README.md#variable-precedence)).
- File-arrival triggers are where Databricks recommends performance-optimized. The reference
  `reference_s01_file_arrival` job and a generated product's file-arrival job run in `STANDARD`
  by default (the reference demonstrates the trigger, not latency); override the product's
  variable in prod where new files must be processed within a minute or two.
- `product_features.performance_target` in `system.billing.usage` records the mode each run used.

## Usage policies and budgets

[PUBLIC PREVIEW] **Serverless usage policies** (formerly "serverless budget policies") stamp custom
tags on serverless usage records, the only tags those records carry, so cost lands on the right
cost center even where a workload has no tags of its own (a serverless notebook, for example).
Jobs and pipelines deployed by a bundle carry the mandatory tags on the job or pipeline itself,
which the cost views fall back to ([mandatory tags](#mandatory-tags-for-cost-attribution)).

| Piece | Where | Notes |
|---|---|---|
| Policies | [layer 20](../../infra/layers/20-databricks-account/main.tf) `usage_policies` → [usage-policies module](../../infra/modules/account/usage-policies/main.tf) | `enabled` flag; one policy per name with `custom_tags`; bound to the environment's workspace; the deploy and run SPs may use every policy, `user_groups` add more (dev: the engineers, who deploy their own copies) |
| Policy IDs | `terraform output usage_policy_ids` (layer 20) | copied into each product's `budget_policy_id`, per target |
| Bundle field | `budget_policy_id: ${var.budget_policy_id}` on every serverless pipeline and on the jobs with serverless notebook, Python or dbt tasks (a job whose tasks are pipeline tasks or a classic extract, such as a generated product's job, needs none) | the job and pipeline field keeps the old name; empty = the workspace default policy, if any. Pipelines started by a job do not inherit the job's policy, so each pipeline sets it too |
| Check | `check_bundle_conformance.py --require-budget-policy` | opt-in while the feature is in preview: CI does not pass the flag (`validate_bundle` in [lib.sh](../../ci/scripts/lib.sh)) |

As shipped, usage policies are enabled in dev and test and **disabled in prod** ("preview features
are off in prod until GA", design §11 item 21, in
`infra/envs/prod/20-databricks-account.tfvars`).

[PUBLIC PREVIEW] **Account budgets** come with the same variable: `usage_policies.budget`
(`display_name`, `monthly_limit_usd`, `alert_emails`) creates one monthly budget per environment,
filtered on its workspace, measured in list-price USD. A budget only sends e-mail; it never stops a
workload. Because the budget is part of the usage-policies module, it is not created where
`enabled = false`, so prod has no account budget until the flag is turned on; the `daily_cost`
alert below covers prod meanwhile.

## Mandatory tags for cost attribution

`presets.tags` in [targets.yml](../../bundles/_shared/targets.yml) puts six tags on every job and
pipeline of every bundle: `cost_center`, `domain`, `product`, `owner`, `environment`,
`data_classification`. The conformance check fails a job or pipeline that lacks one.

The tags sit on the job and the pipeline (`tags` in `system.lakeflow.jobs` and
`system.lakeflow.pipelines`); a classic job cluster also passes the job's tags to its usage
records. Serverless usage records carry only the usage policy's tags in `custom_tags`
([PUBLIC PREVIEW], [usage policies](#usage-policies-and-budgets)), so `v_cost_daily` and
`v_untagged_cost` take each tag from the usage record first, then from the latest row of the job
(`usage_metadata.job_id`), then of the pipeline (`usage_metadata.dlt_pipeline_id`).
`system.lakeflow` holds the workspaces of this region only: usage of another region keeps the
usage record's tags.

Compute that bundles do not create gets its tags from Terraform:

- classic clusters: the cluster policies fix `cost_center` and `domain` (layer 30 adds both unless
  a policy sets its own);
- SQL warehouses: `cost_center` and `environment` (the module refuses a warehouse without
  `cost_center`);
- serverless notebooks and anything else: the usage policy.

`v_untagged_cost` and the `untagged_cost` alert show what still lacks `cost_center`, `domain` or
`product`: usually a cluster or warehouse made by hand, or a job created outside a bundle. Fix the
source; the view has no exception list. The tag values and their governance are in
[tagging and classification](../governance/tagging-classification.md).

## Cluster policies for classic compute

The [cluster-policies module](../../infra/modules/workspace/cluster-policies/main.tf) (layer 30
`cluster_policies`) is the only way to create classic compute for users without unrestricted
cluster creation. Each policy:

- allows a short list of node types and caps the workers;
- allows Unity Catalog access modes only;
- forbids instance pools and fixes the cost tags;
- for interactive clusters, enforces auto-termination (`autotermination_max_mins`).

As shipped in `infra/envs/prod/30-databricks-workspace.tfvars`: `job-classic` (job clusters, up to
8 workers) and `lakeflow-connect-gateway` (pipeline compute for the gateways, up to 2 workers). The
deploy and run service principals can use the job and pipeline policies. A classic job references
the policy (`policy_id`, `apply_policy_default_values: true`), as the classic fallback snippet does.

## SQL warehouses: sizing and auto-stop

The [sql-warehouses module](../../infra/modules/workspace/sql-warehouses/main.tf) creates
serverless PRO warehouses with Photon. Serverless starts in seconds, so a short auto-stop costs
almost no latency: `auto_stop_mins` defaults to 10 and the module refuses less than 5 (and so
never "0 = never stop").

| Warehouse | Used by | Prod as shipped | Dev as shipped |
|---|---|---|---|
| `<env>-etl` | SQL file tasks, alerts (`warehouse_id`) | Small, up to 2 clusters, 10 min | Small, up to 2 clusters, 10 min |
| `<env>-adhoc` | analysts, the SQL editor, dashboards (`dashboard_warehouse_id`) | X-Small, up to 2 clusters, 5 min | 2X-Small, 1 cluster, 5 min |
| `<env>-bi` | Power BI and AI/BI dashboards at scale | Medium, up to 4 clusters, 10 min | none |

Size from `v_warehouse_query_stats` (queries, p50 and p95 latency, queueing per day and
warehouse): sustained queueing means more clusters (`max_num_clusters`); slow queries without
queueing mean a larger size, or a fix in the query or the table layout. Change the size in the
environment's `30-databricks-workspace.tfvars`.

## Materialized views: incremental refresh on serverless

A materialized view refreshes incrementally only on serverless compute (classic compute always
recomputes it), which is one more reason the reference pipelines are serverless. What decides it
in this repository:

- **Row tracking on the sources.** `s06_order_lines` enables `delta.enableRowTracking`, so the s07
  gold views over it can refresh incrementally
  ([s07 README](../../src/pipelines/s07_gold/README.md)).
- **Expectations on the streaming tables upstream.** A materialized view that reads a view with
  expectations, or has a `drop` expectation and `NOT NULL` columns, is fully recomputed on every
  refresh; put the rules on the streaming tables upstream ([rules.py](../../src/dataplatform/src/dataplatform/quality/rules.py)).
- **Know which refreshes are full.** The event log records the choice (`planning_information`
  events); window functions refresh incrementally only with `PARTITION BY` (the SCD 2 dimensions
  have it), and `current_date()` outside a `WHERE` on one input forces a full recompute.
- `REFRESH POLICY INCREMENTAL STRICT` makes a refresh fail instead of recomputing fully. The s07
  views keep the default policy (`AUTO`); consider the strict one for large facts where a silent
  full recompute would be a cost incident.

Table maintenance is not a job either: managed tables inherit predictive optimization from their
catalog, and the reference bundle's `reference_table_maintenance` job only reports what it did
([optimize_report.sql](../../src/jobs/sql/optimize_report.sql)).

## Cost views and alerts

| View or alert | Shows |
|---|---|
| `v_cost_daily` | usage and list-price cost (USD) per day, workspace, SKU, Databricks product, workload (job, pipeline, warehouse, cluster), usage policy, run-as identity and the cost tags; 395 days |
| `v_untagged_cost` | the same for usage missing `cost_center`, `domain` or `product`, with the missing tag names |
| `daily_cost` alert | yesterday's total above `daily_cost_threshold` |
| `untagged_cost` alert | yesterday's untagged cost above `untagged_cost_threshold` |
| Cost page of `platform_overview` | trend by product, cost by domain and environment, untagged cost, top untagged workloads |

Cost here is `usage_quantity × list price`: right for trends, shares and alerts, not for invoice
reconciliation (use the Azure cost export). Billing records arrive within about 12 hours, so the
alerts look at yesterday. For example, the month so far by product:

```sql
SELECT domain, product, sum(list_cost) AS list_cost_usd
FROM prod_platform.observability.v_cost_daily
WHERE usage_date >= trunc(current_date(), 'MM')
GROUP BY domain, product
ORDER BY list_cost_usd DESC;
```

Set `daily_cost_threshold` and `untagged_cost_threshold` in the bundle's
[databricks.yml](../../bundles/platform-observability/databricks.yml); the thresholds and the
notification destination are described in [observability](observability.md#alerts-and-notification-destinations).

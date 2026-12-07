# Compute

**Question.** Which compute runs a job task, a pipeline or a SQL statement: serverless, classic job
compute or an all-purpose cluster; which serverless performance mode; and which SQL warehouse type
and size?

**Recommendation.** Serverless by default: jobs with a serverless environment
(`environments[].spec.environment_version`), pipelines with `serverless: true`, SQL on serverless
SQL warehouses per persona. Performance mode `STANDARD` for scheduled batch, `PERFORMANCE_OPTIMIZED`
for jobs whose freshness or latency needs it. Classic job compute only for workloads serverless
cannot run, under a Terraform cluster policy and with the `classic_compute_reason` tag; all-purpose
clusters only for interactive work serverless cannot do, never for scheduled jobs.

## Decision tree

```mermaid
flowchart TD
    Q1{"Is it SQL for dashboards, BI, alerts, SQL tasks or dbt?"}
    Q1 -->|yes| WH["Serverless SQL warehouse of the persona"]
    Q1 -->|no| Q2{"Is it a Lakeflow Connect ingestion gateway?"}
    Q2 -->|yes| GW["Classic, policy lakeflow-connect-gateway"]
    Q2 -->|no| Q3{"Can serverless run it? (see the exceptions below)"}
    Q3 -->|no| Q4{"Scheduled or interactive?"}
    Q4 -->|scheduled| CL["Classic job cluster, policy job-classic, tag classic_compute_reason"]
    Q4 -->|interactive| AP["All-purpose cluster, policy interactive-dedicated (dev)"]
    Q3 -->|yes| Q5{"Does a slower start (minutes) break its freshness or latency target?"}
    Q5 -->|no| STD["Serverless, performance_target STANDARD"]
    Q5 -->|yes| PO["Serverless, performance_target PERFORMANCE_OPTIMIZED"]
```

## Options compared

| Option | Use when | Avoid when | Status |
|---|---|---|---|
| **Serverless jobs and pipelines** (default) | every task and pipeline serverless can run: Python, SQL, pipelines, dbt; no cluster to size, patch or keep warm | R, Scala or RDD APIs, GPUs, init scripts or custom Spark settings; reading a database over plain JDBC with secret-scope credentials (serverless reaches databases through Unity Catalog connections) | GA |
| **Performance mode `STANDARD`** (template default) | scheduled batch, backfills and one-time loads whose runs still meet their completion and freshness targets with a start of a few minutes | interactive runs; jobs that run every few minutes; triggered jobs whose point is prompt processing | GA |
| **Performance mode `PERFORMANCE_OPTIMIZED`** | latency-sensitive jobs; file arrival or table update jobs that must process new data promptly; short frequent jobs; development feedback | scheduled batch that meets its targets in standard mode (more DBUs for the same work) | GA |
| **Classic job compute** (job cluster) | the exception list above, and the Lakeflow Connect gateway, which runs on classic compute in the workspace VNet | anything serverless can run: VMs to size and patch, start-up and idle time you pay for | GA |
| **All-purpose cluster** | interactive work serverless cannot do (ML, R, Scala RDD) in dev | scheduled jobs: all-purpose compute is billed at a higher rate than job compute and stays up between runs | GA |
| **Serverless SQL warehouse** (PRO, Photon) | SQL tasks, alerts, dbt, AI/BI dashboards, Power BI, analysts' queries: starts in seconds, scales out by Intelligent Workload Management | Python or Spark workloads | GA |
| **Pro or classic SQL warehouse** | serverless is not available in the region, or the warehouse needs custom networking | every region where serverless is available | GA |

## In this template

**Serverless jobs and pipelines.** Jobs declare a serverless environment with
`environment_version: ${var.serverless_environment_version}` (`"6"`) and
`performance_target: ${var.performance_target}` (`STANDARD`), both defined in
[variables.yml](../../bundles/_shared/variables.yml); see
[reference_e2e](../../bundles/reference/resources/reference_e2e.job.yml). The conformance check
refuses a job with serverless tasks (a pipeline task included) that lacks `performance_target`;
jobs with only SQL warehouse tasks or only classic clusters need none. Every pipeline sets
`serverless: true`, for example
[s01_files.pipeline.yml](../../bundles/reference/resources/s01_files.pipeline.yml). A serverless
pipeline runs in the performance mode of the job that starts it, so the reference pipelines run in
`STANDARD` when their jobs start them. Override the variable per target
(`targets.<target>.variables.performance_target`), not at the top of a product's `databricks.yml`
([bundles README](../../bundles/README.md#variable-precedence)).

**Classic.** The [classic fallback snippet](../../bundles/_shared/resource-library/resources/classic_fallback.job.yml)
and the [JDBC extract job](../../bundles/reference-sources/resources/s02_jdbc_extract.job.yml) use
a job cluster under the `job-classic` policy with `data_security_mode: DATA_SECURITY_MODE_DEDICATED`
and the `classic_compute_reason` tag.
[check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py) fails a job or pipeline
on classic compute without that tag (gateways excepted), and rejects `clusters` and
`instance_pools` in bundles. The
[gateway snippet](../../bundles/_shared/resource-library/resources/lakeflow_connect_gateway.pipeline.yml)
uses the `lakeflow-connect-gateway` policy.

**Policies.** Terraform layer 30 creates the policies
(module [cluster-policies](../../infra/modules/workspace/cluster-policies/main.tf)): allowed VM
sizes, a worker cap, auto-termination, Unity Catalog access modes only, fixed cost tags. The
environments define `job-classic` and `lakeflow-connect-gateway`; dev also has
`interactive-dedicated` (all-purpose, one cluster per user, auto-termination at most 60 minutes) in
[dev 30-databricks-workspace.tfvars](../../infra/envs/dev/30-databricks-workspace.tfvars).

**SQL warehouses.** Layer 30 creates serverless PRO warehouses with Photon
(module [sql-warehouses](../../infra/modules/workspace/sql-warehouses/main.tf)), one per persona;
the module refuses an auto-stop under 5 minutes and a warehouse without a `cost_center` tag. Bundles
look them up by name (`warehouse_id`, `dashboard_warehouse_id` in
[variables.yml](../../bundles/_shared/variables.yml)).

| Warehouse | Used by | dev | test | prod |
|---|---|---|---|---|
| `<env>-etl` | SQL tasks, alerts, dbt (engineers, run and deploy SPs) | Small, 1–2 clusters | Small, 1–2 | Small, 1–2 |
| `<env>-adhoc` | analysts, SQL editor, dashboards | 2X-Small, 1 cluster, stop after 5 min | 2X-Small, 1, 5 min | X-Small, 1–2, 5 min |
| `<env>-bi` | Power BI and AI/BI dashboards for consumers | — | — | Medium, 1–4, 10 min |

Sizes are starting points, set in the environment's
[30-databricks-workspace.tfvars](../../infra/envs/prod/30-databricks-workspace.tfvars). Size up
(`cluster_size`) when single queries are slow or spill to disk; raise `max_num_clusters` when
queries queue. `v_warehouse_query_stats` of
[platform-observability](../../bundles/platform-observability/README.md) shows latency and queueing
per warehouse and day.

## Costs and pitfalls

- A pipeline update started by hand (Start on the pipeline page) runs performance optimized; a
  pipeline on the built-in continuous mode always does. Run it from a job to choose the mode
  ([Triggers](triggers.md)).
- A job without `performance_target` runs performance optimized, the platform default, which is
  why the conformance check requires the field on every job with serverless tasks.
- Incremental refresh of materialized views needs serverless; classic compute recomputes them in
  full (design §6.1).
- The serverless environment version (`6`: Python 3.12, Databricks Connect 19) is supported until
  2029-09; upgrade deliberately, in dev first.
- Serverless usage records carry only the tags of the usage policy ([PUBLIC PREVIEW]
  `budget_policy_id`, empty by default), not the mandatory tags of the job or pipeline
  (`presets.tags` in [targets.yml](../../bundles/_shared/targets.yml)); the cost views of
  platform-observability attribute the usage through the job's or pipeline's tags in
  `system.lakeflow`. See [Cost controls](../operations/cost-controls.md).

## Related

- [Pipeline, job or dbt](orchestration.md), [Triggers](triggers.md)
- [Networking](../architecture/networking.md) (why the gateway and JDBC jobs need the VNet)
- Official documentation:
  [serverless performance modes](https://learn.microsoft.com/en-us/azure/databricks/compute/serverless/performance-modes),
  [SQL warehouse types](https://learn.microsoft.com/en-us/azure/databricks/compute/sql-warehouse/warehouse-types),
  [SQL warehouse sizing and scaling](https://learn.microsoft.com/en-us/azure/databricks/compute/sql-warehouse/warehouse-behavior)

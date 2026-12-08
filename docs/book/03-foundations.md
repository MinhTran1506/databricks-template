# Chapter 3: Foundations primer

## What you'll learn

- The Unity Catalog objects the repository uses, from the metastore down to tables and volumes, and
  how they reach the company's storage without keys.
- Why every table is a managed Delta table with `CLUSTER BY AUTO`, and what predictive optimization
  does for you.
- How the medallion layers map onto the schemas and table types of this repository.
- The difference between Lakeflow Jobs and Lakeflow Spark Declarative Pipelines, and the dataset
  types a pipeline can declare.
- The compute options (serverless, classic, SQL warehouses) and when the repository uses each.

This chapter explains only the concepts the repository depends on. If you already know Databricks,
skim the headings and the "In this repository" notes, then move on to [Chapter 4](04-infrastructure.md).

## Unity Catalog

### The object hierarchy

Unity Catalog organises everything in a three-level namespace under a **metastore**. A table is
always addressed as `catalog.schema.table`, so `prod_sales.silver.orders` is the table `orders` in
the schema `silver` of the catalog `prod_sales`.

```mermaid
flowchart TB
  ms[("Metastore<br/>one per region")]
  ms --> cat["Catalog<br/>prod_sales"]
  ms --> cred["Storage credential<br/>prod_access_connector"]
  ms --> conn["Connection<br/>(Lakehouse Federation, Lakeflow Connect)"]
  cred --> loc["External locations<br/>prod_landing, prod_uc_managed"]
  cat --> sch["Schema<br/>silver"]
  cat --> land["Schema<br/>landing"]
  sch --> tbl["Tables, views,<br/>materialized views, metric views"]
  land --> vol["Volumes<br/>landing.crm (files)"]
  conn --> fcat["Foreign catalog<br/>prod_synapse_dw"]
```

| Object | What it is | In this repository |
|---|---|---|
| Metastore | the top-level container of a region; holds catalogs, credentials and connections | one per region, created by Azure, which also attaches every new workspace of the region to it; layer 20 looks it up |
| Catalog | the first level of the namespace, usually a unit of ownership and isolation | `<env>_<domain>` per business domain, `<env>_platform`, `<env>_reference` (dev and test) |
| Schema | the second level, a group of tables, views and volumes | one per medallion layer: `bronze_<source>`, `silver`, `gold`, `ops`, `landing` |
| Table | data stored as Delta Lake files | managed tables, written by pipelines and jobs |
| View, materialized view, metric view | logic over tables: evaluated at read time, stored and refreshed, or governed measures | gold views and materialized views, the observability views, `sales_metrics` |
| Volume | a governed folder of files, addressed as `/Volumes/<catalog>/<schema>/<volume>/` | the landing volumes where source files arrive |
| Storage credential | a cloud identity Unity Catalog uses to reach storage | the access connector's managed identity, one per environment |
| External location | a storage path plus the credential that may access it | the landing container and the managed-storage container of each environment |
| Connection and foreign catalog | credentials to an external database, and a catalog that reads it in place | declared in layer 30 (`connections`, `foreign_catalogs`; none by default), for example Synapse read in place during the migration; Lakeflow Connect sources |
| Service credential | a cloud identity for services other than storage | Event Hubs access for the streaming scenario (s04) |

Terraform creates all of these except the tables, views and product volumes, which the pipelines
and bundles create ([Chapter 4](04-infrastructure.md) and the [Unity Catalog architecture page](../architecture/unity-catalog.md)).

### Storage without keys

Unity Catalog never hands storage keys to code. Instead, Terraform creates an **access connector**:
an Azure managed identity with roles on the environment's two storage accounts, the lake (landing
files) and the Unity Catalog account (managed tables). Unity Catalog registers it as a storage
credential and uses it on the reader's behalf, after checking the reader's own grants. A query that
reads a table needs `SELECT` on the table; Unity Catalog does the rest.

This is why nothing in the repository mounts storage, reads `abfss://` paths with an account key,
or uses `dbfs:/` paths: files are read through volumes (`/Volumes/...`) and tables through their
names. The `hive_metastore` catalog, the pre-Unity Catalog metastore of every workspace, is not
used at all.

### Grants and bindings

Access is granted on objects to groups and service principals, and flows downwards: `USE CATALOG`
on a catalog and `USE SCHEMA` on a schema let a principal see inside them, `SELECT` allows reading,
`MODIFY` writing, `CREATE TABLE` creating. A grant on a schema applies to every table in it, now
and later. Layer 30 writes the grants for each domain as code: engineers write in dev and read in
test and prod, analysts read gold, the run service principal reads and writes.

On top of grants, each catalog is in `ISOLATED` mode and **bound** to its own environment's
workspace, so a grant alone is never enough to reach production data from dev. [Chapter 12](12-governance-security.md) covers
the access model in full.

### Managed tables, liquid clustering and predictive optimization

Every table is a **managed table**: Unity Catalog decides where its files live (under the catalog's
managed storage) and manages their lifecycle. Tables are stored in the **Delta Lake** format, which
adds transactions, time travel and `MERGE` on top of Parquet files.

Three settings come with that choice:

- **`CLUSTER BY AUTO`** turns on *automatic liquid clustering*: Databricks chooses the clustering
  keys from the queries it observes, and changes them when the queries change. Python datasets pass
  `cluster_by_auto=True`; SQL tables say `CLUSTER BY AUTO`. You do not choose partition columns.
- **Predictive optimization** is enabled on every catalog by Terraform. Databricks then runs the
  maintenance (compaction with `OPTIMIZE`, clean-up of old files with `VACUUM`, statistics) when it
  pays off, so there is no maintenance job to schedule.
- **No partitioning.** Databricks recommends liquid clustering for all new tables and no
  partitioning for tables under 1 TB. Partitioned tables appear only when migrated as they are.

Why not choose clustering keys yourself? You can, with `CLUSTER BY (order_date, outlet_id)`, and it
is right for a large table whose filters are known and stable. Automatic clustering is the default
because most teams do not know their access paths in advance, and the keys adapt as reports change.
The [table layout guide](../decisions/table-layout.md) compares the options.

!!! note "The code differs from the table layout guide"
    The guide says every Python dataset passes `cluster_by_auto=True`. In the example product
    `bundles/sales/orders`, only silver does: the bronze streaming table and the gold materialized
    view set no clustering, and so do the Auto Loader bronze and the gold of the data-product
    template. Add `cluster_by_auto=True` to them when you build on them.

## The medallion layers in this repository

The **medallion architecture** organises data in layers of increasing quality. The repository
gives each layer a schema, a dataset type and a set of rules.

```mermaid
flowchart LR
  land[("landing volumes<br/>files as delivered")] --> bronze[("bronze_&lt;source&gt;<br/>streaming tables:<br/>as received + audit columns")]
  src[("databases, APIs,<br/>event streams")] --> bronze
  bronze --> silver[("silver<br/>typed, deduplicated,<br/>validated, conformed")]
  silver --> gold[("gold<br/>dimensions, facts,<br/>aggregates, metric views")]
  gold --> readers["SQL warehouse:<br/>Power BI, dashboards, Genie"]
  bronze -.->|"rejected rows"| quarantine[("quarantine tables")]
  silver -.-> ops[("ops<br/>event logs, run audit")]
```

| Layer | Schema | Typical dataset | Rules |
|---|---|---|---|
| Landing | `landing` (volumes) | files | written by sources or ADF; read-only to pipelines |
| Bronze | `bronze_<source>` | streaming table | data as received, append-only, plus audit columns such as `_ingested_at` and `_source_file`; unparseable values kept in `_rescued_data` |
| Silver | `silver` | streaming table (often an `AUTO CDC` target) or materialized view | typed, deduplicated, one row per business key (or a history of versions), data quality expectations, quarantine for rejected rows |
| Gold | `gold` | materialized view, view, metric view | business models: star schemas, aggregates, governed measures |
| Operations | `ops` | tables written by the platform | pipeline event logs, run audit, maintenance reports |

Keeping bronze as received means you can always rebuild silver and gold from it, with new rules,
without asking the source again. The [medallion page](../architecture/medallion.md) lists which
reference scenario implements which layer; Chapters 8 to 10 follow data through them.

## Lakeflow Jobs and Lakeflow Spark Declarative Pipelines

Two services do the work, and the difference between them is the most important design idea in the
repository.

```mermaid
flowchart TB
  subgraph job["Lakeflow Job: when and in what order"]
    trig["Trigger: schedule, file arrival,<br/>table update, manual"]
    t1["pipeline_task"]
    t2["spark_python_task"]
    t3["sql_task"]
    trig --> t1 --> t2 --> t3
  end
  subgraph pipe["Lakeflow Spark Declarative Pipeline: what the tables are"]
    st[("streaming tables")]
    mv[("materialized views")]
    st --> mv
  end
  t1 -->|"starts an update"| pipe
```

### Pipelines declare tables

A **Lakeflow Spark Declarative Pipeline** (formerly Delta Live Tables) is a set of dataset
definitions. You declare *what* each table contains, as a query, and the engine works out the order,
the incremental processing, the retries and the infrastructure. Running a pipeline is called an
**update**: it brings every dataset up to date.

The example product's bronze table, from
`bundles/sales/orders/src/pipeline/transformations/bronze.py`:

```python
from pyspark import pipelines as dp
from pyspark.sql import functions as F

# `spark` is provided by the pipeline runtime. Settings come from the pipeline `configuration`.
BRONZE_SCHEMA = spark.conf.get("bronze_schema")  # noqa: F821
LANDING_PATH = spark.conf.get("landing_path")  # noqa: F821
SOURCE_FORMAT = spark.conf.get("source_format")  # noqa: F821


@dp.table(
    name=f"{BRONZE_SCHEMA}.orders",
    comment="orders records from crm as received, one row per record and load.",
)
def bronze():
    reader = (
        spark.readStream.format("cloudFiles")  # noqa: F821
        .option("cloudFiles.format", SOURCE_FORMAT)
        .option("cloudFiles.inferColumnTypes", "true")
    )
```

- `from pyspark import pipelines as dp` is the current pipeline API. Older code uses `import dlt`;
  the repository never does.
- `spark.conf.get("bronze_schema")` reads a value from the pipeline's `configuration`, which the
  bundle fills from its variables. That is how one source file serves dev, test and prod.
- `@dp.table` over a function that returns a **streaming** read (`readStream`) declares a
  **streaming table**: each new input row is processed once. `cloudFiles` is Auto Loader, which
  tracks the files it has read ([Chapter 8](08-ingestion.md)).

The gold table of the same product is a **materialized view**, declared with
`@dp.materialized_view` over a batch read (`spark.read.table("orders")`). A materialized view
always equals the result of its query; on serverless, the engine refreshes it incrementally when it
can instead of recomputing it all.

The dataset types a pipeline can declare, and when to use each:

| Dataset | Use it for | Avoid it for |
|---|---|---|
| Streaming table | bronze from files, events or connectors; `AUTO CDC` targets | joins and aggregates that must reflect changed inputs |
| Materialized view | gold: dimensions, facts, aggregates; full re-reads of small federated sources | append-only raw ingestion |
| View, metric view | logic evaluated at read time; governed measures | heavy logic that every reader recomputes |
| Temporary view (inside a pipeline) | renaming and filtering before `AUTO CDC`, shared inputs | anything read outside the pipeline |
| Delta table written by a job | targets of a `MERGE` from a job, backfill windows, control and audit tables | tables a pipeline could own |

The [dataset types guide](../decisions/dataset-types.md) has the decision tree.

### Jobs decide when and in what order

A **Lakeflow Job** is the orchestrator: a graph of **tasks** with a trigger, retries, timeouts,
notifications and parameters. A task can start a pipeline update (`pipeline_task`), run a Python
file (`spark_python_task`), a SQL file on a warehouse (`sql_task`), a dbt project (`dbt_task`),
another job (`run_job_task`), loop over inputs (`for_each_task`) or branch (`condition_task`).
The trigger is a schedule, a file arrival in a folder, an update of upstream tables, or none
(manual runs); the [triggers guide](../decisions/triggers.md) says which to choose and why
pipelines here run triggered rather than continuously.

The rule the repository follows: **tables are built by pipelines, and jobs orchestrate them.** A job
writes tables itself only where a pipeline cannot: a JDBC extract with a watermark, a `MERGE` into
a table other writers touch, a backfill, a reconciliation, a call with side effects outside the
platform. The [orchestration guide](../decisions/orchestration.md) compares pipelines, jobs and dbt.

!!! warning "Pitfall"
    Older examples on the internet use `import dlt`, `APPLY CHANGES INTO`, `CREATE LIVE TABLE`,
    `CREATE STREAMING LIVE TABLE` and the `LIVE.` prefix. They are the legacy names of the same
    features: write `from pyspark import pipelines as dp`, `AUTO CDC`,
    `CREATE OR REFRESH MATERIALIZED VIEW`, `CREATE OR REFRESH STREAMING TABLE` and plain table
    names instead.

## Compute

### Serverless jobs and pipelines

Every pipeline in the repository sets `serverless: true`, except the Lakeflow Connect ingestion
gateways (below), and every job task runs on serverless compute unless it says otherwise. There is no cluster to size, patch or keep warm. Two settings
shape a serverless job, as in `bundles/reference/resources/s05_merge.job.yml`:

```yaml
environments:
  - environment_key: default
    spec:
      environment_version: ${var.serverless_environment_version}
      dependencies:
        - ../../../src/dataplatform/dist/*.whl
performance_target: ${var.performance_target}
```

- The **environment** fixes the Python version and libraries. `environment_version` comes from a
  shared bundle variable (`"6"`, Python 3.12) and `dependencies` installs the `dataplatform` wheel
  that the bundle builds (Chapters 5 and 6).
- **`performance_target`** chooses between `STANDARD` (lower cost, a start of a few minutes; the
  default for scheduled batch) and `PERFORMANCE_OPTIMIZED` (fast start, higher cost; for
  latency-sensitive work).

!!! warning "Pitfall"
    A job with serverless tasks and no `performance_target` runs in `PERFORMANCE_OPTIMIZED` mode,
    the more expensive one. The conformance check (`ci/scripts/check_bundle_conformance.py`)
    refuses such a job, so set `performance_target: ${var.performance_target}` on every job you
    write.

### Classic compute

Classic compute means virtual machines in the workspace's own VNet. The repository uses it only
where serverless cannot run the workload:

- the **Lakeflow Connect ingestion gateway**, which must reach on-premises databases privately;
- the **JDBC extract** of scenario s02, because a JDBC URL with credentials from the secret scope
  does not run on serverless, which reaches databases only through Unity Catalog connections;
- code that needs R, Scala RDD APIs, GPUs or init scripts.

Classic job clusters must use a **cluster policy** that Terraform creates, which fixes the node
types, the runtime and the tags, and must carry a `classic_compute_reason` tag. The resource
library shows the pattern in `bundles/_shared/resource-library/resources/classic_fallback.job.yml`.
All-purpose clusters (interactive clusters that stay up between uses) are for interactive work in
dev only.

### SQL warehouses

A **SQL warehouse** is compute for SQL: SQL tasks, alerts, dashboards, dbt, analysts' queries and
Power BI. Layer 30 creates serverless warehouses per environment, one per persona:

| Warehouse | For | Who can use it (prod example) |
|---|---|---|
| `<env>-etl` | SQL tasks and alerts of jobs (bundle variable `warehouse_id`) | data engineers |
| `<env>-adhoc` | queries in the SQL editor; the bundles' dashboards (`dashboard_warehouse_id`) | engineers and analysts |
| `prod-bi` (prod only) | Power BI and consumers' dashboards | analysts |

Separate warehouses keep a heavy report from slowing an ETL task down, and make cost per persona
visible. Each stops automatically after a few idle minutes (10 by default). Bundles find a
warehouse by name with a variable *lookup*, so no warehouse ID is written anywhere ([Chapter 6](06-bundles.md)). The
[compute guide](../decisions/compute.md) covers the sizes and the alternatives.

## Key takeaways

- Unity Catalog addresses everything as `catalog.schema.object` under one metastore per region.
  The repository uses catalogs per environment and domain, schemas per layer, volumes for files,
  and storage credentials and connections instead of keys.
- Tables are managed Delta tables with automatic liquid clustering, maintained by predictive
  optimization; nothing is partitioned or maintained by hand.
- Medallion layers map to schemas: landing volumes, `bronze_<source>` streaming tables, `silver`,
  `gold` and `ops`.
- Pipelines declare tables (streaming tables, materialized views, views); jobs orchestrate tasks
  and pipelines. Jobs write tables only where a pipeline cannot.
- Serverless is the default for jobs, pipelines and SQL; classic compute is the governed exception
  for private network access and unsupported code; set `performance_target` on every job.
- Next, [Chapter 4](04-infrastructure.md) shows how Terraform builds the platform these objects live in.

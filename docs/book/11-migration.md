# Chapter 11: Migrating from ADF and Synapse

## What you'll learn

- Why the migration moves in **waves**, and the seven steps every wave goes through, from the
  inventory to the decommission.
- How the inventories are built from the factory and the dedicated SQL pool, and how they decide
  what goes into a wave.
- How ADF pipelines are converted by pattern, and how the **hybrid phase** lets ADF call migrated
  Databricks jobs for a while.
- How Synapse T-SQL is converted: Lakebridge for the first pass, then a review against tested
  examples of the differences that still run but return other results.
- How the parallel run, the Power BI switch, the cutover, the rollback window and the decommission
  fit together, and which parts of the toolkit have not yet met a real factory or pool.

The [introduction](00-introduction.md) described where the platform comes from: Azure Data Factory
(ADF) pipelines loading a Synapse dedicated SQL pool, read by Power BI. This chapter is about
leaving it. Two folders hold the material: `migration/`, the toolkit (scripts, templates, examples
and the reconciliation bundle), and `docs/migration/`, the guides. The
[migration overview](../migration/index.md) maps one to the other. This chapter tells the story in
order and links to the guides for the detail. It does not repeat their mapping tables. The how-to
guides [migrate an ADF pipeline](../how-to/migrate-adf-pipeline.md) and
[migrate a Synapse stored procedure](../how-to/migrate-synapse-procedure.md) take one object each
from start to finish, and so does [Chapter 15](15-walkthroughs.md).

## Waves, not a big bang

A **wave** is one domain's share of the old platform: its ADF pipelines, Synapse tables and
procedures, and the Power BI reports on them. It is small enough to run on both platforms at once,
to compare, and to switch back if something is wrong. The inventory guide's example is
`wave_01_sales`: orders and invoices, and the daily sales reporting on them. Later waves go faster,
because the patterns are already proven.

Why not move everything at once? A big-bang cutover has one date on which every report must be
right, and no way back after it. A wave has its own parallel run, its own proof that the numbers
agree, and its own rollback window, so a mistake affects one domain for a few days. The price is a
period in which two platforms run and are paid for. Each wave keeps that period short.

Every wave goes through the same seven steps ([phased approach](../migration/phased-approach.md)):

| Step | What happens | Done when |
|---|---|---|
| 1. Assess | inventories, complexity, wave plan | every object has a wave (or `out of scope`) and an owner |
| 2. Convert | pipelines and SQL rewritten, reviewed, in bundles | the wave's bundles validate and their tests pass in CI |
| 3. Land data | sources ingested directly, history copied once | the wave's tables load in test and prod |
| 4. Read through | Synapse tables readable from Databricks | the foreign catalog answers queries |
| 5. Parallel run and reconcile | both platforms load the same data, every table compared | every table passes for the agreed number of consecutive runs |
| 6. Switch Power BI | semantic models read the lakehouse | report owners sign off |
| 7. Decommission | the wave's ADF and Synapse objects removed | the inventories say `decommissioned` |

One wave over time, with the milestone columns of `migration/inventory/waves.csv` (`start`,
`parallel_run_start`, `cutover_date`, `decommission_date`). The durations are an illustration, not
a plan:

```mermaid
gantt
  title One wave over time (illustration)
  dateFormat YYYY-MM-DD
  axisFormat %b
  section Build
  Assess and plan : a1, 2027-01-04, 21d
  Convert and review : a2, after a1, 42d
  Land data and copy history : a3, after a2, 21d
  section Prove
  Parallel run and reconcile : p1, after a3, 28d
  section Switch
  Cutover : milestone, c1, after p1, 0d
  Hold period with rollback : h1, after p1, 28d
  section Retire
  Decommission : milestone, d1, after h1, 0d
  section Orchestration
  ADF calls the migrated jobs : hy, after a2, 49d
```

The bar at the bottom is the **hybrid phase**, explained below. ADF can keep starting the migrated
jobs until the cutover gives them their own schedules.

## Step 1: Assess

### Five inventories

`migration/inventory/` holds five CSV templates, one row per object
([inventory guide](../../migration/inventory/README.md)). Scripts fill the first columns, and
people fill the last ones (`wave`, `owner`, `status`, `notes` and the target columns):

| File | One row per | Filled by |
|---|---|---|
| `adf_pipelines.csv` | ADF pipeline | `migration/adf/scripts/adf_inventory.py` |
| `synapse_objects.csv` | Synapse table, view, procedure, function | `migration/synapse/scripts/inventory.sql` |
| `sources.csv` | source system | the platform team, from the linked services and interviews |
| `powerbi_datasets.csv` | Power BI semantic model | the BI team |
| `waves.csv` | wave | the migration lead |

`status` has the same values in every file: `not started`, `converting`, `parallel run`,
`reconciled`, `cut over`, `decommissioned`, or `out of scope` with the reason. Together the files
are the migration's progress report. Keep them where the whole team can edit them, such as a shared
drive, a SharePoint list or a Delta table, and not only in Git.

### The ADF inventory

`adf_inventory.py` reads the factory as JSON. You give it either the Git folder of the factory's
collaboration branch or an ARM export (`ARMTemplateForFactory.json`). It needs no access to Azure,
and it uses only the Python standard library:

```bash
python migration/adf/scripts/adf_inventory.py <factory folder | ARMTemplateForFactory.json> --output adf_pipelines.csv
```

For each pipeline it walks the activities, including those nested in ForEach, If Condition, Switch
and Until. It records the datasets, linked services, integration runtimes and triggers, and it adds
two judgements, a complexity class and a suggested Databricks target. The complexity rule is short
enough to quote:

```python
def _complexity(types: set[str], count: int, depth: int, uses_data_flow: bool) -> str:
    """complex: a data flow, an activity to rewrite or unknown, nesting depth 3+, or more than 15
    activities; medium: nesting depth 2, more than 5 activities, or branching activities (Web,
    Until, Switch, variables); simple otherwise."""
    unknown = bool(types - ACTIVITY_TARGETS.keys())
    if uses_data_flow or unknown or types & _REWRITE or depth >= 3 or count > 15:
        return "complex"
    if depth == 2 or count > 5 or types & _BRANCHING:
        return "medium"
    return "simple"
```

- An activity type the script has no target for (`unknown`), or one that must be rewritten by hand
  (`_REWRITE`), makes the pipeline `complex`. So do a mapping data flow, a nesting depth of 3 or
  more, and more than 15 activities. Depth 1 is the top level of the pipeline, so depth 3 means an
  activity inside a container inside a container.
- Branching activities (Web, Until, Switch, variables), depth 2 (one level of nesting, such as a
  ForEach with activities inside) and more than five activities make it `medium`.
- The suggested target uses the wording of the [ADF mapping](../migration/adf-mapping.md).
  `tests/unit/test_adf_inventory.py` runs the script on the example factory in
  `migration/adf/examples/factory` and checks that each pipeline gets the equivalent the examples
  name.

The classes are a starting point for sizing. A `simple` pipeline that copies a billion rows over a
self-hosted runtime is still a lot of work: the `integration_runtimes` column (`ir_*`, self-hosted)
shows which sources are on premises.

### The Synapse inventory

`inventory.sql` is one read-only query over the pool's catalog views and DMVs. It returns one row
per table, external table, view, materialized view, procedure and function, with the distribution,
the hash columns, the index type, the row count, the size and the number of lines of code. Sort by
`definition_lines` and `row_count`. Long procedures set the conversion effort, and large tables
set the cost of copying and reconciling.

!!! warning "Pitfall"
    Run `inventory.sql` from SQL Server Management Studio or the VS Code mssql extension, signed in
    with Microsoft Entra ID, and save the result grid as CSV. `sqlcmd` output is not CSV: it adds a
    line of dashes and a row-count footer, and it leaves values unquoted. The file's header has the
    details, including why the sizes of replicated tables and materialized views need a second look.

### Lakebridge Analyzer

[Lakebridge](https://databrickslabs.github.io/lakebridge/) is the Databricks Labs migration
toolkit. Its **Analyzer** reads the exported code (Synapse SQL scripts, the factory, SSIS packages)
and writes an Excel report of objects, statements and complexity per file:

```bash
databricks labs lakebridge analyze \
  --source-directory <exported code> \
  --report-file <reports>/lakebridge-analyzer-results.xlsx \
  --generate-json true
```

Use it together with the inventories: the scripts count what exists and how it is wired, and the
Analyzer measures how hard the code is. The CLI asks for the source technology. The values that
`--source-tech` accepts are not documented, so answer the prompt rather than passing the flag, and
run it once per technology. The [Lakebridge page](../../migration/lakebridge/README.md) covers
installation (Python, Java 21 or later for the Morpheus transpiler, a CLI signed in to a **dev**
workspace).

### Choosing the waves

Group objects by domain and by dependency. A wave that needs another wave's tables (`depends_on`
in `waves.csv`) cuts over after it. A good first wave is one domain with few sources, a handful of
reports and report owners who will take part. Copy
[wave-plan.md](../../migration/inventory/wave-plan.md) for each wave. Its sections follow the seven
steps, from scope and dependencies to the decommission.

## Step 2a: Convert ADF pipelines by pattern

### Movement and orchestration split

An ADF pipeline does two jobs at once: it moves data (Copy, data flows) and it orchestrates
(triggers, control flow, dependencies). On Databricks those jobs belong to different tools:

```mermaid
flowchart LR
  subgraph adf["An ADF pipeline"]
    copy["Copy activity"]
    df["mapping data flow"]
    ctl["control flow:<br/>ForEach, If, Lookup, Web"]
    trg["trigger"]
    ls["linked services,<br/>integration runtimes"]
  end
  subgraph dbx["Databricks"]
    ing["ingestion: Lakeflow Connect,<br/>Auto Loader, JDBC job"]
    sdp["pipeline: silver and gold"]
    job["Lakeflow job: tasks, condition,<br/>for_each, notifications"]
    jtr["job schedule or trigger"]
    uc["Unity Catalog connections,<br/>external locations, Key Vault scope"]
  end
  copy --> ing
  df --> sdp
  ctl --> job
  trg --> jtr
  ls --> uc
```

So **convert the pattern, not the activities**. Most pipelines follow one of a few patterns, and
the repository already has a tested equivalent for each. A Copy into a staging folder followed by
a Synapse load does not become two Databricks steps. It becomes one ingestion pipeline that writes
bronze directly. The example factory, `migration/adf/examples/factory`, has one pipeline per
pattern, and the [ADF examples page](../../migration/adf/README.md#examples) pairs each one with its
equivalent:

| ADF pattern | Becomes | Book chapter |
|---|---|---|
| Lookup watermark, Copy changed rows, procedure saves the watermark | Lakeflow Connect, or the JDBC watermark job (s02) | [Chapter 8](08-ingestion.md) |
| storage event trigger, Copy the landing folder | Auto Loader pipeline (s01) with a file arrival trigger | [Chapter 8](08-ingestion.md) |
| Lookup control table, ForEach table, child pipeline | metadata-driven pipeline (s08) | [Chapter 8](08-ingestion.md) |
| mapping data flow that types and deduplicates | pipeline with `AUTO CDC` (s06) | [Chapter 9](09-transformation.md) |
| tumbling window trigger, Synapse script per window | backfill job (s09) | [Chapter 10](10-quality-backfill-reconciliation.md) |
| schedule, Execute Pipeline, If Condition, Web alert | multi-task job with a condition task and notifications | [Chapter 3](03-foundations.md) |

Everything else (each activity, trigger, parameter, linked service and integration runtime) has a
row in the [ADF mapping](../migration/adf-mapping.md). A few rules of thumb from it:

- Pipeline parameters become **job parameters**, and global parameters become **bundle variables**
  that are set per target ([Chapter 6](06-bundles.md)).
- Linked services become Unity Catalog **connections**, **external locations** and **service
  credentials**, declared in Terraform layer 30 ([Chapter 4](04-infrastructure.md)). Secrets stay in Key Vault.
- A self-hosted integration runtime becomes the Lakeflow Connect gateway, or classic compute in
  the workspace's network. Both reach on-premises sources over ExpressRoute or VPN.
- `Wait`, `Validation` and most `Until` loops disappear: triggers and task dependencies do the
  waiting.

!!! warning "Pitfall"
    Some ADF habits have no direct equivalent. ExecutePipeline with *wait on completion* turned off
    has none: start the other job from a trigger instead. Jobs have no loop, so an `Until` becomes a
    bounded poll inside a Python task, or better a file arrival or table update trigger. A
    `Lookup` that feeds a `for_each` task through a SQL task's output is limited to 1,000 rows and
    48 KB. Larger lists belong in a table that the loop's code reads.

### The hybrid phase

Orchestration often moves last. A factory's schedules and cross-pipeline dependencies are woven
together, and a wave may want to switch its processing before it can unpick them. For that time,
ADF keeps its triggers and calls the migrated job with the **Databricks Job activity**, from
`pl_hybrid_run_databricks_job.json`:

```json
{
    "name": "RunMigratedJob",
    "type": "DatabricksJob",
    "dependsOn": [],
    "linkedServiceName": {
        "referenceName": "ls_databricks_jobs",
        "type": "LinkedServiceReference"
    },
    "typeProperties": {
        "jobId": "<<FILL_ME>>",
        "jobParameters": {
            "run_date": {
                "value": "@formatDateTime(pipeline().TriggerTime, 'yyyy-MM-dd')",
                "type": "Expression"
            }
        }
    }
}
```

- `"type": "DatabricksJob"` runs an existing Lakeflow job by its ID. The job runs as it would on
  its own: on serverless, as its run service principal, with its own retries and notifications.
  ADF does not define the compute.
- `jobParameters` become the job's parameters. Here ADF's trigger time becomes `run_date`, the way
  an ADF expression used to feed an activity.
- The linked service `ls_databricks_jobs` uses `"authentication": "MSI"` and the workspace's
  `workspaceResourceId`, so the factory signs in with its **managed identity**. No token is
  stored.
- `jobId` is `<<FILL_ME>>` because every deployment target deploys its own copy of the job, with
  its own ID. Set it per environment in the factory's CI/CD (an ARM template parameter override or a
  global parameter), not by editing the pipeline.

```mermaid
sequenceDiagram
  participant T as ADF trigger
  participant P as ADF pipeline
  participant W as Databricks Jobs API
  participant J as job run
  T->>P: scheduled start
  P->>W: run job by ID with run_date<br/>(factory managed identity)
  W->>J: start run as the run service principal
  J-->>W: tasks finish
  P->>W: wait for the run to end
  W-->>P: success or failure
  Note over T,J: at cutover the job gets its own schedule<br/>and the ADF trigger is stopped
```

The Databricks Job activity has no preview label on Microsoft Learn. The hybrid phase is a bridge,
not a target. Retire the ADF call when the job reconciles and the wave's reports are switched,
when nothing else in ADF depends on the pipeline, when the job has its own schedule, notifications
and run-as service principal, and when the on-call team watches the job runs rather than the ADF
monitor ([the hybrid phase](../migration/phased-approach.md#the-hybrid-phase)).

!!! warning "Pitfall"
    The factory's managed identity needs to exist in Databricks and needs the right to run the job.
    Register it in Terraform layer 20 by adding it to `additional_service_principals`, which is
    empty in every environment's tfvars ([access model](../governance/access-model.md)). The shared bundle permissions
    (`bundles/_shared/permissions.yml`) do not let it run jobs, though: in prod only the platform
    admins and the deploy service principal can. Give the identity `CAN_MANAGE_RUN` on each job it
    calls, as a `permissions` entry on that job resource, and remove the entry when the hybrid phase
    ends. Without it, the activity fails with a permission error on its first run.

!!! note "The docs differ on when the ADF objects go"
    The [ADF mapping](../migration/adf-mapping.md#the-hybrid-phase), the
    [ADF examples page](../../migration/adf/README.md#4-the-hybrid-phase) and the
    [phased approach](../migration/phased-approach.md#the-hybrid-phase) say that the ADF pipeline and
    trigger are **deleted** at the wave's cutover. The
    [cutover checklist](../../migration/cutover/checklist.md) only **stops** the triggers at cutover,
    keeps them for a rollback during the hold period, and deletes the ADF objects at the
    decommission. Follow the checklist: a deleted trigger cannot be restarted in a rollback.

## Step 2b: Convert Synapse SQL

### Lakebridge first, then review

Converting T-SQL is a loop of four steps
([Synapse examples page](../../migration/synapse/README.md)):

1. **Transpile** the exported code with Lakebridge (dialect `synapse`).
2. **Review** every converted object against the repository's examples.
3. **Restructure** where Databricks has a better construct. A procedure that loads a table usually
   becomes a SQL file task or a pipeline, not a procedure.
4. **Parameterize**: no catalog or schema names in the code.

Lakebridge has three converters, and the repository uses them in this order:

| Converter | How it works | Use it for |
|---|---|---|
| Morpheus | parses the SQL, then generates Databricks SQL | the first pass on Synapse code |
| BladeBridge | pattern-based | the files Morpheus reports as errors |
| Switch (`llm-transpile`) | a foundation model, run as a Databricks job, writes notebooks | [EXPERIMENTAL] (Lakebridge's own label): what neither of the others converts, never without review |

```bash
databricks labs lakebridge transpile \
  --transpiler-config-path ~/.databricks/labs/remorph-transpilers/databricks-morph-plugin/lib/config.yml \
  --source-dialect synapse \
  --input-source <exported code> \
  --output-folder <converted code> \
  --error-file-path <reports>/transpile-errors.log \
  --catalog-name <dev catalog> --schema-name <scratch schema> \
  --profile <your-profile>
```

- `--transpiler-config-path` chooses the converter: `databricks-morph-plugin` for Morpheus,
  `bladebridge` for BladeBridge.
- Validation is on by default. Each converted statement is compiled on the workspace of
  `--profile`, against `--catalog-name` and `--schema-name`. Keep it on, with a dev profile and a
  dev catalog.
- The error file is the review list. `migration/lakebridge/transpile/config.yml` holds the same
  settings as `install-transpile` writes them, and the flags override it.

Lakebridge is a Databricks Labs project, not part of the Databricks product. Read the support
statement in its repository before you rely on it in production.

### The differences that still run

A transpiler can only translate syntax. The expensive mistakes are the statements that run on both
platforms and return different rows. `migration/synapse/examples` has eight pairs: `synapse.sql`
is the T-SQL as the pool runs it, and `databricks.sql` is the converted script, whose header lists
what changed and why. Selected lines of example 02, first the T-SQL:

```sql
ISNULL(t.outlet_name, 'unknown') AS outlet_name,
LEN(t.outlet_name) AS outlet_name_length,
CONCAT(t.region, ' / ', t.city) AS location_label,
DATEDIFF(MONTH, t.opened_on, o.order_date) AS outlet_age_months,
o.qty / 12 AS full_cases,
IIF(o.channel = 'online', 1, 0) AS is_online,
TRY_CONVERT(INT, o.channel_code) AS channel_number
```

and its Databricks version:

```sql
coalesce(t.outlet_name, 'unknown') AS outlet_name,
length(rtrim(t.outlet_name)) AS outlet_name_length,
concat_ws('', t.region, ' / ', t.city) AS location_label,
datediff(MONTH, trunc(t.opened_on, 'MM'), trunc(o.order_date, 'MM')) AS outlet_age_months,
o.qty DIV 12 AS full_cases,
if(o.channel COLLATE UNICODE_CI_RTRIM = 'online', 1, 0) AS is_online,
if(trim(o.channel_code) = '', 0, try_cast(o.channel_code AS INT)) AS channel_number
```

- `LEN` ignores trailing spaces and `length` counts them, hence `rtrim`.
- T-SQL `CONCAT` treats NULL as an empty string, while Databricks `concat` returns NULL.
  `concat_ws('', ...)` skips NULLs, as T-SQL did.
- T-SQL `DATEDIFF(MONTH, ...)` counts month **boundaries crossed** (31 January to 1 February is one
  month), while Databricks counts whole elapsed months (zero). Truncating both dates to the month
  first gives the T-SQL answer.
- `int / int` truncates in T-SQL and returns a fraction in Databricks. `DIV` truncates.
- T-SQL compares strings without case (the pool's default collation, `..._CI_AS`) and ignores
  trailing spaces. Databricks compares exactly, so `'Online' = 'online'` is false, and joins and
  filters lose rows without any error. `COLLATE UNICODE_CI_RTRIM` restores the old behaviour.
- `TRY_CONVERT` turns a blank string into 0, and `try_cast` turns it into NULL.

The [Synapse mapping](../migration/synapse-mapping.md) lists every construct and data type, with
more of these traps: `AVG` of an integer column, `SUBSTRING` from position 0, `tinyint`
(0 to 255 in T-SQL, signed in Databricks), `datetimeoffset`, `money`. Read its "Functions and
semantics" table before your first review.

### Restructure, don't transliterate

Some T-SQL shapes exist because the pool needed them. Example 04 replaces a procedure that runs
`UPDATE ... FROM`, `INSERT ... WHERE NOT EXISTS` and `DELETE` in one transaction with a single
`MERGE`, which Delta commits atomically:

```sql
MERGE INTO dim_outlet AS t
USING outlets_extract AS s
    ON t.outlet_id = s.outlet_id
WHEN MATCHED AND (
    t.outlet_name IS DISTINCT FROM s.outlet_name
    OR t.region IS DISTINCT FROM s.region
    OR t.city IS DISTINCT FROM s.city
) THEN UPDATE SET ...
WHEN NOT MATCHED THEN INSERT ...
WHEN NOT MATCHED BY SOURCE THEN DELETE;
```

- `IS DISTINCT FROM` is NULL-safe without the `ISNULL(x, '')` sentinel. It also sees a change from
  NULL to `''`, which the T-SQL treated as no change.
- `WHEN NOT MATCHED BY SOURCE THEN DELETE` replaces the separate `DELETE ... WHERE NOT EXISTS`.
- The script keeps the procedure's empty-extract guard. A `SIGNAL` fails the task before the
  `MERGE` could delete every outlet.
- The header records a deliberate difference. `IS DISTINCT FROM` compares exactly, so a change of
  case only (`'Corner shop'` to `'Corner Shop'`) now updates the row, where Synapse kept the old
  value. Reconciliation will report it. Write such differences down in the wave plan, or compare
  with `COLLATE UNICODE_CI_RTRIM` to keep the old behaviour.

The other examples follow the same idea. CTAS with distributions and a `RENAME OBJECT` swap becomes
`CREATE OR REPLACE TABLE ... CLUSTER BY AUTO` (01). A delete-and-insert of one day becomes
`INSERT INTO ... REPLACE WHERE` (05). `sp_executesql` with built names becomes `IDENTIFIER(:name)`
and bound parameters (06). `IDENTITY` keys become hash keys, as in gold (08, [Chapter 9](09-transformation.md)).

### Parameterized and tested

Every converted file starts with `USE CATALOG IDENTIFIER(:catalog); USE SCHEMA IDENTIFIER(:schema);`
and is run by a SQL file task that passes both. The same file then runs in every environment. From
`bundles/reference/resources/sql_examples.job.yml`:

```yaml
- task_key: example_01_ctas
  depends_on: [{ task_key: setup }]
  sql_task:
    warehouse_id: ${var.warehouse_id}
    file:
      path: ../../../migration/synapse/examples/01_ctas_distribution/databricks.sql
    parameters:
      catalog: ${var.catalog}
      schema: ${var.sql_examples_schema}
```

The examples are tested in two places. `tests/unit/test_synapse_examples.py` runs examples 02, 03,
06 and 07 on local Spark against the rows the T-SQL returns for the same sample data
(`examples/sample_data.sql`). The job `reference_sql_examples` runs the scripts that need Delta or
SQL scripting (01, 04, 05, 07 and 08, one after the other) as SQL file tasks on a SQL warehouse,
and the integration suite checks the tables afterwards. That job also settles a question the
documentation leaves open:
[STATUS UNCONFIRMED] whether a SQL file task runs a SQL script (`BEGIN ... END`), as examples 04,
05 and 07 need. The integration suite has not run yet, so the question is still open ([Chapter 13](13-cicd-testing.md)).

## Steps 3 and 4: Land the data, read through Synapse

**Land the data from the sources, not from Synapse.** Each source in `sources.csv` gets the
ingestion pattern its `target_pattern` column names (Lakeflow Connect, Federation, Auto Loader,
JDBC watermark, REST), as [Chapter 8](08-ingestion.md) describes. Loading the lakehouse from Synapse would make the new
platform depend on the one it replaces.

**History is copied once.** Years of history usually exist only in Synapse, or would be expensive
to extract again. Copy them with `CREATE TABLE ... AS SELECT` from the foreign catalog, or one
window at a time with the backfill job ([Chapter 10](10-quality-backfill-reconciliation.md)), and reconcile them once after the copy.

**Read through while you build.** The Unity Catalog connection to the pool (`TYPE sqldw`, a SQL
user and password from Key Vault) and the read-only foreign catalog `<env>_synapse_dw` belong in
Terraform layer 30 (`connections`, `foreign_catalogs`, [Chapter 4](04-infrastructure.md)). The
tfvars of each environment carry them as commented examples (`dev_synapse`, `dev_synapse_dw`) with
`connections = {}` and `foreign_catalogs = {}`: uncomment and fill them in, with read grants for
the run service principal, before the first wave. Through them, Databricks users and jobs can read
Synapse tables before their replacements exist, and the reconciliation jobs read the Synapse side.

!!! warning "Pitfall"
    Federation pushes filters, projections, aggregates and limits down to Synapse, but not joins or
    window functions. A federated join reads both tables in full, so copy table by table and filter
    large tables by date. Some types do not survive the trip. `tinyint` arrives as a signed
    `TINYINT`, so values above 127 are lost. `datetimeoffset` is not in Federation's type list.
    `time` arrives as a `TIMESTAMP`. Read such columns through a Synapse view that casts them, in the history copy and
    in the wave file ([data types](../migration/synapse-mapping.md#data-types)).

## Step 5: Parallel run and reconcile

During the parallel run, both platforms load the same data: ADF into Synapse as before, the new
jobs and pipelines into the lakehouse. The reconciliation bundle compares them table by table, from
counts to rows, through the foreign catalog ([Chapter 10](10-quality-backfill-reconciliation.md) explains the checks and the wave file). The
[reconciliation guide](../migration/reconciliation.md) covers planning a wave's checks, reading
`v_reconciliation_latest` and finding the cause of a difference.

The exit criterion is strict: **every table of the wave passes for the agreed number of
consecutive runs**. Differences you accept on purpose go into the wave plan with the reason, such
as the `MERGE` case change above, or an `AVG` that now returns 3.5 where Synapse truncated it to 3.
Everything else is a bug to fix before the cutover.

For sources that are SQL Server or Oracle databases, **Lakebridge Reconcile** can also compare the
source itself with the loaded tables. Synapse is not a supported Reconcile source, which is why the
repository has its own reconciliation job. Reconcile reads the source with `remote_query`, and
[STATUS UNCONFIRMED] whether a workspace preview must still be turned on for it: Lakebridge's setup
asks for one, but the Databricks reference shows no preview label
([Lakebridge page](../../migration/lakebridge/README.md#reconcile-sql-server-and-oracle-sources)).

## Steps 6 and 7: Switch, hold, decommission

### The cutover moves the consumers, not the loads

This is the most important design decision of the migration. At cutover, the **consumers** move:
the Power BI semantic models, the extracts and other teams' queries. The **loads** do not stop.
ADF keeps loading the wave's Synapse objects, and reconciliation keeps comparing, through an agreed
hold period. A rollback then finds Synapse current: switching back means repointing the consumers,
not reloading data.

```mermaid
flowchart LR
  subgraph old["old platform (until the decommission)"]
    adf["ADF loads"] --> syn[("Synapse<br/>dedicated SQL pool")]
  end
  subgraph new["lakehouse"]
    jobs["jobs and pipelines"] --> gold[("gold tables,<br/>metric views")]
  end
  syn -->|"Federation<br/>&lt;env&gt;_synapse_dw"| rec["reconciliation job<br/>of the wave"]
  gold --> rec
  gold --> pbi["Power BI<br/>semantic models"]
  syn -.->|"rollback only"| pbi
```

### Switching Power BI

Each semantic model moves to the **Azure Databricks** connector: the server hostname and HTTP path
of a SQL warehouse (`prod-bi` in prod), in Import or DirectQuery mode, pointing at the wave's gold
tables or metric views ([Chapter 9](09-transformation.md)). The data source credential is OAuth, never a personal access
token:

- a **service principal with OAuth machine-to-machine credentials** (*Databricks Client
  Credentials*, Power BI Desktop 2.143.878.0 or later), so that scheduled refresh does not depend on
  a person; or
- a **Microsoft Entra ID account**. For DirectQuery, single sign-on runs each query as the viewer,
  so Unity Catalog grants, row filters and column masks apply per viewer. Without it, every viewer
  reads with the stored credential.

The owner of each model compares the reports with their Synapse versions and signs off
([step 6](../migration/phased-approach.md#6-switch-power-bi)).

!!! warning "Pitfall"
    Microsoft Learn documents a limit that the repository's guides do not mention. With a service
    principal **managed by Microsoft Entra ID**, Power BI's machine-to-machine OAuth cannot refresh
    its access token, so a refresh that runs longer than one hour fails. A service principal
    managed by Azure Databricks does not have this limit
    ([Power BI service principals](https://learn.microsoft.com/en-us/azure/databricks/partners/bi/power-bi/m2m)).
    Choose a Databricks-managed service principal for large Import models. Either way, the OAuth
    secret is created in Azure Databricks, not in Entra ID.

### The cutover checklist and runbook

`migration/cutover/` has two templates, copied for each wave next to its wave plan. The
[checklist](../../migration/cutover/checklist.md) is the what, and the
[runbook](../../migration/cutover/runbook-template.md) is the how of the day itself (roles, facts,
steps, decision points and a log). The checklist's sections are the wave's last weeks:

| When | What |
|---|---|
| Go / no-go, a week before | reconciliation passes; jobs run in prod as the run service principal; semantic models tested; grants checked by a member of each group; rollback plan agreed; change approved |
| Freeze, the day before | no changes to the wave's ADF, Synapse or bundles; a last reconciliation passes |
| Cutover | final reconciliation; semantic models and downstream consumers switched; consumers' read access to Synapse revoked; hybrid ADF triggers stopped; `status` set to `cut over` |
| Rollback, only in the hold period | models and consumers back to Synapse; access granted back; the hybrid triggers restarted only if the job schedules are at fault |
| Hold period | daily: jobs succeed, ADF loads succeed, reconciliation passes, no report owner sees a difference |
| Decommission | ADF loads stopped after a last passed reconciliation; ADF objects deleted; Synapse objects dropped or archived; the wave's reconciliation job and wave file deleted; `status` set to `decommissioned` |

Two details deserve attention. Revoking the consumers' read access on Synapse at cutover stops
anyone from reading the old copy by mistake, while the ADF load identity and the reconciliation's
SQL user keep theirs. And the decommission keeps the **reconciliation results table**. It is the
evidence that the migrated data was right at cutover, and auditors may ask for it long after
Synapse is gone.

## What has not met a real factory or pool yet

The toolkit is tested on examples, not yet on a real migration:

- `adf_inventory.py` is tested on the example factory, and four Synapse examples on local Spark.
  The workspace job `reference_sql_examples` and the integration suite that checks it have not run
  yet.
- `inventory.sql`, the Lakebridge configuration and commands, and the hybrid ADF pipeline are
  **built, not yet run**: the files exist, but none has run against a real pool, factory or
  workspace.
- The reconciliation bundle is **built, not yet run**. It validates in the bundle tests, and the
  first wave's parallel run will be its first real test.
- There are no Power BI artefacts, and no automation reads or updates the inventories' `status`
  columns. They are templates for people.

Plan the first wave with time for these first runs. It is a test of the toolkit as much as of the
data.

## Key takeaways

- The migration moves in waves, one domain at a time. Each wave goes through seven steps with exit
  criteria, from the inventory to the decommission, and has its own parallel run and rollback
  window.
- Five CSV inventories decide the waves. `adf_inventory.py`, `inventory.sql` and Lakebridge
  Analyzer fill them, and the `status` column is the progress report.
- ADF pipelines are converted by pattern: data movement becomes ingestion and pipelines,
  orchestration becomes jobs. During the hybrid phase, ADF can call migrated jobs with the
  Databricks Job activity, as long as its managed identity may run them.
- T-SQL goes through Lakebridge, then a review against tested examples of the semantic traps
  (collation, `DATEDIFF`, NULL concatenation, integer division), then a restructure into SQL file
  tasks or pipelines, parameterized by catalog and schema.
- Data lands from the sources. History is copied once, and Synapse stays readable through
  Federation while the wave is built and reconciled.
- The cutover moves the consumers, not the loads, so a rollback finds Synapse current. The
  reconciliation results are kept as the evidence.
- Next, [Chapter 12](12-governance-security.md) covers governance and security: who may read what, and how the platform keeps
  secrets out of code.

# Phased migration: ADF and Synapse to Databricks

The migration moves one wave at a time: a domain's slice of pipelines, tables and reports small
enough to run in parallel and reconcile, then cut over. Each wave goes through the same steps; the
inventories decide what is in a wave, and the reconciliation results decide when it is done.

```text
assess -> convert -> land data -> read through -> parallel run + reconcile -> switch Power BI -> decommission
                     (ADF may still orchestrate: the hybrid phase)
```

| Step | Outcome | Exit criterion | Tools |
|---|---|---|---|
| 1. Assess | inventories, complexity, waves | every object has a wave (or `out of scope`) and an owner | [inventory](../../migration/inventory/README.md), Lakebridge Analyzer |
| 2. Convert | pipelines and SQL rewritten, reviewed, in bundles | the wave's bundles validate and their tests pass in CI | [ADF examples](../../migration/adf/README.md), [Synapse examples](../../migration/synapse/README.md), Lakebridge transpile |
| 3. Land data | sources ingested directly, history copied once | the wave's tables are loaded in test and prod | Lakeflow Connect, Auto Loader, JDBC jobs, the hybrid phase |
| 4. Read through | consumers can read Synapse tables from Databricks before their replacements exist | the foreign catalog answers queries | Lakehouse Federation (`<env>_synapse_dw`) |
| 5. Parallel run and reconcile | both platforms load the same data; every table compared | every table of the wave passes for the agreed number of consecutive runs | [reconciliation bundle](../../migration/reconciliation/README.md), Lakebridge Reconcile |
| 6. Switch Power BI | semantic models read the lakehouse | reports signed off by their owners | [cutover checklist](../../migration/cutover/checklist.md) |
| 7. Decommission | ADF pipelines, triggers and Synapse objects of the wave removed | inventories show `decommissioned` | [runbook template](../../migration/cutover/runbook-template.md) |

## 1. Assess

- Export the factory (Git folder or ARM template) and run `adf_inventory.py`; run `inventory.sql`
  on the dedicated SQL pool. The results fill `adf_pipelines.csv` and `synapse_objects.csv`.
- Run Lakebridge Analyzer on the exported code (Synapse SQL, ADF, SSIS) for the complexity report
  ([migration/lakebridge](../../migration/lakebridge/README.md)).
- List the source systems (`sources.csv`) and the Power BI semantic models (`powerbi_datasets.csv`):
  the sources decide the ingestion pattern, the models decide what the gold layer must provide.
- Group objects into waves (`waves.csv`) by domain and dependency. A good first wave is one domain
  with few sources, a handful of reports and engaged report owners. Copy
  [wave-plan.md](../../migration/inventory/wave-plan.md) for each wave.

## 2. Convert

- **Pipelines by pattern.** Most ADF pipelines are one of a few patterns, each with a validated
  equivalent in this repository ([adf-mapping.md](adf-mapping.md)). Build the target with the
  data product template (`templates/data-product`) so it inherits the bundle conventions.
- **SQL with Lakebridge, then review.** Lakebridge transpile (Morpheus or BladeBridge, dialect
  `synapse`) converts the T-SQL and validates each statement on a dev workspace; its error file is
  the review list. Review every converted object against the [Synapse examples](synapse-mapping.md):
  the semantic differences (collation, `DATEDIFF`, padding, NULL concatenation) are not errors to a
  transpiler. [EXPERIMENTAL] Switch, the LLM-based converter: opt in per file, never without review.
- **Redesign where it pays.** Procedures that rebuild tables every night become incremental
  pipelines or `MERGE` / `REPLACE WHERE` loads; staging tables and copy steps disappear.

## 3. Land data

- Ingest sources directly into bronze: Lakeflow Connect for supported databases and SaaS
  applications, Auto Loader for files, the JDBC watermark job or the REST data source otherwise
  (reference scenarios s01–s05).
- Copy the history once (a backfill job per range, scenario s09) and reconcile it once, before the
  parallel run starts; the daily reconciliation then filters on the parallel-run period.
- Where ADF must keep orchestrating for now, use the hybrid phase below.

## 4. Read through Synapse with Lakehouse Federation

A Unity Catalog connection (`TYPE sqldw`) and foreign catalog `<env>_synapse_dw` (Terraform layer 30
`connections`, `foreign_catalogs`) let Databricks read Synapse tables in place. Uses:

- new gold tables and reports can start on Databricks while some of their inputs are still in Synapse;
- the reconciliation job reads the Synapse side through it;
- analysts compare old and new in one query editor.

The connection authenticates with a SQL user and password, stored in the connection from Key Vault
secrets. Filters, projections, aggregates and limits are pushed down to Synapse; joins and window
functions are not. Federation is a bridge for reads, not a place to build pipelines: every query
also loads Synapse.

## 5. Parallel run and reconcile

Both platforms load the same data for an agreed period (`waves.csv`: `parallel_run_start` to
`cutover_date`). The wave's reconciliation job runs daily and compares every table: counts,
aggregates per business grouping, column checksums, and row-level differences when a cheaper check
fails ([reconciliation.md](reconciliation.md)). Differences are investigated and fixed at the
source of the difference (conversion bug, timing, a Synapse defect that the new code fixed
deliberately). Deliberate differences are documented in the wave plan and excluded with filters
or tolerances, never ignored silently.

SQL Server and Oracle sources that bypass Synapse can be compared with Lakebridge Reconcile.

## 6. Switch Power BI

Semantic models move to the **Azure Databricks** connector (server hostname and HTTP path of a SQL
warehouse; Import or DirectQuery). The data source credential is OAuth, never a personal access
token: a service principal with OAuth machine-to-machine credentials (*Databricks Client
Credentials*; Power BI Desktop 2.143.878.0 or later), which keeps scheduled refresh independent of
a person, or a Microsoft Entra ID account. For DirectQuery, single sign-on (*report viewers can
only access this data source with their own Power BI identities*) runs each query as the viewer,
so Unity Catalog grants, row filters and column masks apply per viewer; without it every viewer
reads with the stored credential. Point the models at the gold tables or metric views of the
wave, compare the reports with their Synapse versions, and get the owners' sign-off. The
[cutover checklist](../../migration/cutover/checklist.md) has the steps.

## 7. Decommission

The cutover moves the consumers, not the loads: through an agreed hold period (the rollback
window) ADF keeps loading the wave's Synapse objects and reconciliation keeps comparing, so a
rollback finds Synapse current. After the hold period, stop the ADF loads after a last passed
reconciliation run, delete the wave's ADF pipelines and triggers, drop or archive its Synapse
objects, delete the wave's reconciliation job and wave file, and mark the inventories
`decommissioned`. Keep the reconciliation results: they are the evidence that the migrated data
was right at cutover.

## The hybrid phase

During the migration ADF can keep its schedules and dependencies and call migrated Databricks jobs
with the Databricks Job activity (run a job by ID with job parameters; the linked service uses the
factory's managed identity). This lets a wave cut over its processing before its orchestration,
and lets a pipeline mix migrated and not-yet-migrated steps.

Retire the ADF call when all of these hold:

- the job reconciles (step 5) and the wave's reports are switched (step 6);
- nothing else in ADF depends on the pipeline (no Execute Pipeline caller, no trigger shared with
  pipelines that stay);
- the job has its own schedule or trigger, failure notifications and run-as service principal;
- the on-call team knows to look at the job runs, not the ADF monitor.

Then give the job its schedule, delete the ADF pipeline and trigger, and update `adf_pipelines.csv`.
The job ID differs per environment (each target deploys its own job), so set it through the
factory's CI/CD per environment ([migration/adf/README.md](../../migration/adf/README.md#4-the-hybrid-phase)).

# Migration toolkit: Azure Data Factory and Synapse → Databricks

Everything a migration team needs to move ADF pipelines and a Synapse dedicated SQL pool to this
platform, one wave at a time. The guides explain the mapping; this folder holds the tools,
templates and worked examples.

| Guide | Content |
|---|---|
| [Phased approach](../docs/migration/phased-approach.md) | the order of the work, the hybrid phase, exit criteria of each step |
| [ADF mapping](../docs/migration/adf-mapping.md) | ADF activity, trigger, parameter, linked service, integration runtime → Databricks |
| [Synapse mapping](../docs/migration/synapse-mapping.md) | T-SQL construct and data type → Databricks SQL, with the semantic pitfalls |
| [Reconciliation](../docs/migration/reconciliation.md) | wave files, the reconciliation job, reading the report |

## What is where

| Folder | Content |
|---|---|
| [inventory/](inventory/README.md) | CSV templates (ADF pipelines, Synapse objects, sources, Power BI models, waves) and the wave plan template |
| [adf/](adf/README.md) | `adf_inventory.py` (factory Git folder or ARM export → `adf_pipelines.csv`), an example factory with one pipeline per pattern and their Databricks equivalents |
| [synapse/](synapse/README.md) | `inventory.sql` (one query over the pool's catalog views → `synapse_objects.csv`), T-SQL → Databricks SQL examples, each pair tested |
| [lakebridge/](lakebridge/README.md) | Lakebridge commands and configuration templates: Analyzer, transpile, Reconcile for SQL Server and Oracle sources |
| [reconciliation/](reconciliation/README.md) | bundle `reconciliation`: a job per wave that compares Synapse (through Lakehouse Federation) with the migrated tables |
| [cutover/](cutover/checklist.md) | the cutover checklist and the [runbook template](cutover/runbook-template.md) |

## The phases and their tools

| Phase | What happens | Tools here |
|---|---|---|
| 1. Assess | Inventory the factory and the pool, size the objects, group them into waves by domain and dependency | `adf_inventory.py`, `inventory.sql`, Lakebridge Analyzer, the CSV templates, `wave-plan.md` |
| 2. Convert | Rewrite pipelines by pattern; transpile T-SQL with Lakebridge and review it against the examples | ADF examples, Synapse examples, Lakebridge transpile |
| 3. Land data | Ingest the sources directly (Lakeflow Connect, Auto Loader, JDBC), copy the history once; ADF can keep orchestrating (hybrid phase) | reference scenarios s01–s09, the template's ingestion patterns, the Databricks Job activity |
| 4. Read through | Read Synapse tables in place with Lakehouse Federation while their replacements are built | foreign catalog `<env>_synapse_dw` (Terraform layer 30 `connections`, `foreign_catalogs`) |
| 5. Parallel run and reconcile | Run old and new side by side; compare counts, aggregates, column hashes and rows per wave until they agree | reconciliation bundle, Lakebridge Reconcile (SQL Server, Oracle) |
| 6. Switch Power BI | Point the semantic models at the gold tables or metric views on a SQL warehouse | `powerbi_datasets.csv`, cutover checklist |
| 7. Decommission | Stop the ADF triggers, retire the Synapse objects, keep the reconciliation evidence | cutover runbook, `status` column of the inventories |

## Conventions

- No company values in the repository: `<<FILL_ME>>` marks what each team fills in.
- Examples use the generic FMCG domain (outlets, products, orders, sales).
- Every Databricks SQL file takes `:catalog` and `:schema` parameters (`USE CATALOG
  IDENTIFIER(:catalog)`), so the same file runs in a SQL file task, in the SQL editor and in the
  tests.
- Synapse is read only through a Unity Catalog connection and foreign catalog, never with
  credentials in code.

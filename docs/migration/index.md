# Migration from ADF and Synapse

Azure Data Factory pipelines and a Synapse dedicated SQL pool move to this platform one wave at a
time: a domain's slice of pipelines, tables and reports, small enough to run in parallel, reconcile
and cut over. The pages of this section explain the mapping and the order of the work; the
[toolkit](../../migration/README.md) in `migration/` holds the scripts, templates, examples and the
reconciliation bundle they use.

## A wave from start to end

```mermaid
flowchart LR
  A["1. Assess"] --> B["2. Convert"]
  B --> C["3. Land data"]
  C --> D["4. Read through"]
  D --> E["5. Parallel run and reconcile"]
  E -->|"differences"| F["fix the cause"]
  F --> E
  E -->|"every table passes"| G["6. Switch Power BI"]
  G --> H["hold period"]
  H -->|"rollback"| S["consumers back to Synapse"]
  H --> I["7. Decommission"]
```

The cutover moves the consumers, not the loads: ADF keeps loading Synapse and reconciliation keeps
comparing through the hold period, so a rollback finds Synapse current. The steps, their exit
criteria and the hybrid phase (ADF calling migrated Databricks jobs) are in
[phased-approach.md](phased-approach.md).

| Step | Read | Use from the toolkit |
|---|---|---|
| 1. Assess | [phased approach, step 1](phased-approach.md#1-assess) | [inventory templates](../../migration/inventory/README.md), [wave plan](../../migration/inventory/wave-plan.md), the ADF and Synapse inventory scripts, Lakebridge Analyzer |
| 2. Convert | [ADF mapping](adf-mapping.md), [Synapse mapping](synapse-mapping.md) | [ADF examples](../../migration/adf/README.md), [Synapse examples](../../migration/synapse/README.md), [Lakebridge transpile](../../migration/lakebridge/README.md) |
| 3. Land data | [phased approach, step 3](phased-approach.md#3-land-data), [patterns](../patterns/index.md) | the reference scenarios s01–s05, history copied once with a backfill ([s09](../patterns/s09-backfill.md)) |
| 4. Read through | [phased approach, step 4](phased-approach.md#4-read-through-synapse-with-lakehouse-federation) | foreign catalog `<env>_synapse_dw` (Terraform layer 30 `connections`, `foreign_catalogs`) |
| 5. Parallel run and reconcile | [reconciliation](reconciliation.md) | [reconciliation bundle](../../migration/reconciliation/README.md); [Lakebridge Reconcile](../../migration/lakebridge/README.md) for SQL Server and Oracle sources |
| 6. Switch Power BI | [phased approach, step 6](phased-approach.md#6-switch-power-bi) | [cutover checklist](../../migration/cutover/checklist.md), [runbook template](../../migration/cutover/runbook-template.md) |
| 7. Decommission | [phased approach, step 7](phased-approach.md#7-decommission) | the checklist's decommission items, the inventories' `status` column |

The how-tos walk through one object each:
[migrate an ADF pipeline](../how-to/migrate-adf-pipeline.md) and
[migrate a Synapse stored procedure](../how-to/migrate-synapse-procedure.md).

## Guides

| Page | Use it for |
|---|---|
| [Phased approach](phased-approach.md) | the order of the work, each step's exit criterion, the hybrid phase and when to retire it |
| [ADF to Databricks](adf-mapping.md) | each ADF activity, trigger, parameter, linked service and integration runtime, and its Databricks equivalent |
| [Synapse to Databricks](synapse-mapping.md) | each T-SQL construct and data type in Databricks SQL, with the differences that still run but return other results |
| [Reconciliation](reconciliation.md) | describing a wave's tables, choosing the checks, running the job, reading and investigating the results |

## Toolkit

| Toolkit page | Content |
|---|---|
| [Overview](../../migration/README.md) | what is where in `migration/`, the phases and their tools, the conventions |
| [Inventory](../../migration/inventory/README.md) | five CSV templates (ADF pipelines, Synapse objects, sources, Power BI semantic models, waves), who fills each column, the `status` values |
| [Wave plan](../../migration/inventory/wave-plan.md) | the template copied per wave: scope, dependencies, conversion, landing, reconciliation, cutover, decommission |
| [ADF examples](../../migration/adf/README.md) | exporting the factory, `adf_inventory.py`, an example factory with one pipeline per pattern and its Databricks equivalent |
| [Synapse examples](../../migration/synapse/README.md) | `inventory.sql`, T-SQL and Databricks SQL side by side, each pair tested on sample data |
| [Lakebridge](../../migration/lakebridge/README.md) | Analyzer, transpile and Reconcile: commands, configuration templates and their status |
| [Reconciliation bundle](../../migration/reconciliation/README.md) | one job per wave file, the checks, the results table, prerequisites per environment |
| [Cutover checklist](../../migration/cutover/checklist.md) | go / no-go, freeze, cutover, rollback, hold period, decommission, copied per wave |
| [Runbook template](../../migration/cutover/runbook-template.md) | the cutover day step by step: owner, command, verification and undo of each step |

## Who does what

The roles come from the toolkit's templates (the inventory's "Filled by" column and the runbook's
roles); one person may hold several.

| Role | Does | With |
|---|---|---|
| Migration lead | plans the waves and their order, keeps the inventories' `status` current | `waves.csv`, a copy of the wave plan per wave |
| Platform team | lists the source systems; provides landing volumes, Unity Catalog connections and the Synapse foreign catalog (layer 30), CI/CD and the reconciliation bundle's prerequisites | `sources.csv`, `infra/envs/<env>/30-databricks-workspace.tfvars` |
| ADF / Synapse engineer | exports the factory and inventories the pool; keeps the ADF loads of Synapse running until the decommission; wires the hybrid phase | `adf_inventory.py`, `inventory.sql`, the Databricks Job activity |
| Databricks engineer | converts pipelines and SQL into product bundles, copies the history, writes the wave's reconciliation file and fixes the differences | the mapping guides, the examples, the data product template, the reconciliation bundle |
| Power BI administrator (BI team) | inventories the semantic models and switches them to the lakehouse | `powerbi_datasets.csv`, the cutover checklist |
| Business owner | signs off the reports of the wave against the final reconciliation | the cutover checklist |
| Cutover lead | decides go, stop and rollback on the day and during the hold period | the runbook's decision points |
| Platform on-call | watches the wave's jobs in prod from the cutover on | job failure notifications, the runbooks |

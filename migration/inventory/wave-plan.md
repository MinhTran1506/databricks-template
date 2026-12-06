# Wave plan: <<FILL_ME>> wave name (e.g. wave_01_sales)

Copy this file per wave (`waves/<wave>.md` in the migration team's space) and keep it current.
The wave's row in `waves.csv` holds the dates; this page holds the decisions.

## 1. Scope

| | |
|---|---|
| Domain | <<FILL_ME>> (catalog `<env>_<domain>`) |
| Business outcome | <<FILL_ME>> e.g. "daily sales reporting runs on Databricks; Synapse sales schema retired" |
| ADF pipelines | <<FILL_ME>> names from `adf_pipelines.csv` |
| Synapse objects | <<FILL_ME>> names from `synapse_objects.csv` |
| Power BI semantic models | <<FILL_ME>> names from `powerbi_datasets.csv` |
| Out of scope | <<FILL_ME>> and why |

Choose waves by business domain and consumer, not by technology: a wave ends when its reports run
on Databricks and its Synapse and ADF objects can be switched off. Start with a domain of moderate
size whose sources are already reachable (a pilot), not with the largest one.

## 2. Dependencies

| Depends on | Why | Status |
|---|---|---|
| <<FILL_ME>> e.g. wave_00_platform | landing zone, Unity Catalog connections, CI/CD | |
| <<FILL_ME>> e.g. shared dimension `dim_outlet` | used by this wave's facts | |

## 3. Conversion

| Object | Pattern | How | Owner | Status |
|---|---|---|---|---|
| <<FILL_ME>> `pl_sqlserver_incremental` | Lakeflow Connect SQL Server connector (change tracking or CDC; gateway on classic, ingestion on serverless) | template option `ingestion_pattern=lakeflow-connect` | | |
| <<FILL_ME>> `dw.usp_load_daily_sales` | SQL script in a SQL file task | Lakebridge transpile, then review | | |

Every converted object gets the same review: no hard-coded names, idempotent re-runs, tests,
expectations on keys, tags and permissions from the bundle conventions.

## 4. Data landing and history

- Source: <<FILL_ME>> (Lakeflow Connect / Auto Loader / hybrid ADF copy).
- History: <<FILL_ME>> one-off copy of Synapse history through Lakehouse Federation (`CREATE TABLE ... AS SELECT` from the foreign catalog) or a full source extract.
- Reads during the transition: through the foreign catalog `<env>_synapse_dw` (read-only).

## 5. Parallel run and reconciliation

| | |
|---|---|
| Parallel run | <<FILL_ME>> start date and duration (at least one month-end close for finance data) |
| Wave file | `migration/reconciliation/config/waves/<wave>.yml` |
| Pass criteria | every table: counts and aggregates match (tolerances per measure written in the wave file); differences explained in writing |
| Report | view `v_reconciliation_latest` and the reconciliation notebook |

## 6. Cutover

Follow `migration/cutover/checklist.md`; the runbook for this wave is a copy of
`migration/cutover/runbook-template.md`.

| | |
|---|---|
| Go/no-go meeting | <<FILL_ME>> date, attendees |
| Cutover window | <<FILL_ME>> |
| Rollback until | <<FILL_ME>> date after which Synapse objects are dropped |

## 7. Decommission

| Object | Action | Date | Done |
|---|---|---|---|
| <<FILL_ME>> ADF pipelines and triggers | stop triggers, then delete | | |
| <<FILL_ME>> Synapse tables and procedures | keep read-only until the rollback date, then drop | | |

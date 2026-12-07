# Cutover runbook: wave `<<FILL_ME>>`

Copy this file per wave and fill every `<<FILL_ME>>`. Every step has an owner, the exact command
or action, how to verify it and how to undo it. Steps run in order; a failed verification stops
the runbook and goes to the decision point of its phase. Times are in `<<FILL_ME>>` (time zone).

The cutover moves the consumers, not the loads: the ADF pipelines that load Synapse keep running
until the decommission, so a rollback finds Synapse current and reconciliation keeps comparing
both sides through the hold period.

## Roles

| Role | Name | Reachable at |
|---|---|---|
| Cutover lead (decides go, stop, rollback) | `<<FILL_ME>>` | `<<FILL_ME>>` |
| Databricks engineer | `<<FILL_ME>>` | `<<FILL_ME>>` |
| ADF / Synapse engineer | `<<FILL_ME>>` | `<<FILL_ME>>` |
| Power BI administrator | `<<FILL_ME>>` | `<<FILL_ME>>` |
| Business owner (signs off the reports) | `<<FILL_ME>>` | `<<FILL_ME>>` |
| Platform on-call | `<<FILL_ME>>` | `<<FILL_ME>>` |

## Facts of this wave

| Item | Value |
|---|---|
| Wave plan and checklist | `<<FILL_ME>>` |
| Bundles and jobs of the wave | `<<FILL_ME>>` |
| ADF pipelines that load Synapse (run until the decommission) | `<<FILL_ME>>` (from `adf_pipelines.csv`) |
| ADF pipelines that call the wave's Databricks jobs (hybrid phase, stopped at cutover) | `<<FILL_ME>>` (from `adf_pipelines.csv`) |
| Synapse objects of the wave | `<<FILL_ME>>` (from `synapse_objects.csv`) |
| Synapse logins and roles of the consumers | `<<FILL_ME>>` |
| Semantic models | `<<FILL_ME>>` (from `powerbi_datasets.csv`) |
| Reconciliation job | `reconciliation_<<FILL_ME>>` |
| Rollback deadline | `<<FILL_ME>>` (end of the hold period) |

## Steps

| # | Time | Step | Owner | Command or action | Verification | Rollback |
|---|---|---|---|---|---|---|
| 1 | `<<FILL_ME>>` | Go / no-go call | cutover lead | review the checklist's go/no-go section | every item ticked | — (no-go: stop here) |
| 2 | | Nightly loads finished on both sides | ADF / Synapse engineer, platform on-call | ADF monitor; the runs of the wave's jobs (engineers only view prod jobs) | last runs succeeded | — |
| 3 | | Final reconciliation | platform on-call | run `reconciliation_<wave>` from the job page, or `databricks bundle run reconciliation_<wave> -t prod --profile <profile>` from `migration/reconciliation` | `v_reconciliation_latest`: every `table_passed` | stop: no-go, nothing has changed |
| 4 | | Switch semantic models | Power BI administrator | per model: data source → Azure Databricks (server hostname, HTTP path), OAuth credentials, refresh | refresh succeeded | data source back to Synapse, refresh |
| 5 | | Report sign-off | business owner | compare key figures with the final reconciliation | signed off | step 4's rollback |
| 6 | | Switch downstream consumers | `<<FILL_ME>>` | `<<FILL_ME>>` | `<<FILL_ME>>` | `<<FILL_ME>>` |
| 7 | | Revoke the consumers' read access on Synapse | ADF / Synapse engineer | revoke `SELECT` on the wave's objects from the consumers' logins and roles; the ADF load identity and the reconciliation connection's SQL user keep their access | a consumer's test query fails; the reconciliation connection still reads (`SELECT 1` from one table in the foreign catalog) | grant back |
| 8 | | Hybrid jobs: own schedules, ADF calls stopped | Databricks engineer, ADF engineer | merge the bundle change (schedule or trigger), CI deploys; then stop the triggers of the ADF pipelines that call these jobs (ADF studio, or `az datafactory trigger stop`), never the triggers that load Synapse | jobs show their schedule, *Active*; those triggers show *Stopped* | start the triggers, revert the bundle change |
| 9 | | Announce the cutover | cutover lead | message to users and on-call | — | — |
| 10 | | Update the inventories | cutover lead | `status` = `cut over` | — | — |

## Decision points

- **Before step 4** (data verified, nothing user-facing changed yet): a failure means no-go; the
  parallel run goes on and no user notices.
- **After step 4** (users read the lakehouse): roll back only if a report is wrong and cannot be
  fixed within `<<FILL_ME>>` hours; the cutover lead decides. Undo the steps done so far in reverse
  order (step 8 only if the job schedules are at fault). Synapse is still loaded every night, so
  the rolled-back reports are current.

## Log

| Time | Step | What happened | Who |
|---|---|---|---|
| | | | |

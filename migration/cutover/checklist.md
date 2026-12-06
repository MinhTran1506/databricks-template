# Cutover checklist: wave `<<FILL_ME>>`

Copy this file per wave next to its wave plan. Tick each item with the name of who checked it.
The steps and commands of the day itself go in the [runbook](runbook-template.md).

## Go / no-go (a week before)

- [ ] Every table of the wave passes reconciliation for the agreed number of consecutive runs
      (`v_reconciliation_latest`, `table_passed`), with the deliberate differences documented in the
      wave plan.
- [ ] The wave's jobs and pipelines run in prod as the run service principal, on schedule, with
      failure notifications to the on-call list, and no failed runs in the last week.
- [ ] Every Power BI semantic model of the wave (`powerbi_datasets.csv`) has a version on the
      lakehouse (Azure Databricks connector, SQL warehouse, OAuth), tested against the Synapse
      version by its owner.
- [ ] Analysts' and service principals' grants exist in prod (Terraform layer 30), checked by a
      member of each group running a report.
- [ ] Downstream consumers outside Power BI (extracts, APIs, other teams' queries) are listed and
      have switched or have a date.
- [ ] The rollback plan is agreed: who decides, by when, and what is switched back.
- [ ] Change request approved; business owners and on-call informed of the date.

**Decision:** go / no-go, by `<<FILL_ME>>` on `<<FILL_ME>>`.

## Freeze (the day before)

- [ ] No changes to the wave's ADF pipelines, Synapse objects or Databricks bundles until the
      hold period ends (except the cutover steps).
- [ ] Last reconciliation run passed.

## Cutover

The ADF pipelines that load the wave's Synapse objects keep running until the decommission: a
rollback then finds Synapse current, and reconciliation keeps comparing both sides through the
hold period. Only the consumers move.

- [ ] Both sides' nightly loads finished, then a final reconciliation run: passed.
- [ ] Power BI semantic models switched (data source, credentials, refresh schedule) and refreshed.
- [ ] Reports checked by their owners against the figures of the final reconciliation.
- [ ] Downstream consumers switched.
- [ ] Consumers' read access to the wave's Synapse objects revoked (report, extract and analyst
      logins and roles), so nobody reads the old copy by mistake. The ADF load identity and the
      reconciliation connection's SQL user keep theirs.
- [ ] Hybrid phase pipelines: the Databricks jobs get their own schedules or triggers, and the ADF
      triggers that called them are stopped (not deleted yet). The triggers that load Synapse stay.
- [ ] `status` set to `cut over` in the inventories.

## Rollback (only within the hold period)

- [ ] Switch the semantic models back to Synapse (keep the old data source settings until the hold
      period ends) and refresh them.
- [ ] Grant the consumers' read access on the Synapse objects back; switch the downstream
      consumers back.
- [ ] Only if the job schedules are at fault: restart the hybrid ADF triggers and pause the
      Databricks schedules that replaced them.
- [ ] Record the reason in the wave plan and plan the next attempt; reconciliation keeps running.

## Hold period (`<<FILL_ME>>` weeks after cutover)

- [ ] Daily: the wave's jobs succeed; no report owner reports a difference.
- [ ] Daily: the ADF loads of Synapse succeed and the wave's reconciliation passes. A Synapse copy
      that no longer matches is no rollback target: investigate a failed run as before cutover.

## Decommission

- [ ] Stop the ADF triggers that load the wave's Synapse objects, after a last passed
      reconciliation run (its results are the evidence of the cutover).
- [ ] Delete the wave's ADF pipelines, triggers, datasets and linked services no other pipeline uses.
- [ ] Drop or archive the wave's Synapse objects (agreed archive: `<<FILL_ME>>`).
- [ ] Delete the wave's reconciliation job and wave file (`migration/reconciliation`); keep the
      results table.
- [ ] Remove the wave's old Power BI data sources and gateway connections.
- [ ] `status` set to `decommissioned` in the inventories; wave closed in `waves.csv`.

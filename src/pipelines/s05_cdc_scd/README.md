# s05 — Change data capture into SCD type 1 and type 2

Three ways a source tells you what changed, each applied with AUTO CDC:

| Source | Code | Target(s) | Shows |
|---|---|---|---|
| Customer change feed (op I/U/D) | `customers_scd.py` (Python) | `s05_customers_current` (SCD 1), `s05_customers_history` (SCD 2) | deletes, out-of-order changes, ties ordered by `struct(changed_at, change_seq)` |
| Outlet change feed | `outlets_scd.sql` (SQL) | `s05_outlets_history` (SCD 2) | the same in SQL; timestamp validity dates for the gold dimension (s07) |
| Daily full product export | `products_snapshot.py` | `s05_products_history` (SCD 2) | AUTO CDC FROM SNAPSHOT: diffs consecutive exports; a missing SKU closes its history |

Bronze tables (`<bronze_erp>.s05_customer_changes`, `<bronze_erp>.s05_outlet_changes`) keep every
change as received; their expectations count the rows silver cannot apply (no key or no change
time), which the CDC feed views skip.

**Use when** the source sends changes (CDC tool, ERP change export, Lakeflow Connect staging) or
complete snapshots, and the target table belongs to this pipeline.

**Avoid when** the target is a table the pipeline does not own (an existing table written by other
jobs, a table in another workspace's catalog): use the idempotent MERGE of `dataplatform.cdc`
(`src/jobs/merge_upsert.py`, job `reference_s05_merge`) or a ForEachBatch sink instead. AUTO CDC
targets can only be written by their pipeline.

**Runs on** serverless Lakeflow Spark Declarative Pipelines, triggered (`reference_s05_cdc`).

## Settings (pipeline configuration)

| Key | Meaning |
|---|---|
| `landing_root` | volume folder of the files source (`s05/customer_changes`, `s05/outlet_changes`, `s05/product_snapshots` below it) |
| `bronze_schema` | schema of the ERP bronze tables, in the pipeline's catalog |
| `use_managed_file_events` | as in s01 |

## Things to know

- **Order, not arrival.** Changes are applied in `sequence_by` order. An update older than the
  version already applied is ignored (type 1) or inserted into history at its place (type 2).
- **Deletes are remembered.** AUTO CDC keeps a tombstone per deleted key (retention:
  `pipelines.cdc.tombstoneGCThresholdInSeconds`, default 2 days), so a late update older than the
  delete does not bring the row back. A hand-written MERGE has no tombstones (see `dataplatform.cdc`).
- **`__START_AT` / `__END_AT` have the type of `sequence_by`.** Customers: a struct, so queries read
  `__START_AT.changed_at`. Outlets: a timestamp. Products: the snapshot version (`yyyymmdd`).
  Current rows: `__END_AT IS NULL`; as of `t`: `__START_AT <= t AND (__END_AT > t OR __END_AT IS NULL)`.
- **History only for business changes.** `track_history_except` lists the audit columns and the
  sequence columns, so a reload of the same values updates the current version in place.
- **Snapshots need data before the first update.** The snapshot function returns None when no
  unprocessed export exists; on the very first update that fails the flow. Run the seed job (or land
  the first export) first. Exports are replayed oldest first, one per call, so a pipeline paused for
  a week catches up in one update.
- **Selective full refresh** rebuilds one table from bronze without touching the others:
  `databricks bundle run reference_s05_cdc --full-refresh s05_customers_history -t dev`. A full
  refresh of a bronze table re-reads every landing file still in the volume.

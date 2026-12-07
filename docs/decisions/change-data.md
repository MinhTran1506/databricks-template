# Change data and SCD

**Question.** How are source changes applied to silver: with AUTO CDC in a pipeline or with a
`MERGE` in a job; as SCD type 1 (latest state) or type 2 (history); from a change feed or from
complete snapshots?

**Recommendation.** AUTO CDC in a Lakeflow pipeline whenever the pipeline can own the target table:
`dp.create_auto_cdc_flow` (SQL `CREATE FLOW ... AS AUTO CDC INTO`) for change feeds,
`dp.create_auto_cdc_from_snapshot_flow` (SQL `AUTO CDC INTO ... FROM SNAPSHOT`) when the source only
sends full exports. SCD type 1 by default; type 2 where consumers need history (dimensions with
validity dates). The idempotent `MERGE` of `dataplatform.cdc` is for targets a pipeline cannot own.

## Decision tree

```mermaid
flowchart TD
    Q1{"Can one pipeline own the target table, with no other writers?"}
    Q1 -->|no| MERGE["Idempotent MERGE in a job (dataplatform.cdc)"]
    Q1 -->|yes| Q2{"What does the source send?"}
    Q2 -->|"changes: a feed or rows since a watermark"| Q3{"Do consumers need history?"}
    Q3 -->|no| SCD1["AUTO CDC, SCD type 1"]
    Q3 -->|yes| SCD2["AUTO CDC, SCD type 2"]
    Q2 -->|"complete snapshots"| Q4{"Do consumers need history?"}
    Q4 -->|no| SNAP1["AUTO CDC FROM SNAPSHOT, SCD type 1"]
    Q4 -->|yes| SNAP2["AUTO CDC FROM SNAPSHOT, SCD type 2"]
```

## Options compared

| Option | Use when | Avoid when | Status |
|---|---|---|---|
| **AUTO CDC, SCD type 1** (default) | latest state per key from a change feed: deletes, out-of-order changes, re-sent rows and corrections collapse into one row per key | the target has other writers (AUTO CDC targets are written only by their pipeline) | GA |
| **AUTO CDC, SCD type 2** | history per key: dimensions with validity dates, "as of" queries; `track_history_except` keeps loads and audit columns from opening versions | consumers only need current state (type 1 is smaller and cheaper to query) | GA |
| **AUTO CDC FROM SNAPSHOT** | the source has only complete exports (a daily master-data file, a table copied in full); consecutive snapshots are diffed by key, and a key missing from a snapshot is deleted or has its history closed | a change feed exists: it is cheaper than diffing whole exports and orders changes inside a day | GA |
| **Idempotent MERGE in a job** (`dataplatform.cdc.merge_upsert`) | a target a pipeline cannot own: other writers, an existing table that keeps its name through the migration, logic `MERGE` expresses and AUTO CDC does not | out-of-order changes after hard deletes (no tombstones: soft-delete instead); tables a pipeline could own | GA |

**Feed or snapshot.** The source decides:

| The source sends | Example | Apply with |
|---|---|---|
| a change feed (operation and change time per row) | CDC tool, ERP change export, Lakeflow Connect staging | AUTO CDC with `apply_as_deletes` and `sequence_by` |
| rows changed since a watermark (no deletes) | JDBC watermark extract, REST `updated_since` | AUTO CDC type 1 with `sequence_by` the watermark column; deletes stay invisible |
| complete snapshots | daily full export of a master-data system | AUTO CDC FROM SNAPSHOT |
| a small table re-read in full, no history | federated reference data | a materialized view ([Dataset types](dataset-types.md)) |

## In this template

| Option | Implementation |
|---|---|
| AUTO CDC type 1 and 2 from one feed (Python) | [customers_scd.py](../../src/pipelines/s05_cdc_scd/transformations/customers_scd.py): `s05_customers_current` and `s05_customers_history`, deletes, ties ordered by `struct(changed_at, change_seq)` |
| AUTO CDC type 2 in SQL | [outlets_scd.sql](../../src/pipelines/s05_cdc_scd/transformations/outlets_scd.sql): timestamps as validity dates for the gold dimension `dim_outlet` ([s07](../../src/pipelines/s07_gold/README.md)) |
| AUTO CDC FROM SNAPSHOT | [products_snapshot.py](../../src/pipelines/s05_cdc_scd/transformations/products_snapshot.py): daily exports replayed oldest first, a missing SKU closes its history |
| AUTO CDC type 1 for deduplication and corrections | [order_lines.py](../../src/pipelines/s06_silver/transformations/order_lines.py) (s06), `s03_orders` (REST), the template's silver for `autoloader`, `jdbc` and `rest` |
| SCD type per source definition | `scd_type` and `track_history_except` in [outlets.yml](../../src/config/sources/outlets.yml) (s08) |
| MERGE in a job | [merge_upsert.py](../../src/jobs/merge_upsert.py) in [reference_s05_merge](../../bundles/reference/resources/s05_merge.job.yml), library [merge.py](../../src/dataplatform/src/dataplatform/cdc/merge.py) |

The pattern page [S5 CDC and SCD](../../src/pipelines/s05_cdc_scd/README.md) describes the three
feeds and how to query the history. Lakeflow Connect ingestion pipelines take an SCD type per table
too (`table_configuration.scd_type` in the
[resource library snippet](../../bundles/_shared/resource-library/resources/lakeflow_connect_ingestion.pipeline.yml)):
type 1 in bronze, history in silver.

## Costs and pitfalls

- **Order, not arrival.** Changes are applied in `sequence_by` order. Choose a column (or a struct
  of columns) that orders every change of a key, ties included; `__START_AT` and `__END_AT` take its
  type.
- **NULL keys and sequences.** AUTO CDC rejects them: filter them in a temporary view first and let
  bronze expectations count them (s05).
- **Tombstones.** AUTO CDC remembers deleted keys (`pipelines.cdc.tombstoneGCThresholdInSeconds`,
  default 2 days), so a late update older than the delete does not bring the row back. A
  hand-written `MERGE` has none; `merge_upsert` keeps one row per key per batch and only applies a
  strictly newer version, so a re-run changes nothing.
- **History only for business changes.** List audit and sequence columns in
  `track_history_except`; otherwise every reload opens a version (a contract test checks the SQL
  flows).
- **Snapshots need data first.** The first update fails when no export exists yet; seed or land the
  first export before it.
- **Changing keys or SCD type** of a live table needs a full refresh of that table only:

  ```bash
  cd bundles/reference
  databricks bundle run reference_s05_cdc --full-refresh s05_customers_history -t dev --profile <your-profile>
  ```

## Related

- [Dataset types](dataset-types.md), [Ingestion](ingestion.md),
  [Metadata-driven or per source](metadata-driven.md)
- How-to: [Run a backfill](../how-to/run-backfill.md)
- Official documentation:
  [AUTO CDC](https://learn.microsoft.com/en-us/azure/databricks/ldp/cdc)

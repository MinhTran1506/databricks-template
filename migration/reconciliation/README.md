# Bundle `reconciliation`: Synapse against the lakehouse, per wave

During a wave's parallel run, both platforms load the same data. This bundle proves they agree:
one job per wave reads each Synapse table in place through Lakehouse Federation and compares it
with the migrated table, cheapest check first. How to plan a wave and read the results:
[docs/migration/reconciliation.md](../../docs/migration/reconciliation.md).

| File | Content |
|---|---|
| [config/waves/](config/waves/wave_01_sales.yml) | one wave file per wave: table pairs, keys, measures, filters, checks ([schema](../../src/config/schemas/reconciliation_wave.schema.json)) |
| [resources/](resources/wave_01_sales.job.yml) | one job per wave: `reconcile` (script) → `report_view` (SQL file task) |
| [src/reconcile_wave.py](src/reconcile_wave.py) | the job script, on `dataplatform.reconcile` |
| [src/sql/v_reconciliation_latest.sql](src/sql/v_reconciliation_latest.sql) | the report view: the latest run of every table |
| [src/reconciliation_report.py](src/reconciliation_report.py) | notebook over the view: tables by status, sampled differences |

## Checks

| Check | Compares | Needs | Cost on Synapse |
|---|---|---|---|
| `counts` | row counts | — | pushed down (`COUNT`) |
| `aggregates` | row counts and measure sums per group, within `tolerance` | `group_by` or `measures` | pushed down (`GROUP BY`) unless a `group_by` column or a measure is cast: then Spark aggregates the filtered rows |
| `column_hashes` | one checksum per column; names the columns that differ, and fails on a source column the target lacks (without a `columns` list) | — | reads the compared columns |
| `rows` | row by row on the keys, only the differing columns | `keys` | reads and joins both sides |

`rows` runs only when a cheaper check of the table failed (or when it is the table's only check),
to find the rows behind the difference. Column checksums do not see values swapped between rows;
for a row-by-row proof on every run, make `rows` the table's only check. Default checks: `counts`,
`aggregates` (when the table has `group_by` or `measures`) and `column_hashes`. A check that cannot
run (a missing column or key) ends the table with an `error` result after the checks before it.

## Results

`<env>_platform.reconciliation.reconciliation_results`, one row per run, table and check:
`run_id`, `wave`, `table_name`, `source`, `target`, `check_name`, `passed`, `matched`,
`only_in_source`, `only_in_target`, `mismatched`, `sample` (JSON: a few differing keys, groups or
columns, or the error), `checked_at`. A retried run replaces its own rows. The view
`v_reconciliation_latest` keeps the latest run of each table and adds `table_passed`.

The job fails when a table does not reconcile (or cannot be read), after writing the results: the
failure mail names the tables, the view has the details.

## Prerequisites per environment

- The Synapse connection and its foreign catalog `<env>_synapse_dw` (Terraform layer 30
  `connections` and `foreign_catalogs`), with `USE_CATALOG`, `USE_SCHEMA` and `SELECT` for the run
  service principal (test, prod) and the engineers (dev).
- The schema `<env>_platform.reconciliation` (layer 30 `domains.platform.extra_schemas`); the run
  service principal already writes to the platform catalog.
- The SQL warehouse `<env>-etl` (the `report_view` task).

## Deploy and run

From this folder, with your own profile (`databricks auth profiles` lists them):

```bash
databricks bundle validate -t dev --profile <profile>
databricks bundle deploy -t dev --profile <profile>
databricks bundle run reconciliation_wave_01_sales -t dev --profile <profile>
```

In dev the results go to your personal schema `dev_<you>_reconciliation` in `dev_platform`, and the
job reads `dev_synapse_dw` and `dev_sales` with your grants. Test and prod are deployed by CI. The
prod schedule runs the wave daily (07:30 in `var.timezone`, after both sides' nightly loads); adjust
it per wave, and give each wave its own minute: the waves share one results table.

## A new wave

1. Copy `config/waves/wave_01_sales.yml` to `config/waves/<wave>.yml` (`wave:` equals the file name)
   and list the wave's tables.
2. Copy `resources/wave_01_sales.job.yml` to `resources/<wave>.job.yml`: job key
   `reconciliation_<wave>`, the wave file, `--target-catalog=${bundle.target}_<domain>`, and a
   schedule a few minutes apart from the other waves' (their MERGEs write the same table).
3. `uv run pytest tests/unit/test_reconcile_wave.py tests/contract/test_migration_assets.py` from the
   repository root checks the wave file; the bundle tests check the job and wave file pair up.

When the wave is decommissioned, delete both files: Synapse is gone and the job could only fail.
The results stay in the table as the evidence of the cutover.

SQL Server and Oracle sources (not Synapse) can also be reconciled with Lakebridge Reconcile:
[migration/lakebridge](../lakebridge/README.md).

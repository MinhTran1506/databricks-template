# Reconciliation: proving a wave's data is right

During a wave's parallel run, the reconciliation job of the wave compares every Synapse table of
the wave with its migrated table and records the result. The wave cuts over when every table
passes for the agreed number of consecutive runs (the wave plan's exit criterion). The bundle,
its files and commands: [migration/reconciliation](../../migration/reconciliation/README.md).

Lakebridge Reconcile does not support Synapse as a source, so Synapse tables are compared by this
job, which reads them through Lakehouse Federation and uses the platform library
(`dataplatform.reconcile`). For SQL Server and Oracle sources that bypass Synapse, Lakebridge
Reconcile is an option ([migration/lakebridge](../../migration/lakebridge/README.md)).

## 1. Describe the wave

One YAML file per wave, `migration/reconciliation/config/waves/<wave>.yml`
([example](../../migration/reconciliation/config/waves/wave_01_sales.yml),
[schema](../../src/config/schemas/reconciliation_wave.schema.json)). Per table:

| Key | Meaning |
|---|---|
| `name` | the table's name in the results |
| `source`, `target` | `<schema>.<table>` in the Synapse foreign catalog and in the domain catalog (the catalogs are job arguments, per environment) |
| `column_mapping` | Synapse column → migrated column, for renamed columns; everything else uses the target's names |
| `casts` | target column → type, applied to both sides: compare like with like (`DOUBLE` 1.5 and `DECIMAL` 1.50 hash differently). Cast to the Synapse side's type where you can: Spark drops a cast to a column's own type, and a cast that changes a Synapse column keeps `aggregates` over it from pushing down |
| `filter` | SQL predicate on target names, applied to both sides: the parallel-run period, or rows the new code deliberately excludes |
| `keys` | the business key of a row, for the `rows` check |
| `group_by`, `measures`, `tolerance` | the `aggregates` check: row counts and sums of the measures per group, sums allowed to differ by `tolerance` (absolute; for floating-point measures) |
| `columns` | columns to compare; default: every column both sides have. Columns only the target has (audit columns) are never compared; without a `columns` list, a Synapse column the target lacks fails `column_hashes` (a dropped or misspelt column), so list the columns to leave one out on purpose |
| `checks` | which checks to run; default `counts`, `aggregates` (when there are `group_by` or `measures`), `column_hashes`. `rows` runs only when a cheaper check fails, unless it is the only check |

Choosing the checks:

- **Facts:** `counts`, `aggregates` on the reporting grain (day, country, currency) with the
  measures reports sum, `column_hashes`, and `rows` on the business key.
- **Dimensions:** `counts`, `column_hashes`, `rows` on the key.
- **Aggregate tables** that reports read directly: `counts` and `aggregates` on their own grain.
- **Very large tables:** `counts` and `aggregates` push down to Synapse and stay cheap when their
  `group_by` and `measures` are not cast; `column_hashes` and `rows` read the compared columns of
  every filtered row. Filter them to the recent period.
- **Row-by-row proof on every run:** column checksums do not see values swapped between rows (the
  sums stay equal). Where that matters, make `rows` the table's only check: it reports rows on one
  side only and differing rows, at the cost of reading and joining both sides.

## 2. Run it

Each wave has a job, `reconciliation_<wave>`, with two tasks: `reconcile` (the comparison) and
`report_view` (refreshes `v_reconciliation_latest`, also after a failure). In prod it runs daily on
its schedule, after both platforms' nightly loads; in dev and test it runs when started
(`databricks bundle run reconciliation_<wave> -t dev --profile <profile>`). The run fails when a
table does not reconcile, and the failure mail names the tables.

## 3. Read the results

`<env>_platform.reconciliation.v_reconciliation_latest` holds the checks of each table's latest
run; the notebook `migration/reconciliation/src/reconciliation_report.py` shows the same data as
two lists, tables by status and the sampled differences.

```sql
SELECT wave, table_name, check_name, only_in_source, only_in_target, mismatched, sample
FROM prod_platform.reconciliation.v_reconciliation_latest
WHERE NOT table_passed
ORDER BY wave, table_name, check_name;
```

| Check | Fails when | `sample` holds |
|---|---|---|
| `counts` | the row counts differ | `{"source": n, "target": m}` |
| `aggregates` | a group is missing on one side, or its row count or a measure's sum differs beyond the tolerance | the group's values and `_status` |
| `column_hashes` | a column's checksum differs, or (without a `columns` list) a Synapse column has no migrated column | `{"column": name}` per differing column; `{"column": name, "_status": "only_in_source"}` per missing one |
| `rows` | a key is on one side only, or its values differ in the differing columns | the key and `_status` |
| `error` | a check could not run (table not found, no access, a listed column or key missing); the checks before it keep their rows | `{"error": message}` |

`_status` is `only_in_source` (missing in the migrated table), `only_in_target` (extra in the
migrated table) or `mismatched` (same key or group, different values). The full history stays in
`reconciliation_results`, one row per run, table and check.

## 4. Find the cause

Take a sampled key and query both sides in the SQL editor: the Synapse table through the foreign
catalog (`<env>_synapse_dw.<schema>.<table>`) and the migrated table. Frequent causes:

| Symptom | Likely cause | Fix |
|---|---|---|
| Strings differ only in trailing spaces | `char(n)` padding in Synapse | `rtrim` when loading (or a cast on both sides in the wave file) |
| Rows match in Synapse, not in Databricks | case-insensitive comparisons in T-SQL that also ignore trailing spaces | `COLLATE UNICODE_CI_RTRIM` in the converted join or filter ([synapse-mapping.md](synapse-mapping.md)) |
| Month or week counts differ by one | `DATEDIFF` counts boundaries in T-SQL | truncate to the unit first; weeks to their Sunday, not with `trunc(d, 'WEEK')` (Monday) ([synapse-mapping.md](synapse-mapping.md)) |
| Timestamps differ by hours | time zone conversion in one load | store UTC on both sides; convert only for display |
| Small differences in `DOUBLE` sums | order of floating-point addition | a `tolerance`, or `DECIMAL` columns |
| `counts` off by the last hours' rows | the two loads ran at different times | filter both sides to complete days (`filter`) |
| Rows only in Synapse | deletes not propagated, or a filter in the new code | CDC deletes (`AUTO CDC`, `MERGE ... WHEN NOT MATCHED BY SOURCE`), or a documented exclusion |
| Duplicate keys | Synapse does not enforce primary keys | fix the source or deduplicate deliberately; `rows` compares duplicated keys as a whole |
| Values above 127 wrong | `tinyint` read as signed through Federation | read the table through a Synapse view that casts the column to `smallint`, in the history copy and in the wave file |

A difference the new platform introduces on purpose (a fixed Synapse defect, a new business
rule) is written down in the wave plan and excluded with a `filter` or `tolerance`, so the job
passes and the reason stays reviewable.

## Cost

`counts` and `aggregates` are pushed down to Synapse as `COUNT` and `GROUP BY` queries through
Federation and move little data. Federation pushes `CAST` down in filters only: an aggregate over a
cast `group_by` column or measure is computed in Spark from the filtered rows of those columns.
`column_hashes` and `rows` hash values in Spark, so they read the compared columns of every row
that passes the filter; `rows` also joins both sides. The job runs `rows` only when a cheaper check
fails (or alone), restricted to the columns whose checksums differ. Schedule the job outside
Synapse's busy hours, every query also loads the pool, and give each wave its own start time: the
waves write one results table.

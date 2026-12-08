# Chapter 10: Data quality, backfill and reconciliation

## What you'll learn

- How data-quality rules are written once in YAML, enforced as pipeline expectations, kept in
  quarantine tables when rows are rejected, and collected into one platform-wide view.
- How the backfill job (scenario s09) rebuilds a date range one window at a time, and resumes
  after a failure without duplicating rows.
- How reconciliation proves that two datasets agree, from row counts to row-by-row comparison, and
  how the migration uses it wave by wave.
- Why there is no `OPTIMIZE` or `VACUUM` job, and what the reset job is for.

Chapters 8 and 9 built the tables. This chapter is about trusting them: catching bad rows, repairing
history, and proving that the new platform says what the old one said.

## Data quality

### Rules live in YAML

A **rule** is a SQL boolean expression plus what to do with a row that breaks it. Rules are grouped
in **rule sets**, one YAML file per entity in `src/config/quality/`. From `orders.yml`:

```yaml
name: orders
description: Order lines from the ERP, one row per order and line number.
rules:
  - name: has_order_key
    constraint: order_id IS NOT NULL AND line_number IS NOT NULL
    action: drop
    description: Without its key a line cannot be merged or reconciled.
  # (has_outlet and positive_quantity: two more drop rules)
  - name: known_currency
    constraint: currency IN ('EUR', 'USD', 'GBP')
    action: warn
    description: Other currencies are valid but not yet converted in gold (<<FILL_ME>> your currencies).
  - name: plausible_order_date
    constraint: >-
      order_date IS NOT NULL AND order_date >= DATE'2000-01-01' AND order_date <= current_date() + INTERVAL 1 DAY
    action: fail
    description: A date outside this range means a broken extract (wrong format or time zone), not a bad row.
```

The three actions mean different things, and choosing one is a business decision:

| Action | The row | The update | Use it when |
|---|---|---|---|
| `warn` | is kept | continues; the violation is counted in the event log | the value is unusual but usable (an unconverted currency) |
| `drop` | is removed, and copied to the quarantine table (s06) | continues | the row cannot be used (no key) but the rest of the batch can |
| `fail` | | **stops** | the whole batch is suspect (a date range that means a broken extract) |

Why YAML and not code? Data stewards can review a rule without reading Python, a pipeline refers to
a rule set by name (s06 loads `orders`; each source file of the metadata-driven s08 names its own,
`outlets` or `products`), so one rule set can serve several pipelines, and a rule change is a small
pull request. (The header of `orders.yml` says the metadata-driven pipeline also uses it; no
source file in `src/config/sources/` names `orders`, so today only s06 does.) The shared library loads and validates the file (`dataplatform.quality.rules`), and
`tests/data_quality/test_rule_sets.py` pins what each rule catches: a sample row and the rules it
must break. A rule change that silently stops catching a known-bad row fails there, before it
reaches a pipeline.

!!! warning "Pitfall"
    A rule passes only when its constraint is `TRUE`; `FALSE` and `NULL` both fail. Write every
    constraint so it can never be `NULL`: `quantity_cases IS NOT NULL AND quantity_cases > 0`, not
    `quantity_cases > 0`. Then the pipeline's expectation and the quarantine split always agree on
    a row.

### From rules to expectations and quarantine

In a pipeline, a rule set becomes **expectations**, the declarative data-quality feature of
Lakeflow pipelines. The library turns it into the arguments the pipeline API expects:
`rules.apply(dp, rule_set)` as a decorator on a dataset function, or
`streaming_table_expectations(rule_set)` for `dp.create_streaming_table` ([Chapter 9](09-transformation.md) shows s06 using
it).

`drop` removes a row and only counts it. For rows someone must fix at the source, s06 also keeps
them, with the reasons, in `s06_order_lines_quarantine`:

```python
@dp.table(name="s06_order_lines_quarantine", cluster_by_auto=True, comment="...")
def s06_order_lines_quarantine():
    _, rejected = quarantine.split(spark.readStream.table("s06_order_lines_typed"), ORDERS)
    return rejected
```

`quarantine.split` evaluates the same rule set on the same input and returns the kept rows and the
rejected rows, with a `_failed_rules` array and `_quarantined_at`. Because the expectations and the
split read one rule set, the table and its quarantine never disagree about a row. `warn` rules never
quarantine a row on their own.

!!! note "The code differs from the s06 README"
    The docstring of `src/dataplatform/src/dataplatform/quality/rules.py` says that expectations on
    a materialized view force a full refresh. The
    [s06 README](../../src/pipelines/s06_silver/README.md) and the current
    [incremental refresh documentation](https://learn.microsoft.com/en-us/azure/databricks/ldp/incremental-refresh)
    say otherwise: a materialized view with expectations still refreshes incrementally, except when
    it reads a view that has expectations, or has a `drop` expectation and `NOT NULL` columns. The
    advice in the docstring (put expectations on streaming tables) still holds, for the quarantine's
    sake.

### From pipelines to one platform view

Every pipeline publishes its **event log**, the record of each update, as a table in its domain's
`ops` schema (the conformance check requires it, [Chapter 6](06-bundles.md)). The expectation results are in its
`flow_progress` events. The platform-observability bundle collects them all:

```mermaid
flowchart LR
  rs["src/config/quality/*.yml<br/>rule sets"] --> exp["expectations<br/>in each pipeline"]
  exp --> q[("&lt;table&gt;_quarantine<br/>rejected rows + reasons")]
  exp --> el[("&lt;catalog&gt;.ops.&lt;product&gt;_..._event_log<br/>flow_progress events")]
  el -->|"dq_collector, hourly<br/>watermark per event log"| res[("&lt;env&gt;_platform.observability<br/>dq_expectation_results")]
  res --> v["v_dq_update_results<br/>v_dq_failing_expectations"]
  v --> dash["platform_overview dashboard<br/>Data quality page"]
```

The `dq_collector` job (`src/jobs/dq_collector.py`) runs hourly and:

1. finds the event logs in `system.information_schema.tables`: tables named `*_event_log` in the
   `ops` schemas (and personal dev `*_ops` schemas) of this environment's catalogs;
2. reads each log's `flow_progress` events since its own watermark, re-reading 60 minutes before
   it so late events are not missed;
3. extracts passed and failed records per dataset and expectation
   (`dataplatform.quality.event_log.expectation_results`) and inserts them with an insert-only
   `MERGE` keyed on event log, event, dataset and expectation, so a re-read never counts twice;
4. moves the watermark only after the `MERGE`, then recreates the two views.

One unreadable event log does not stop the others; the job collects the rest and then fails,
naming it. Counted are `warn` and `drop` expectations. A `fail` expectation stops its update at the
first failing record, so it appears as a failed pipeline update on the dashboard's Reliability page
instead.

Table-level **anomaly detection** (data quality monitoring, `system.data_quality_monitoring`) is a
separate Databricks feature: it watches freshness and completeness of tables, not the pipelines'
own rules, and the repository documents it in the
[observability guide](../operations/observability.md) without building on it.

## Backfill (s09)

Sometimes history must be rebuilt: the years copied once during a migration, a logic fix that
changes past results, a late correction in a source. Rebuilding years in one statement is risky: a
failure after hours loses everything, and the load on the source is unpredictable. The backfill job
`reference_s09_backfill` rebuilds a date range of the table `s09_sales_by_outlet_day` **one window at
a time**. The [backfill pattern page](../patterns/s09-backfill.md) has the full details.

| Task | Kind | Role |
|---|---|---|
| `plan` | Python file task, `backfill_driver.py plan` | splits `[start_date, end_date)` into windows of `window_days`, drops windows already logged as done, creates the target, passes the rest on as task values |
| `has_windows` | condition task | skips the loop when every window is done |
| `windows` | `for_each` task, concurrency 1 | `backfill_driver.py window` per window: query, overwrite exactly that window, log it as done |

The library's planner makes the windows **half-open**: `[start, end)`, so adjacent windows never
overlap or leave a gap.

```python
@dataclass(frozen=True)
class Window:
    start: dt.date
    end: dt.date

    def predicate(self, column: str) -> str:
        return f"{column} >= DATE'{self.start.isoformat()}' AND {column} < DATE'{self.end.isoformat()}'"
```

Each window is written with `mode("overwrite")` and `replaceWhere` on that predicate: Delta replaces
exactly that slice of the table, and rejects any row outside it. Running a window twice gives the
same table. After the write, the window is recorded in `<catalog>.ops.backfill_log`.

What happens to a window over several runs:

```mermaid
stateDiagram-v2
  [*] --> Planned: plan task
  Planned --> Skipped: already in backfill_log (restart=false)
  Planned --> Running: for_each iteration
  Running --> Done: replaceWhere write, then logged
  Running --> Failed: error (one retry first)
  Failed --> Running: repair run re-runs failed iterations
  Failed --> Planned: new run of the same range
  Done --> Planned: restart=true
  Skipped --> [*]
  Done --> [*]
```

- A **repair run** of the job (a Lakeflow Jobs feature) re-runs only the failed iterations of the
  `for_each` task.
- A **new run** of the same range skips the logged windows, so a backfill that failed after hours
  does not start again from the first window. `restart=true` redoes them all.
- Values (dates, schema names, run IDs) reach Spark as named parameters (`spark.sql(text,
  args=...)`), not pasted into SQL text. The one exception is the `replaceWhere` predicate,
  which `Window.predicate` writes as `DATE'...'` literals from parsed `date` values, so it can only
  contain ISO dates.

Start one from the bundle folder:

```bash
cd bundles/reference
databricks bundle run reference_s09_backfill -t dev --profile <your-profile> \
  --params start_date=2026-01-01,end_date=2026-02-01,window_days=7
```

!!! warning "Pitfall"
    The windows travel between tasks as a task value, which holds at most 48 KiB: about 1,000
    windows. `plan` refuses a larger plan before it writes anything; raise `window_days` or split the
    range. Keep `max_concurrent_runs: 1` and the loop's concurrency at 1: concurrent `replaceWhere`
    overwrites of one table can conflict. And never backfill a **pipeline-owned** table this way:
    the pipeline owns its state. Use a selective full refresh, or a one-time append flow
    (`@dp.append_flow(once=True)`) for a historical load.

## Reconciliation

### Cheapest check first

`dataplatform.reconcile` proves that two DataFrames agree. Both sides are ordinary DataFrames, so
the left can be a Synapse table read through Lakehouse Federation, a JDBC read or a Delta table, and
the right the migrated table. The checks go from cheap to expensive; stop at the first that fails and
investigate:

| Function | Compares | Cost |
|---|---|---|
| `compare_counts` | row counts, with an optional tolerance | written to be pushed down to the source as `COUNT` |
| `compare_aggregates` | counts and measure sums per group (per day, per country) | written to be pushed down as `GROUP BY` |
| `compare_column_hashes` | one checksum per column; names the columns that differ | reads the compared columns |
| `compare_rows` | row by row on the keys, through a hash of the chosen columns | reads and joins both sides |

Each returns a `ReconcileResult` with `matched`, `missing_left`, `missing_right`, `mismatched` and a
small `sample` of differing keys for the report; `passed` is true only when all three counts of
differences are zero.

### The reconciliation bundle

During a migration wave's parallel run, both platforms load the same data. The bundle
`migration/reconciliation` proves they agree, with one job per wave. A **wave file** describes the
table pairs, from `migration/reconciliation/config/waves/wave_01_sales.yml`:

```yaml
tables:
  - name: order_lines
    source: dbo.fact_order_line # <<FILL_ME>> Synapse schema and table
    target: silver.order_lines
    column_mapping:
      order_dt: order_date
      qty_cases: quantity_cases
      net_amt: net_amount
    filter: order_date >= '2026-01-01'
    keys: [order_id, line_no]
    group_by: [order_date]
    measures: [quantity_cases, net_amount]
    columns: [order_id, line_no, order_date, outlet_id, product_id, quantity_cases, net_amount]
    checks: [counts, aggregates, column_hashes, rows]
```

- `source` is a table in the Synapse foreign catalog (`<env>_synapse_dw`, Terraform layer 30);
  `target` is a table in the domain catalog.
- `column_mapping` renames the source's columns to the target's names before comparing.
- `filter` limits the comparison to the parallel-run period; older history is reconciled once,
  after the copy.
- `columns` leaves out the audit columns that exist on one side only, and Synapse columns the
  migration dropped on purpose.
- `rows` runs only when a cheaper check of the table failed, to find the rows behind the
  difference.

The job (`migration/reconciliation/src/reconcile_wave.py`) writes one row per run, table and check to
`<env>_platform.reconciliation.reconciliation_results`, and the view `v_reconciliation_latest`
keeps the latest run of each table. The job **fails** when a table does not reconcile, after writing
the results, so the failure mail names the tables and the view has the details. The
[reconciliation guide](../migration/reconciliation.md) explains how to plan a wave, read the
results and find the cause; [Chapter 11](11-migration.md) puts it in the migration's sequence.

!!! warning "Pitfall"
    Compare like with like. A `DOUBLE` 1.5 and a `DECIMAL` 1.50 hash differently, and a Synapse
    `datetime` compared with a lakehouse `date` never matches. Declare `casts` in the wave file where
    the types differ, knowing that a cast moves the aggregation from Synapse into Spark (casts push
    down in filters only). And column checksums do not see values swapped between rows: for a
    row-by-row proof on every run, make `rows` the table's only check.

The reconciliation jobs are **built, not yet run**: the bundle validates in the bundle tests, and
the first wave's run is its first real test. PROGRESS.md lists what to check then, including with
`EXPLAIN` that the counts and aggregates really are pushed down to Synapse.

## Maintenance: a report, not a job

Synapse and ADF estates usually carry maintenance jobs: index rebuilds, statistics, file compaction.
Here there is **no `OPTIMIZE` or `VACUUM` job, on purpose.** Managed tables inherit **predictive
optimization** from their catalog (Terraform enables it), which runs compaction, liquid clustering,
`VACUUM` and `ANALYZE` on serverless when they pay off ([Chapter 3](03-foundations.md)).

What remains is visibility. The daily job `reference_table_maintenance` runs
`src/jobs/sql/optimize_report.sql` and rebuilds `<catalog>.<ops>.table_maintenance_report` from
`system.storage.predictive_optimization_operations_history` [PUBLIC PREVIEW]. Each table gets one
status:

| Status | Meaning |
|---|---|
| maintained | operations ran in the last 30 days, none failed |
| failed operations | at least one failed; `last_failure` has the latest reason |
| no maintenance yet | nothing ran: the table is new or small, the records have not arrived yet (they take up to about 12 hours), or predictive optimization is off for it |
| not eligible | external and foreign tables: predictive optimization maintains managed tables only |

It is a separate daily job, not a step of the end-to-end run, because the operation records arrive
hours after the operations.

## Resetting the reference domain

The integration suite (**built, not yet run**, [Chapter 13](13-cicd-testing.md)) checks exact row counts after the first and second seed batches,
so it needs a domain with nothing left from an earlier run. The `reference_reset` job empties what
no pipeline owns (the landing files, the MERGE job's checkpoint and target, the backfill table and
log), seeds batch 1, then fully refreshes every pipeline in the order `reference_e2e` runs them.

`src/jobs/reset_reference.py` deletes data, so it guards itself: it refuses any catalog other than
`<env>_reference` (synthetic sample data, deployed to dev and test only) and any folder outside that
catalog's volumes, and checks every argument before deleting anything.

!!! warning "Pitfall"
    In dev, the landing volume is shared by every developer (`landing_root` is not personal,
    [Chapter 6](06-bundles.md)). A reset there empties it for all of them. It holds only seed files and the reset
    writes batch 1 back at once, but warn your colleagues first, or run it in test, where CI owns the
    domain.

## Key takeaways

- Rules are SQL constraints in YAML rule sets with `warn`, `drop` or `fail`; tests pin what each
  rule catches, and constraints are written so they never evaluate to `NULL`.
- Pipelines apply rule sets as expectations and keep dropped rows in quarantine tables with the
  reasons; `dq_collector` gathers every pipeline's expectation results into one platform table and
  dashboard.
- The backfill job rebuilds history in half-open windows with `replaceWhere`, logs each finished
  window, and resumes after a failure; pipeline tables are reprocessed with a selective full refresh
  instead.
- Reconciliation compares counts, then aggregates, then column hashes, then rows; the
  reconciliation bundle runs it per migration wave against Synapse through Federation.
- Predictive optimization replaces maintenance jobs; a daily report shows what it did.
- Next, [Chapter 11](11-migration.md) puts these tools to work in the migration from ADF and Synapse.

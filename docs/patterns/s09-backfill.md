# s09 — Backfill and reprocessing

Rebuilds a date range of a derived table one window at a time, so a long range can fail, resume and
run again without duplicating rows. The reference job `reference_s09_backfill` rebuilds
`s09_sales_by_outlet_day` (sales per outlet and day, from the s07 star schema) for
`[start_date, end_date)`.

| Task | Kind | Role |
|---|---|---|
| `plan` | Python file task, `backfill_driver.py plan` | splits the range into windows of `window_days`, drops the windows the backfill log records as done (unless `restart`), creates the target (schema from the query, no rows), hands the rest on as the task values `windows` and `window_count` |
| `has_windows` | condition task | `window_count > 0`: skips the loop when every window is already done |
| `windows` | for_each task, concurrency 1 | `backfill_driver.py window` per window: runs the query for the window, overwrites exactly that window of the target, logs the window as done |

**Use when** a table outside a pipeline must be rebuilt for a historical range: the history copied
once during a migration (step 3 of the [phased approach](../migration/phased-approach.md)), a logic
fix that changes past results, a late correction in a source. Windows keep a failure to one window
and the load on the source predictable.

**Avoid when** the table belongs to a Lakeflow pipeline: the pipeline owns its tables' state
(checkpoints, AUTO CDC history), so reprocess it with a [selective full
refresh](#selective-full-refresh-pipeline-tables), or load history once with a ONCE append flow
(`@dp.append_flow(once=True)`). Also avoid it for a table without a date column to window by, or one
small enough to rebuild in one statement (`CREATE OR REPLACE TABLE ... AS SELECT`).

**Runs on** serverless jobs compute, the shared library installed from the bundle artifact
(`environments[].spec.dependencies`), `performance_target` from the bundle variable (STANDARD by
default). [`bundles/reference`](../../bundles/reference/databricks.yml) deploys it as
`reference_s09_backfill`; `reference_e2e` runs it after s07 gold with `restart=true` over the seed's
order dates.

## How it works

| File | What it holds |
|---|---|
| [s09_backfill.job.yml](../../bundles/reference/resources/s09_backfill.job.yml) | the job: parameters, the three tasks, one run at a time, queueing, 4-hour timeout, one retry per window |
| [backfill_driver.py](../../src/jobs/backfill_driver.py) | the two subcommands `plan` and `window`; the target, log and window column names (`TARGET_TABLE`, `LOG_TABLE`, `WINDOW_COLUMN`) |
| [s09_sales_by_outlet_day.sql](../../src/jobs/sql/s09_sales_by_outlet_day.sql) | the window query: named parameters `:gold_schema`, `:window_start`, `:window_end` |
| [planner.py](../../src/dataplatform/src/dataplatform/backfill/planner.py) | `Window` (half-open `[start, end)`), `plan_windows`, `pending_windows`, `parse_iso_date` |
| [log.py](../../src/dataplatform/src/dataplatform/backfill/log.py) | `DeltaBackfillLog`: the completion log, one row per target and window |

- **Half-open windows.** `end_date` is exclusive and adjacent windows never overlap or leave gaps:
  2026-01-01 to 2026-02-01 in windows of 7 days covers January, the last window shorter.
- **Replace, never append.** Each window is written with `mode("overwrite")` and `replaceWhere` on
  `order_date`. Delta rejects a row outside the window, so the query must return only rows inside
  it. Running a window twice gives the same table.
- **The log.** `backfill_log` in the ops schema records target, window, run id and completion time;
  recording a window again updates its row (MERGE). A new run of the same range skips the logged
  windows. Only identical windows count as done: re-planning with another `window_days` processes
  the range again, which is safe because every window replaces its own slice.
- **Parameters, never SQL text.** Schema names, dates and run ids reach Spark as named parameters
  (`spark.sql(text, args=...)`); table names go through `qualified(...)`, which quotes each part.
- **One window at a time.** `max_concurrent_runs: 1` (two backfills of one table would overwrite
  each other's windows) and `concurrency: 1` on the for_each task (concurrent `replaceWhere`
  overwrites of one table can conflict).
- **About 1,000 windows per run.** The windows travel as a task value, at most 48 KiB. `plan`
  refuses a larger plan before it writes anything, with the fix in the message: raise `window_days`
  or split the range. Six years of daily windows fail; the same range in weekly windows (314) runs.

The driver is the worked example for one table. The reusable parts are the library's planner and
log (`dataplatform.backfill`); another table needs its own window query, which returns only rows
inside the window, and its own target and window column.

## Settings (job parameters)

| Parameter | Default | Meaning |
|---|---|---|
| `start_date` | `2026-01-05` | first day of the range, ISO date (inclusive) |
| `end_date` | `2026-01-07` | day after the last day (exclusive) |
| `window_days` | `1` | days per window; the last window is shorter when the range does not divide |
| `restart` | `false` | `true` redoes windows already logged as done; anything but `true` or `false` stops the task |

The tasks also receive `--catalog`, `--gold-schema`, `--ops-schema` and `--query-file` from the
bundle variables (personal schemas in dev). Start a run with other dates from the bundle folder:

```bash
cd bundles/reference
databricks bundle run reference_s09_backfill -t dev --profile <your-profile> \
  --params start_date=2026-01-01,end_date=2026-02-01,window_days=7
```

The step-by-step guide is [Run a backfill](../how-to/run-backfill.md).

## Selective full refresh (pipeline tables)

A pipeline's tables are reprocessed by the pipeline. A full refresh of one table empties it and
recomputes it from its sources, leaving the pipeline's other tables as they are:

```bash
cd bundles/reference
databricks bundle run reference_s06_silver --full-refresh s06_order_lines \
  -t dev --profile <your-profile>
```

- List several tables in one quoted, space-separated list (`--full-refresh "<table> <table>"`) or
  repeat the flag; `--full-refresh-all` resets the whole pipeline.
- A refreshed table is rebuilt from what its sources still hold: silver from bronze, bronze from
  the landing files still in the volume. Keep bronze raw so silver can be rebuilt after a parsing or
  rule change (s03 and s06 rely on this).
- The scenario READMEs name the table to refresh after each kind of change: a rule change in
  [s06](../../src/pipelines/s06_silver/README.md), keys or SCD type of a source in
  [s08](../../src/pipelines/s08_metadata_driven/README.md), an SCD history in
  [s05](../../src/pipelines/s05_cdc_scd/README.md), a new API field in
  [s03](../../src/pipelines/s03_saas_api/README.md).
- In a job, a `pipeline_task` with `full_refresh: true` is not selective: it resets every table of the
  pipeline
  ([condition_and_run_job.job.yml](../../bundles/_shared/resource-library/resources/condition_and_run_job.job.yml)
  refreshes on request;
  [reference_reset.job.yml](../../bundles/reference/resources/reference_reset.job.yml) refreshes
  every reference pipeline in order).

## Recovery

| Situation | What to do |
|---|---|
| A window failed after its retry | Fix the cause, then repair the run: only the failed iterations run again (Repair run in the UI, or `databricks jobs repair-run <run-id> --rerun-all-failed-tasks --profile <your-profile>`) |
| The run was cancelled or hit its 4-hour timeout | Start a new run with the same range and `restart=false`: `plan` skips the windows already logged |
| The query changed and done windows must be rebuilt | Run the range again with `restart=true`, or with only the affected dates |
| `plan` failed with the 48 KiB message | Raise `window_days` or split the range into several runs |
| The results look wrong | Run the range again: windows replace their slice, nothing is duplicated |

Failure mails go to `notification_emails`. The platform-wide procedures are in the
[runbooks](../operations/runbooks.md). In the reference domain, `reference_reset` drops the s09
table and its log with the rest of the scenario data.

## Tests

- [test_backfill_driver.py](../../tests/unit/test_backfill_driver.py): `plan` creates the target
  and hands the pending windows to the for_each task, resumes after the logged windows (and redoes
  them with `restart`), refuses more windows than a task value holds without writing anything; the
  query returns only the window's rows; `write_window` overwrites exactly the window; arguments
  and their error messages.
- [test_cdc_backfill_reconcile.py](../../tests/unit/test_cdc_backfill_reconcile.py): windows,
  planning, pending windows and the log's statements (values as parameters).
- [test_reference_e2e.py](../../tests/integration/test_reference_e2e.py): after `reference_e2e` in
  test, both windows are logged with a run id and the table holds the expected rows.
- [test_bundles.py](../../tests/bundles/test_bundles.py): `reference_reset` drops the tables the
  driver writes (names read from the job's arguments and the driver's constants).

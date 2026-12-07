# Run a backfill

Use this guide to rebuild a date range of a table: the history copied once during a migration, a
logic fix that changes past results, a late correction in a source. Which way depends on who owns
the table:

| Table | Recommended | Why |
|---|---|---|
| Written by a job (outside a pipeline), with a date column | the backfill job, one window at a time (part A) | windows replace their slice, a failure costs one window, a new run skips the windows done |
| Owned by a Lakeflow pipeline (streaming table, materialized view) | a selective full refresh of that table (part B) | the pipeline owns its checkpoints and AUTO CDC state; writing into its tables from outside breaks them |

The pattern, its files and its limits are in [s09 backfill and reprocessing](../patterns/s09-backfill.md).
The reference job `reference_s09_backfill` rebuilds `s09_sales_by_outlet_day` from the s07 gold
tables; it is the worked example below.

## Prerequisites

- The bundle is deployed to the target: your dev copy
  (`uv run just deploy bundles/reference <your-profile>`), or CI's deployment in test.
  `bundles/reference` deploys to dev and test only.
- The sources still hold the range: for the reference job, the s07 tables `fact_order_lines` and
  `dim_outlet` for those dates; for a pipeline table, the landing files or bronze rows it is
  rebuilt from.
- Rights to run: you run your own dev deployment; in test engineers have `CAN_RUN`; in prod
  engineers have `CAN_VIEW`, so a prod backfill is run by the platform team
  ([permissions.yml](../../bundles/_shared/permissions.yml)).

## Steps

### A. A table written by a job

1. **Choose the range and the window.** The job parameters
   ([s09_backfill.job.yml](../../bundles/reference/resources/s09_backfill.job.yml)):

    | Parameter | Default | Meaning |
    |---|---|---|
    | `start_date` | `2026-01-05` | first day, ISO date, inclusive |
    | `end_date` | `2026-01-07` | day after the last day: exclusive |
    | `window_days` | `1` | days per window; the last window is shorter when the range does not divide |
    | `restart` | `false` | `true` redoes windows the backfill log already records as done |

    One run holds about 1,000 windows (the window list travels as a 48 KiB task value): six years
    of daily windows fail at `plan`, the same range in weekly windows runs. The job runs one
    backfill at a time (`max_concurrent_runs: 1`, further runs queue) and one window at a time.

1. **Start the run in dev**, from the bundle folder:

    ```bash
    cd bundles/reference
    databricks bundle run reference_s09_backfill -t dev --profile <your-profile> \
      --params start_date=2026-01-01,end_date=2026-02-01,window_days=7,restart=false
    ```

    The same from the repository root with the CI script, which waits for the run and fails when
    the run fails (`name=value` pairs become job parameters):

    ```bash
    DATABRICKS_CONFIG_PROFILE=<your-profile> bash ci/scripts/bundle-run.sh bundles/reference dev \
      reference_s09_backfill start_date=2026-01-01 end_date=2026-02-01 window_days=7
    ```

1. **Start the run in test (or prod).** CI deployed the job as the deploy service principal, so
   `bundle run -t test` from your machine would not find the deployment. Start the job by ID
   (with `--json`, the job ID goes into the JSON, not on the command line; `--no-wait` prints the
   run ID instead of waiting for a run of several hours):

    ```bash
    databricks jobs list --name reference_s09_backfill --profile <your-profile>
    databricks jobs run-now --no-wait --profile <your-profile> --json '{
      "job_id": <job-id>,
      "job_parameters": {
        "start_date": "2026-01-01", "end_date": "2026-02-01", "window_days": "7", "restart": "false"
      }
    }'
    ```

1. **Follow the run.** `plan` lists the pending windows (task values `windows` and
   `window_count`); `has_windows` skips the loop when nothing is left; `windows` runs
   `backfill_driver.py window` once per window. Each finished window is a row of the backfill log
   `backfill_log` in the ops schema. Failure mails go to `notification_emails`.

1. **Recover from a failure** ([recovery in s09](../patterns/s09-backfill.md)):

    | Situation | Do |
    |---|---|
    | A window failed after its retry | fix the cause, then repair the run: only the failed iterations run again (`databricks jobs repair-run <run-id> --rerun-all-failed-tasks --profile <your-profile>`, or Repair run in the UI) |
    | The run was cancelled or timed out (4 hours) | start a new run with the same range and `restart=false`: the logged windows are skipped |
    | The query changed and done windows must be rebuilt | run the range again with `restart=true` |
    | `plan` stopped at the 48 KiB limit | raise `window_days` or split the range into several runs |

    `databricks jobs list-runs --job-id <job-id> --limit 5 --profile <your-profile>` gives the run
    IDs.

1. **Another table.** The driver is the worked example for one table: its target, log and window
   column are constants of [backfill_driver.py](../../src/jobs/backfill_driver.py)
   (`TARGET_TABLE`, `LOG_TABLE`, `WINDOW_COLUMN`) and its query is
   [s09_sales_by_outlet_day.sql](../../src/jobs/sql/s09_sales_by_outlet_day.sql). A product that
   backfills its own table writes its own window query (named parameters `:window_start` and
   `:window_end`, returning only rows inside the window), its own driver on the library's planner
   and log (`dataplatform.backfill`, [planner.py](../../src/dataplatform/src/dataplatform/backfill/planner.py),
   [log.py](../../src/dataplatform/src/dataplatform/backfill/log.py)) and a job like
   `s09_backfill.job.yml`.

### B. Tables owned by a pipeline

1. **Pick the tables.** A full refresh empties a table and recomputes it from what its sources
   still hold: silver from bronze, bronze from the landing files still in the volume. Refresh the
   table whose logic changed and the tables downstream of it; the pipeline's other tables keep
   their state. The scenario READMEs name the table to refresh after each kind of change (a rule
   change in [s06](../../src/pipelines/s06_silver/README.md), keys or SCD type in
   [s08](../../src/pipelines/s08_metadata_driven/README.md), SCD history in
   [s05](../../src/pipelines/s05_cdc_scd/README.md)).

1. **Run the refresh in dev**, from the bundle folder:

    ```bash
    cd bundles/<domain>/<product>
    databricks bundle run <pipeline_key> --full-refresh "<table> <table>" --profile <your-profile>
    ```

    Several tables go in one quoted, space-separated list, or repeat the flag
    (`--full-refresh <table> --full-refresh <table>`). `--full-refresh-all` resets every table of
    the pipeline; `--refresh <table>` updates a table without resetting it. In the reference
    bundle, after a rule change in s06:

    ```bash
    cd bundles/reference
    databricks bundle run reference_s06_silver --full-refresh s06_order_lines -t dev \
      --profile <your-profile>
    ```

1. **In test or prod**, start the update by pipeline ID:

    ```bash
    databricks pipelines list-pipelines --filter "name LIKE '%<product>%'" --profile <your-profile>
    databricks pipelines start-update <pipeline-id> --profile <your-profile> \
      --json '{"full_refresh_selection": ["<table>"]}'
    ```

    A job's `pipeline_task` with `full_refresh: true`
    ([condition_and_run_job.job.yml](../../bundles/_shared/resource-library/resources/condition_and_run_job.job.yml))
    is not selective: it resets every table of the pipeline, and each table loses the rows its
    sources no longer hold ([full refresh](../operations/runbooks.md#pipeline-full-refresh)).
    For a one-off load of history into a pipeline table, use a once append flow
    (`@dp.append_flow(once=True)`) in the pipeline instead.

## Verify

- Part A: every window of the range is logged and the table holds the range:

    ```sql
    SELECT * FROM dev_reference.dev_<user>_reference_ops.backfill_log ORDER BY window_start;
    SELECT order_date, count(*) FROM dev_reference.dev_<user>_reference_gold.s09_sales_by_outlet_day
    WHERE order_date >= DATE'2026-01-01' AND order_date < DATE'2026-02-01'
    GROUP BY order_date ORDER BY order_date;
    ```

    In test the schemas are the shared `ops` and `gold` of `test_reference`. Running the same
    range again changes nothing: each window replaces its own slice.
- Part B: the pipeline update finished, and the table's row count matches its source; the update
  is in the pipeline's event log (`<product>_pipeline_event_log` in the ops schema).
- The unit tests of the pattern pass:
  `uv run --frozen pytest tests/unit/test_backfill_driver.py -q`.

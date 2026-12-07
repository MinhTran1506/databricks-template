# Migrate a Synapse stored procedure

Use this guide to move one stored procedure of a Synapse dedicated SQL pool to Databricks:
inventory, conversion with Lakebridge, review, a SQL file task in a data product, and
reconciliation of the table it loads. The construct-by-construct reference is
[Synapse to Databricks](../migration/synapse-mapping.md); the order of the work for a whole wave is
the [phased approach](../migration/phased-approach.md).

The worked example is [05_stored_procedure](../../migration/synapse/examples/05_stored_procedure/synapse.sql):
a procedure that loads one day of `fact_sales_daily` through a temporary table, with `THROW` and
`TRY/CATCH` logging. Its conversion,
[databricks.sql](../../migration/synapse/examples/05_stored_procedure/databricks.sql), is a SQL
script run by a SQL file task; the reference job `reference_sql_examples` runs it on sample data.

## Prerequisites

- The pool's objects in the inventory: [inventory.sql](../../migration/synapse/scripts/inventory.sql)
  run against the pool (the command is in its header), saved as
  [synapse_objects.csv](../../migration/inventory/synapse_objects.csv).
- Lakebridge installed against a dev workspace, with your own user
  ([install](../../migration/lakebridge/README.md#install)): Python 3.10 to 3.14, Java 21 or later.
- The target data product, generated from the template ([Add a domain or team](add-domain.md)),
  and the tables the procedure reads, already loaded in Databricks or readable through the foreign
  catalog `<env>_synapse_dw` (layer 30 `connections` and `foreign_catalogs`).
- The SQL warehouse `<env>-etl` (Terraform layer 30), which SQL file tasks run on.

## Steps

1. **Find the procedure in the inventory.** Its row in `synapse_objects.csv` gives its size
   (`definition_lines`) and the columns to fill as you go: `wave`, `target_object`,
   `conversion`, `owner` and `status` (`converting`; values in the
   [inventory README](../../migration/inventory/README.md)).

1. **Export and transpile.** Export the procedure as one `.sql` file (SSMS or Azure Data Studio
   "Generate Scripts"), then convert it with Lakebridge, Morpheus first:

    ```bash
    databricks labs lakebridge transpile \
      --transpiler-config-path ~/.databricks/labs/remorph-transpilers/databricks-morph-plugin/lib/config.yml \
      --source-dialect synapse \
      --input-source <exported code> \
      --output-folder <converted code> \
      --error-file-path <reports>/transpile-errors.log \
      --catalog-name <dev catalog> --schema-name <scratch schema> \
      --profile <your-profile>
    ```

    Validation stays on: each statement is compiled on the workspace of `--profile`, your dev
    workspace. The error file is the
    review list; compare with BladeBridge on the files Morpheus reports as errors
    ([transpile](../../migration/lakebridge/README.md#transpile)).

1. **Review against the mapping.** A transpiler converts syntax, not meaning. Check the converted
   script against [statements and procedural code](../migration/synapse-mapping.md#statements-and-procedural-code)
   and [functions and semantics](../migration/synapse-mapping.md#functions-and-semantics)
   (collation, `DATEDIFF`, NULL concatenation, integer division). For a load procedure like the
   example:

    | T-SQL | Databricks SQL |
    |---|---|
    | procedure parameter `@load_date` | parameter marker `:load_date`, checked and typed once (`try_cast`) |
    | `THROW 50001, '...'` | `SIGNAL SQLSTATE '22023' SET MESSAGE_TEXT = '...'` |
    | `BEGIN TRY` / `BEGIN CATCH` with a log row | `DECLARE EXIT HANDLER FOR SQLEXCEPTION`: `GET DIAGNOSTICS`, the log row, `RESIGNAL` so the task fails |
    | `#temp` + `DELETE` + `INSERT` in a transaction | one `INSERT INTO ... REPLACE WHERE` (one atomic commit) |
    | `@@ROWCOUNT` | a count of the rows of the day after the replace |

1. **Choose the form.** Recommended: a SQL file run by a SQL file task, versioned and deployed
   with the bundle. The file is a SQL script (`BEGIN ... END`); that a SQL file task runs such a
   compound statement is [STATUS UNCONFIRMED] in the documentation, and the workspace integration
   suite runs example 05 to check it (fallback: a notebook task with the script in a SQL cell).
   Alternatives: `CREATE PROCEDURE` (Databricks SQL, DBR 17.0 and later, Unity Catalog) when
   other SQL must `CALL` the logic by name; a pipeline when the procedure rebuilds a table every
   night that could be loaded incrementally ([Add a table](add-table.md)).

1. **Parameterize.** No catalog or schema in the code: the file starts with
   `USE CATALOG IDENTIFIER(:catalog);` and `USE SCHEMA IDENTIFIER(:schema);`, and every value
   arrives as a parameter marker, never concatenated into the SQL.

1. **Add the file and its task to the product.** Save the script as
   `bundles/<domain>/<product>/src/sql/<procedure>.sql` and run it from a job, as
   [sql_examples.job.yml](../../bundles/reference/resources/sql_examples.job.yml) runs the
   examples:

    ```yaml
    resources:
      jobs:
        load_daily_sales:
          name: ${var.product}_load_daily_sales
          parameters:
            - name: load_date
              # empty: the day before the run (scheduled runs); a backfill or re-run sets yyyy-MM-dd
              default: ""
          max_concurrent_runs: 1
          email_notifications:
            on_failure: ${var.notification_emails}
          tasks:
            - task_key: load_daily_sales
              sql_task:
                warehouse_id: ${var.warehouse_id} # the <env>-etl warehouse
                file:
                  path: ../src/sql/load_daily_sales.sql
                parameters:
                  catalog: ${var.catalog}
                  schema: ${var.gold_schema}
                  load_date: "{{job.parameters.load_date}}"
    ```

    The task passes exactly the parameter markers the file reads: `tests/contract/test_sql_tasks.py`
    checks every SQL file task of `bundles/` and `migration/` for this. Put the job in
    `resources/<product>.job.yml` or a new `resources/*.yml` file of the product.

1. **Validate, deploy to dev and run one day.**

    ```bash
    uv run --frozen pytest tests/contract/test_sql_tasks.py -q
    uv run just validate bundles/<domain>/<product>
    uv run just deploy bundles/<domain>/<product> <your-profile>
    cd bundles/<domain>/<product>
    databricks bundle run load_daily_sales --params load_date=2026-01-15 --profile <your-profile>
    ```

1. **Load the history.** Copy past data once, table by table, with `CREATE TABLE ... AS SELECT`
   from the foreign catalog `<env>_synapse_dw` (filter large tables by date range), or run the
   task for each day of a range with the backfill pattern ([Run a backfill](run-backfill.md)).

1. **Reconcile.** Add the table the procedure loads to the wave file
   `migration/reconciliation/config/waves/<wave>.yml` (`source` in Synapse, `target` in the
   domain catalog, `keys`, `group_by` and `measures`;
   [describe the wave](../migration/reconciliation.md#1-describe-the-wave)), then run the wave's
   job from `migration/reconciliation`:

    ```bash
    databricks bundle run reconciliation_<wave> -t dev --profile <your-profile>
    ```

    Set `status` to `parallel run` while both sides load, and to `reconciled` once the table passes
    for the agreed number of consecutive runs. The cutover follows the
    [cutover checklist](../../migration/cutover/checklist.md).

## Verify

- `uv run --frozen pytest tests/contract/test_sql_tasks.py -q` passes, and the bundle validates for
  every target (`uv run just validate bundles/<domain>/<product> prod`).
- The dev run succeeded and logged itself, in your personal gold schema:

    ```sql
    SELECT procedure_name, load_date, row_count, status, message
    FROM dev_<domain>.dev_<user>_<product>_gold.load_log
    ORDER BY logged_at DESC;
    ```

    A run with an invalid date (`--params load_date=2999-01-01`) fails the job and logs `failed`
    with the message: the error handling works.
- Running the same day twice gives the same rows: `REPLACE WHERE` replaces the day.
- The reconciliation results pass for the table
  ([read the results](../migration/reconciliation.md#3-read-the-results)), and the inventory row
  reads `reconciled`.

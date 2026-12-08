# Chapter 15: Hands-on walkthroughs

## What you'll learn

- How to generate a new data product, run it in your dev workspace, and clean up after yourself.
- How a new source system travels from a Terraform change to a product running in prod, through
  both pipelines and their approvals.
- How to run, repeat and recover a backfill, and see for yourself that it is idempotent.
- How one real ADF pipeline, a SQL Server watermark copy, becomes a Lakeflow Connect product, and
  how it is run in parallel, reconciled and cut over.
- How one Synapse stored procedure becomes a SQL file task, with its error handling tested.

The earlier chapters explained the parts one at a time. This chapter puts them together in five
walkthroughs, each a sequence you can follow at your desk. The steps are short and point to the
chapter that explains each one. The [how-to guides](../how-to/index.md) hold the full checklists,
and the walkthroughs link to them rather than repeat them.

Every walkthrough follows the conventions of the how-to guides:

- Commands run from the repository root unless a step changes directory. Never run `uv run` inside
  a product folder: it has its own `pyproject.toml`, which is not a member of the repository's uv
  workspace, so uv would resolve a separate environment instead of the one locked in `uv.lock`
  ([Chapter 5](05-python-and-uv.md)). The `databricks` CLI commands inside bundle folders are fine.
- `--profile <your-profile>` is the Databricks CLI profile of your dev workspace. Nothing picks a
  profile for you.
- `<user>` is the short name development mode puts in front of your personal schemas ([Chapter 6](06-bundles.md)),
  for example `dev_jdoe_returns_gold`.
- Every step that deploys or runs something on Databricks, applies Terraform or goes through CI is
  **built, not yet run**: no workspace exists yet ([Introduction](00-introduction.md)). The
  results these pages describe are what the code is written to produce. Check them the first
  time, and expect small fixes.

| Walkthrough | You touch | Environments |
|---|---|---|
| 1. A new data product in dev | the template, one bundle | dev |
| 2. A new source, all the way to prod | Terraform tfvars, one bundle, CI | dev, test, prod |
| 3. A backfill, run twice | the reference bundle | dev |
| 4. An ADF SQL Server copy | ADF export, Terraform, a Lakeflow Connect product, a wave file | dev, then the waves |
| 5. A Synapse stored procedure | a SQL file, a job, a wave file | dev, then the waves |

## Walkthrough 1: a new data product in dev

**Goal.** The sales domain receives product returns as JSON files from its CRM. You build the
product `sales/returns` and see it run in your dev workspace, without touching anyone else's work.

```mermaid
flowchart LR
  g["generate<br/>new-product"] --> f["fill in<br/>placeholders"] --> r["register:<br/>CI paths, CODEOWNERS"] --> v["validate<br/>and test"] --> d["deploy<br/>your dev copy"] --> run["drop a file,<br/>run the job"] --> c["check gold,<br/>destroy"]
```

**Before you start.** The domain and source must exist in Terraform layer 30. They do here:
`infra/envs/dev/30-databricks-workspace.tfvars` lists `sources = ["sap", "crm"]` for `sales`. You
need a dev profile and membership of `grp-dbx-sales-engineers`.

1. **Generate the product** ([Chapter 6](06-bundles.md)):

    ```bash
    uv run just new-product sales <your-profile>
    ```

    The recipe runs `databricks bundle init templates/data-product --output-dir bundles/sales`.
    Answer the prompts:

    | Prompt | Answer | Why |
    |---|---|---|
    | `domain` | `sales` | the same domain, so the bundle lands in `bundles/sales/returns` |
    | `product_name` | `returns` | folder, bundle, table, job and pipeline names |
    | `source_system` | `crm` | the bronze schema `bronze_crm` and the landing folder |
    | `owner_group`, `engineers_group`, `consumers_group` | the real group names | the defaults are the sales example's groups |
    | `cost_center`, `data_classification` | your values | two of the six mandatory tags ([Chapter 12](12-governance-security.md)) |
    | `ingestion_pattern` | `autoloader` | files dropped in landing ([Chapter 8](08-ingestion.md)) |
    | `source_format` | `json` | |
    | `key_column`, `date_column`, `sequence_column` | `return_id`, `return_date`, `updated_at` | silver keeps the latest row per key; gold counts per day |
    | `include_dashboard`, `include_dbt` | `yes`, `no` | |

1. **Read what you got.** The generated tree is the one of `bundles/sales/orders`, the example
   generated from `templates/data-product/examples/sales_orders.json`: a `databricks.yml` with only
   the product's variables, a serverless pipeline (bronze, silver, gold), a job with a file
   arrival trigger, the business logic in `src/returns_lib/transformations.py`, its unit tests, a
   README and two snippet files.

1. **Replace the placeholders.** `grep -rn "<<FILL_ME>>" bundles/sales/returns` finds them: the
   failure distribution list `notification_emails` and the Git team in `CODEOWNERS.snippet`.

1. **Register the bundle.** Paste `ci-paths.snippet` under `bundles:` in `ci/bundle-paths.yml`
   and the line of `CODEOWNERS.snippet` into `.github/CODEOWNERS`, then delete both snippets. A
   bundle missing from the registry fails the contract tests ([Chapter 13](13-cicd-testing.md)).

1. **Validate and test**, offline:

    ```bash
    uv run just validate bundles/sales/returns          # dev
    uv run just validate bundles/sales/returns prod
    uv run just test                                    # includes the product's own tests
    ```

    `validate` runs `bundle validate --strict` against the fake workspace, then the conformance
    check ([Chapter 6](06-bundles.md)). `test` runs each product's tests with its own `pyproject.toml` settings, from
    the root.

1. **Deploy your dev copy:**

    ```bash
    uv run just deploy bundles/sales/returns <your-profile>
    ```

    Development mode creates your personal schemas (`dev_<user>_returns_bronze_crm`,
    `dev_<user>_returns_silver`, `dev_<user>_returns_gold`, `dev_<user>_returns_ops`) and prefixes
    the job and pipeline names. The file arrival trigger is deployed **paused**, as every trigger in
    dev.

1. **Drop a file and run.** The landing folder is `/Volumes/dev_sales/landing/crm/returns/`.
   Write a small JSON file with the three columns you named, upload it, and start the job from the
   bundle folder:

    ```bash
    databricks fs cp ./returns-0001.json dbfs:/Volumes/dev_sales/landing/crm/returns/ --profile <your-profile>
    cd bundles/sales/returns
    databricks bundle run returns_job -t dev --profile <your-profile>
    ```

    The `dbfs:` prefix is how the CLI addresses a Unity Catalog volume.

1. **Check the result** in a SQL editor:

    ```sql
    SELECT * FROM dev_sales.dev_<user>_returns_gold.returns_by_day ORDER BY day;
    SELECT _source_file, count(*) FROM dev_sales.dev_<user>_returns_bronze_crm.returns GROUP BY ALL;
    ```

    Run the job again without a new file: bronze gains no rows, because Auto Loader reads each file
    once ([Chapter 8](08-ingestion.md)).

1. **Clean up** when you no longer need the copy:

    ```bash
    databricks bundle destroy -t dev --profile <your-profile>
    ```

    It removes your jobs, pipelines, dashboard and personal schemas.

!!! warning "Pitfall"
    The landing volume is **not** personal: every developer's copy of a product reads the same
    `/Volumes/dev_sales/landing/crm/returns/` folder, and `bundle destroy` leaves your files there.
    Delete your test files yourself (`databricks fs rm`), and agree with your colleagues on what
    lives in a shared dev landing folder.

From here, regenerate the configuration reference, which lists every bundle's variables
(`uv run --frozen python ci/scripts/config_reference.py --write`; lint fails while it is stale).
A pull request with the bundle, the registry entry, the CODEOWNERS line and the reference then
takes the product to test and prod (walkthrough 2 follows that path).

## Walkthrough 2: a new source, all the way to prod

**Goal.** The tills in the shops (`pos`) start exporting receipts as CSV files. The sales domain
needs a new source and a product `sales/receipts` that runs in prod. This walkthrough is about the
**path**: two pull requests, two pipelines, and five approvals on GitHub (plan and apply for test
and for prod, then the prod deployment) or three on Azure DevOps (each apply, then the prod
deployment).

```mermaid
flowchart LR
  tf["PR 1: tfvars<br/>sources += pos"] --> tfp["Terraform: dev,<br/>test, prod<br/>(approvals)"]
  tfp --> prod1[("bronze_pos and<br/>landing.pos exist<br/>everywhere")]
  prod1 --> pr2["PR 2: the product<br/>bundle"]
  pr2 --> cd["CD: test,<br/>prod approval, prod"]
  cd --> live["prod job:<br/>trigger active"]
```

1. **Add the source in Terraform** ([add a source](../how-to/add-source.md)). In each of
   `infra/envs/{dev,test,prod}/30-databricks-workspace.tfvars`, add the name to the domain:

    ```hcl
    sales = {
      comment         = "Sales and commercial data products."
      sources         = ["sap", "crm", "pos"] # pos is the new source
      engineers_group = "grp-dbx-sales-engineers"
      analysts_group  = "grp-dbx-sales-analysts"
      tags            = { data_classification = "confidential" }
    }
    ```

    Layer 30 turns the name into the schema `bronze_pos` and the external volume `landing.pos`,
    and both inherit the catalog's grants ([Chapter 4](04-infrastructure.md)). A file feed needs no connection.

1. **Plan dev** from a machine in the platform network (the state storage and the workspace are
   private), signed in with `az login`:

    ```bash
    uv run just tf-plan 30-databricks-workspace dev
    ```

    The plan must only **add**: a schema and a volume. A plan that replaces or destroys a schema is
    wrong. Stop and read it.

1. **Open pull request 1.** CI checks it and posts the plan of the changed dev layer ([Chapter 13](13-cicd-testing.md)).
   After the merge, the Terraform pipeline applies dev, then plans test, waits for the
   `infra-test` approval, applies, and does the same for prod. On GitHub the reviewers approve
   twice per environment: the plan job, then the apply job.

1. **Check that the place exists**, in each environment's SQL editor:

    ```sql
    SHOW SCHEMAS IN prod_sales LIKE 'bronze_*';
    DESCRIBE VOLUME prod_sales.landing.pos;
    ```

1. **Build the product**, as in walkthrough 1, with `product_name` `receipts`, `source_system`
   `pos` and `source_format` `csv`. Deploy and run it in dev. Then regenerate the configuration
   reference, which lists the new bundle's variables, and lint:

    ```bash
    uv run --frozen python ci/scripts/config_reference.py --write
    uv run just lint
    ```

1. **Open pull request 2** with the bundle, the registry entry, the CODEOWNERS line and the
   reference. CI validates **every** bundle for every target, including prod, against the fake
   workspace. Change detection selects `bundles/sales/receipts` for test and prod, from its
   registry entry.

1. **Follow it to prod.** After the merge, CD deploys the bundle to test as the test deploy service
   principal. The integration suite does not run, because the reference bundle did not change.
   Then the deployment waits for the `prod` approval, and someone other than the person who
   pushed approves it. In prod, the job runs as the run service principal, and its file arrival
   trigger is **active**.

1. **Point the source at prod.** The tills' export writes to the landing container's folder for
   `prod_sales` and `pos` (layer 30 output `volume_paths` lists the volumes), under `receipts/`. The
   next file starts the job, and a burst of files becomes one run.

1. **Check prod** without being able to run anything there (engineers view prod):

    ```bash
    databricks jobs list --name sales_receipts --profile <your-prod-profile>
    databricks jobs get <job-id> --profile <your-prod-profile>
    ```

    `settings.trigger.file_arrival.url` is the landing folder and `settings.trigger.pause_status`
    is `UNPAUSED`. The first failure would reach the product's `notification_emails` directly, and
    the hourly `job_failures` alert later ([Chapter 14](14-operations.md)).

!!! warning "Pitfall"
    Merge the Terraform change and let it reach prod **before** the product's pull request. The
    product reads and writes `bronze_pos` and watches `landing.pos`, so while they are missing its
    test deployment, or at the latest its first run, fails. A brand-new **domain** has one more ordering rule: its tag value
    goes into prod's `governed_tags` in a pull request of its own, first
    ([add a domain](../how-to/add-domain.md), step 1).

## Walkthrough 3: a backfill, run twice

**Goal.** See the backfill pattern of [Chapter 10](10-quality-backfill-reconciliation.md) work, and see that running it again changes
nothing. The reference job `reference_s09_backfill` rebuilds `s09_sales_by_outlet_day` from the s07
gold tables, one window at a time.

```mermaid
flowchart LR
  dep["deploy<br/>bundles/reference"] --> e2e["reference_e2e:<br/>seed, pipelines,<br/>first backfill"] --> log["read<br/>backfill_log"] --> again["same range:<br/>nothing to do"] --> rs["restart=true:<br/>same table"]
```

1. **Deploy the reference bundle** to dev and run the end-to-end job once. It seeds the sample
   data, runs the pipelines up to s07 gold, and ends with a first backfill of 2026-01-05 to
   2026-01-07 (the sample data's days):

    ```bash
    uv run just deploy bundles/reference <your-profile>
    cd bundles/reference
    databricks bundle run reference_e2e -t dev --profile <your-profile> --params seed_batches=1
    ```

1. **Read the log and the table:**

    ```sql
    SELECT * FROM dev_reference.dev_<user>_reference_ops.backfill_log ORDER BY window_start;
    SELECT order_date, count(*) AS table_rows, sum(order_lines) AS order_lines, sum(net_amount) AS net_amount
    FROM dev_reference.dev_<user>_reference_gold.s09_sales_by_outlet_day
    GROUP BY order_date ORDER BY order_date;
    ```

    Two windows of one day each, `[2026-01-05, 2026-01-06)` and `[2026-01-06, 2026-01-07)`, are
    logged as done (`window_days` defaults to 1). Note the counts and totals. The table has one row
    per day, outlet, country, channel and currency, with the sums of
    `src/jobs/sql/s09_sales_by_outlet_day.sql`.

1. **Run the same range again:**

    ```bash
    databricks bundle run reference_s09_backfill -t dev --profile <your-profile> \
      --params start_date=2026-01-05,end_date=2026-01-07,window_days=1,restart=false
    ```

    The `plan` task finds both windows in the log, so `has_windows` is false and the loop is
    skipped. Nothing was written. This is what makes a failed backfill of hundreds of windows
    resumable: a new run starts where the last one stopped.

1. **Redo it on purpose:** the same command with `restart=true`. Both windows run again, each
   replacing exactly its slice with `replaceWhere`. Run the query of step 2: the counts and totals
   are the same as before.

1. **Recover from a failure.** When a window fails after its retry, fix the cause and repair the
   run: `databricks jobs repair-run <run-id> --rerun-all-failed-tasks --profile <your-profile>`
   reruns only the failed iterations. A cancelled or timed-out run is started again with
   `restart=false` ([run a backfill](../how-to/run-backfill.md)).

!!! warning "Pitfall"
    `reference_e2e` seeds the sample files into the **shared** dev landing volume, and
    `reference_reset` empties it for everyone ([Chapter 10](10-quality-backfill-reconciliation.md)). Run the end-to-end job freely, but
    warn your colleagues before a reset. And the end-to-end job itself runs the backfill with
    `restart=true`, so each of its runs rebuilds the two windows: only your own runs with
    `restart=false` show the skip.

## Walkthrough 4: an ADF SQL Server copy becomes Lakeflow Connect

**Goal.** Migrate the example factory's `pl_sqlserver_incremental`: a watermark copy of one ERP
table, on SQL Server behind a self-hosted integration runtime, into staging Parquet for Synapse.
It is part of the sales wave. [Chapter 11](11-migration.md) explains the method. This walkthrough applies it to a
database source, the case the [ADF how-to](../how-to/migrate-adf-pipeline.md) does not show (its
example is a file feed).

```mermaid
flowchart LR
  inv["inventory<br/>row"] --> map["map the<br/>pattern"] --> prep["source: CT/CDC,<br/>network, secrets"] --> tf["Terraform:<br/>source + connection"] --> prod["product:<br/>lakeflow-connect"] --> par["parallel run,<br/>reconcile"] --> cut["cut over,<br/>decommission"]
```

1. **Read its inventory row.** The script reads the exported factory and needs no Azure access:

    ```bash
    uv run --frozen python migration/adf/scripts/adf_inventory.py migration/adf/examples/factory --output adf_pipelines.csv
    ```

    The row for `pl_sqlserver_incremental` says:

    | Column | Value | Tells you |
    |---|---|---|
    | `activity_types` | `Copy;Lookup;SqlServerStoredProcedure` | read the old watermark, copy the changed rows, write the new watermark |
    | `schedule` | `called by pl_daily_orchestration` | no trigger of its own: an orchestration pipeline runs it |
    | `integration_runtimes` | `AutoResolveIntegrationRuntime;ir_selfhosted` | the self-hosted runtime means the source is on-premises or in a private network |
    | `complexity` | `simple` | |
    | `suggested_target` | `Lakeflow Connect, else JDBC watermark job (s02)` | |

    Copy the row into `migration/inventory/adf_pipelines.csv` with `wave`, `owner` and `status`
    `converting`.

1. **Map the pattern, not the activities.** The three activities exist to remember what was
   copied. Lakeflow Connect's SQL Server connector (GA, no banner) reads the database's **change tracking or
   change data capture** instead, so the watermark, its control table `etl.load_control` and its
   stored procedure disappear, and deletes arrive too, which a `modified_at > watermark` query
   never sees ([Chapter 8](08-ingestion.md)). The staging Parquet disappears as well: the ingestion pipeline writes
   bronze directly.

1. **Prepare the source**, with its owners. The database administrator enables change tracking
   (or CDC) on the tables and creates a technical user. The network team gives the workspace VNet,
   where the gateway runs, a route to the server: what the self-hosted runtime did for ADF. The
   user and password go into each environment's Key Vault as `erp-sql-user` and
   `erp-sql-password`. Only those names enter the repository.

1. **Add the source and the connection in Terraform**, in all three environments' layer 30 tfvars:
   `erp` in `domains.sales.sources`, and the connection, which the dev file already shows as a
   commented example:

    ```hcl
    connections = {
      dev_erp_sqlserver = {
        connection_type = "SQLSERVER"
        options         = { host = "<server>.database.windows.net", port = "1433", trustServerCertificate = "false" }
        secret_options  = { user = "erp-sql-user", password = "erp-sql-password" }
        grants          = { "grp-dbx-sales-engineers" = ["USE_CONNECTION"] }
      }
    }
    ```

    - The key is `<env>_erp_sqlserver`. Bundles add the environment prefix themselves.
    - `secret_options` name Key Vault secrets. Terraform reads them as ephemeral values and writes
      them to the connection only, never to its state ([Chapter 12](12-governance-security.md)).
    - `grants` go to whoever runs the ingestion: the engineers in dev, where a pipeline runs as the
      engineer who deployed it, and the run service principal's application ID in test and prod.

    Plan, open the pull request and let it reach prod, as in walkthrough 2.

1. **Generate the product** with `ingestion_pattern` `lakeflow-connect`, `source_system` `erp`,
   `connection_name` `erp_sqlserver` and `product_name` `order_lines`. Set `source_database`,
   `source_schema` and `source_table` in `databricks.yml` (`<<FILL_ME>>`). The template writes
   three pipelines and one job:

    | Resource | Role |
    |---|---|
    | `order_lines_gateway` | reads the changes continuously, on classic compute under the `lakeflow-connect-gateway` cluster policy, and stages them in the ops schema |
    | `order_lines_ingestion` | serverless: applies the staged changes to bronze as SCD type 1 |
    | `order_lines_pipeline` | silver and gold |
    | `order_lines_job` | every 30 minutes: `ingest`, then `transform` |

1. **Run it in dev.** In dev and test the gateway is deployed with `continuous` off, so start it by
   hand, run the job, and stop the gateway again, because it holds classic compute while it runs:

    ```bash
    uv run just deploy bundles/sales/order_lines <your-profile>
    cd bundles/sales/order_lines
    databricks bundle summary -t dev --profile <your-profile>          # the gateway's pipeline ID
    databricks pipelines start-update <gateway-pipeline-id> --profile <your-profile>
    databricks bundle run order_lines_job -t dev --profile <your-profile>
    databricks pipelines stop <gateway-pipeline-id> --profile <your-profile>
    ```

    The product then goes to test and prod as in walkthrough 2: the registry entry, the CODEOWNERS
    line and a regenerated configuration reference in the pull request. Like the template's
    Lakeflow Connect pattern itself, these steps are **built, not yet run**.

1. **Run in parallel.** After the product reaches prod, both platforms load the same data. ADF
   still runs `pl_sqlserver_incremental` from `pl_daily_orchestration` and feeds Synapse; Lakeflow
   Connect feeds the new tables. Nothing in ADF depends on the new tables, so no hybrid step (the
   Databricks Job activity of [Chapter 11](11-migration.md)) is needed. List the Synapse table and its new
   counterpart in the wave file `migration/reconciliation/config/waves/wave_01_sales.yml`, with
   keys, a `group_by` and the measures ([Chapter 10](10-quality-backfill-reconciliation.md)), and set the inventory row's `status` to
   `parallel run`. The wave's reconciliation job compares them every day. It reads Synapse through
   the foreign catalog `<env>_synapse_dw`, which exists only once the Synapse connection and
   foreign catalog are filled in in layer 30, with a read grant for the run service principal
   (they are commented examples in the tfvars, [Chapter 11](11-migration.md)).

1. **Cut over and decommission.** When the table has reconciled for the agreed number of runs, the
   [cutover checklist](../../migration/cutover/checklist.md) moves the consumers to the new tables.
   ADF's copy stops being needed when nothing reads Synapse's copy anymore: remove the
   `RunIncremental` step from `pl_daily_orchestration` (or stop the whole pipeline when its other
   step has moved too), and after the hold period delete `pl_sqlserver_incremental` and its
   control table. The row's `status` goes from `reconciled` to `cut over`, then `decommissioned`.

!!! warning "Pitfall"
    Change tracking needs a **primary key** on every table and records only that a row changed. CDC
    needs no key but puts more load on the source. Databricks recommends change tracking for tables
    with a primary key, and the connector uses change tracking when both are on
    ([SQL Server source setup](https://learn.microsoft.com/en-us/azure/databricks/ingestion/lakeflow-connect/sql-server-source-setup)).
    A table without a primary key therefore needs CDC, or the JDBC watermark job ([Chapter 8](08-ingestion.md)). Settle
    this with the database administrator before the first pull request: it is the one step
    outside the repository.

!!! note "The docs differ from the template"
    Microsoft Learn's [SQL Server connector page](https://learn.microsoft.com/en-us/azure/databricks/ingestion/lakeflow-connect/sql-server-overview)
    now also describes an **integrated CDC** architecture: one pipeline that references the
    connection (`connection_name`, `connector_type: CDC`) and needs no separate, always-on gateway.
    The template and the resource library generate only the gateway-based architecture, and the
    repository's docs do not mention the integrated one. This book has not checked its release
    status, so check it before choosing it.

## Walkthrough 5: a Synapse stored procedure becomes a SQL file task

**Goal.** Convert example 05 of `migration/synapse/examples`: a procedure that loads one day of
`fact_sales_daily` through a temporary table, with `THROW` and `TRY/CATCH` logging. Its conversion,
`05_stored_procedure/databricks.sql`, is a SQL script that a SQL file task runs. The reference job
`reference_sql_examples` already runs it on sample data, so you can compare each step with a
working answer.

```mermaid
flowchart LR
  inv["inventory<br/>row"] --> tr["transpile<br/>(Lakebridge)"] --> rev["review<br/>semantics"] --> file["SQL file +<br/>job task"] --> t["contract and<br/>local tests"] --> dev["run one day<br/>in dev"] --> rec["history,<br/>reconcile"]
```

1. **Find it in the inventory.** `migration/synapse/scripts/inventory.sql`, run against the pool
   from SSMS or VS Code ([Chapter 11](11-migration.md)), lists every object with its size. Fill the row's `wave`,
   `target_object`, `conversion`, `owner` and `status` in
   `migration/inventory/synapse_objects.csv`.

1. **Transpile it** with Lakebridge, Morpheus first ([Chapter 11](11-migration.md) has the command and the setup).
   Validation compiles each converted statement on your dev workspace, and the error file is your
   review list.

1. **Review the meaning, not the syntax.** A transpiler converts statements. The rewrite that
   matters is the error handling and the transaction. The converted script:

    ```sql
    BEGIN
        DECLARE load_date DATE DEFAULT
            CASE WHEN trim(:load_date) = '' THEN date_sub(current_date(), 1) ELSE try_cast(:load_date AS DATE) END;
        DECLARE row_count BIGINT;
        DECLARE error_message STRING;

        DECLARE EXIT HANDLER FOR SQLEXCEPTION
        BEGIN
            GET DIAGNOSTICS CONDITION 1 error_message = MESSAGE_TEXT;
            INSERT INTO load_log (procedure_name, load_date, row_count, status, message, logged_at)
            VALUES ('load_daily_sales', load_date, NULL, 'failed', error_message, current_timestamp());
            RESIGNAL;
        END;

        IF load_date IS NULL OR load_date >= current_date() THEN
            SIGNAL SQLSTATE '22023' SET MESSAGE_TEXT = 'load_date must be a date before today (yyyy-MM-dd)';
        END IF;

        INSERT INTO fact_sales_daily
        REPLACE WHERE order_date = load_date
        SELECT ...
        FROM orders AS o
        WHERE o.order_date = load_date
        GROUP BY o.order_date, o.outlet_id, o.product_id;
        ...
    END;
    ```

    - The procedure parameter becomes the marker `:load_date`, checked and typed **once**
      (`try_cast`). An empty value means yesterday, so a scheduled run needs no date.
    - `DECLARE EXIT HANDLER FOR SQLEXCEPTION` replaces `BEGIN TRY` / `BEGIN CATCH`. `GET
      DIAGNOSTICS` reads the message, as `ERROR_MESSAGE()` did. The handler writes the `failed`
      log row, and `RESIGNAL` raises the error again so that the task and the job run fail. Without
      `RESIGNAL`, the job would report success.
    - `SIGNAL SQLSTATE '22023'` replaces `THROW 50001`. Because the handler covers the whole script,
      a rejected date is logged too, where the T-SQL `THROW` outside the `TRY` logged nothing.
    - The temporary table, `DELETE` and `INSERT` inside a transaction become one
      `INSERT INTO ... REPLACE WHERE`. Delta replaces the day's rows in one atomic commit, so there
      is nothing to roll back.

1. **Add the file and its task** to the product: the script as
   `bundles/<domain>/<product>/src/sql/load_daily_sales.sql`, and a job with a SQL file task on the
   `<env>-etl` warehouse that passes `catalog`, `schema` and `load_date`. The
   [Synapse how-to](../how-to/migrate-synapse-procedure.md) has the job YAML. The file starts with
   `USE CATALOG IDENTIFIER(:catalog)` and `USE SCHEMA IDENTIFIER(:schema)`, so it names no catalog
   or schema itself.

1. **Test it offline:**

    ```bash
    uv run --frozen pytest tests/contract/test_sql_tasks.py -q
    uv run --frozen pytest tests/unit/test_synapse_examples.py -q
    uv run just validate bundles/<domain>/<product>
    ```

    `test_sql_tasks.py` fails when the task passes a parameter the file does not read, or misses
    one it does. `test_synapse_examples.py` runs the converted examples on local Spark through
    `tests/sql_script.py`. It splits a file into statements the way a SQL file task does and
    adapts the few things local Spark lacks. Example 05 is not run locally at all: its scripting
    statements (`GET DIAGNOSTICS`, `RESIGNAL`) and its Delta write need a workspace, so only the
    integration suite's `sql-examples` stage runs it (**built, not yet run**,
    [Chapter 13](13-cicd-testing.md)). The same holds for your converted procedure: the offline
    tests check its parameters, not its logic.

1. **Run one day in dev, then make it fail on purpose:**

    ```bash
    uv run just deploy bundles/<domain>/<product> <your-profile>
    cd bundles/<domain>/<product>
    databricks bundle run load_daily_sales -t dev --profile <your-profile> --params load_date=2026-01-15
    databricks bundle run load_daily_sales -t dev --profile <your-profile> --params load_date=2999-01-01
    ```

    The second run must **fail**, and the log must say why:

    ```sql
    SELECT procedure_name, load_date, row_count, status, message
    FROM dev_<domain>.dev_<user>_<product>_gold.load_log
    ORDER BY logged_at DESC;
    ```

    Run the first command again: the day's rows are the same, because `REPLACE WHERE` replaces
    the day.

1. **Load the history and reconcile.** Copy past data once from the foreign catalog
   `<env>_synapse_dw` (declared in layer 30 first, as in walkthrough 4, step 7), or run the task
   for each day of a range with the backfill pattern. Then add
   `fact_sales_daily` and its Synapse source to the wave file and let the reconciliation job
   compare them through the parallel run (walkthrough 4, step 7).

!!! warning "Pitfall"
    That a SQL file task runs a compound statement (`BEGIN ... END`) is [STATUS UNCONFIRMED] in the
    Databricks documentation. The integration suite runs example 05 to check it, but it has not
    run against a real workspace yet. The fallback is a notebook task with the script alone in a
    SQL cell. Check it in your dev workspace before you convert a wave of procedures this way.

## Key takeaways

- A new product is generated, registered, validated offline, deployed to your personal dev copy,
  and destroyed when you are done. The landing volume is the one shared thing.
- A new source takes two pull requests in order: Terraform first, through dev, test and prod, then
  the product through CD and the prod approval.
- A backfill logs each window it finishes. Running it again does nothing, `restart=true` gives the
  same table, and a repair reruns only what failed.
- Migrating an ADF copy means replacing its pattern: a SQL Server watermark copy becomes Lakeflow
  Connect on change tracking, which also brings the deletes the watermark never saw.
- Converting a stored procedure means rewriting its error handling and transactions: an exit
  handler that logs and re-signals, and one `REPLACE WHERE` instead of a transaction.
- Next, the appendices collect the commands, decisions, values and terms of the whole book, with
  the list of issues found in the repository.

# Migrate an ADF pipeline

Use this guide to move one Azure Data Factory pipeline, with its trigger, to Databricks: from its
row in the inventory to the deletion of the ADF objects. It is one pass of the wave described in
the [phased approach](../migration/phased-approach.md); the activity-by-activity reference is
[ADF to Databricks](../migration/adf-mapping.md). Convert the pattern, not each activity: an ADF
copy into staging followed by a Synapse load becomes one ingestion step that writes bronze.

The worked example is `pl_landing_files` with its trigger `tr_landing_files` from the example
factory ([migration/adf](../../migration/adf/README.md#examples)): on every new outlet CSV file it
copies the whole landing folder to staging as Parquet (ADF keeps no record of the files it copied).
On Databricks it becomes an Auto Loader streaming table started by a file arrival trigger, which
reads each file once.

## Prerequisites

- The factory exported as its Git folder or as `ARMTemplateForFactory.json`
  ([export](../../migration/adf/README.md#1-export-the-factory)).
- The pipeline belongs to a planned wave (`migration/inventory/waves.csv`, a copy of the
  [wave plan](../../migration/inventory/wave-plan.md)).
- The target domain and source exist in Terraform layer 30 ([Add a source](add-source.md)): the
  landing volume for files, a Unity Catalog connection for a database.
- For reconciliation against Synapse: the connection and foreign catalog `<env>_synapse_dw`
  (layer 30 `connections`, `foreign_catalogs`) with read grants
  ([prerequisites](../../migration/reconciliation/README.md#prerequisites-per-environment)).
- A dev profile and membership of the domain's engineers group.

## Steps

1. **Inventory the factory.** The script reads the exported JSON and needs no Azure access:

    ```bash
    uv run --frozen python migration/adf/scripts/adf_inventory.py <factory folder> --output adf_pipelines.csv
    ```

    Copy the pipeline's row into [adf_pipelines.csv](../../migration/inventory/adf_pipelines.csv)
    and fill `wave`, `owner` and `status` (`converting`;
    [inventory README](../../migration/inventory/README.md)). The row lists the activities,
    including nested ones, the triggers and schedule, the linked services, the integration
    runtimes (a self-hosted runtime means an on-premises source), a complexity class and a
    `suggested_target`. For the example: Copy, trigger `tr_landing_files` on storage event
    `BlobCreated`, suggested target "Auto Loader pipeline (s01); file arrival trigger".

1. **Map the pattern.** Look up the activities in [Activities](../migration/adf-mapping.md#activities),
   the trigger in [Triggers](../migration/adf-mapping.md#triggers) and the rest (parameters,
   linked services, integration runtimes, Key Vault) in
   [Everything else](../migration/adf-mapping.md#everything-else). The example pipelines and
   their Databricks equivalents are in the [examples table](../../migration/adf/README.md#examples):

    | ADF | Databricks |
    |---|---|
    | Copy landing CSV to staging Parquet | Auto Loader bronze streaming table, then silver and gold in the same pipeline |
    | `BlobEventsTrigger` on `/landing/blobs/crm/outlets/` | file arrival trigger on the landing volume folder |
    | Linked service to the storage account | the domain's landing volume (layer 30) |
    | Pipeline parameters | job parameters, `{{job.parameters.<name>}}` |

1. **Build the target as a data product.** Generate it from the template so it inherits the
   conventions:

    ```bash
    uv run just new-product <domain> <your-profile>
    ```

    For the example: `source_system` `crm`, `ingestion_pattern` `autoloader`, `source_format`
    `csv`, and the key, date and sequence columns of the outlet files. The generated job starts
    the pipeline on file arrival in `${var.landing_path}/`, collecting bursts of files into one
    run. Other suggested targets map to other patterns: `lakeflow-connect` or `jdbc` for a
    database copy, `metadata-driven` for a control-table copy, the backfill job for a tumbling
    window ([Add a source](add-source.md) lists them). Move the business logic of data flows and
    SQL steps into the product's library and pipeline ([Add a table](add-table.md)); Synapse SQL
    goes through [Migrate a Synapse stored procedure](migrate-synapse-procedure.md).

1. **Point the files at the landing volume.** Deliver the files to
   `/Volumes/<env>_<domain>/landing/<source>/<product>/` (the product's `landing_path`). During
   the parallel run the old landing folder can also be read in place: layer 30
   `additional_external_locations` exposes a legacy container read-only, and the product's
   `landing_path` points at it. On its first update Auto Loader reads every file already in the
   folder, which loads the history the folder still holds; older history is copied once with a
   backfill ([Run a backfill](run-backfill.md)).

1. **Validate, test, deploy to dev and run.**

    ```bash
    uv run just validate bundles/<domain>/<product>
    (cd bundles/<domain>/<product> && uv run --group dev pytest)
    uv run just deploy bundles/<domain>/<product> <your-profile>
    cd bundles/<domain>/<product>
    databricks bundle run <job_key> --profile <your-profile>
    ```

    In dev and test triggers and schedules are paused, so start runs by hand; prod deploys them
    active. Register the bundle and its code owners ([Add a domain or team](add-domain.md), steps 7
    and 8), regenerate the configuration reference, which lists the new bundle's variables and
    `<<FILL_ME>>` placeholders, and lint:

    ```bash
    uv run --frozen python ci/scripts/config_reference.py --write
    uv run just lint
    ```

    Open a pull request, and CI deploys to test, then to prod after approval.

1. **Optional: keep ADF orchestrating for now.** When other ADF pipelines depend on this one, ADF
   can keep its trigger and run the Databricks job with the Databricks Job activity, as the
   example `pl_hybrid_run_databricks_job` does. The job ID differs per environment: set it through
   the factory's CI/CD parameters ([the hybrid phase](../migration/adf-mapping.md#the-hybrid-phase)).
   While ADF starts the job, keep the job's own trigger paused (`pause_status: PAUSED` on its
   `trigger`), or a new file starts a second run.

1. **Run in parallel and reconcile.** Both platforms load the same data for the wave's parallel
   run. When the ADF pipeline fed a Synapse table, list that table and its new counterpart in the
   wave file `migration/reconciliation/config/waves/<wave>.yml`
   ([describe the wave](../migration/reconciliation.md#1-describe-the-wave)) and run the wave's
   job from `migration/reconciliation`:

    ```bash
    databricks bundle run reconciliation_<wave> -t dev --profile <your-profile>
    ```

    Set `status` to `parallel run`, then `reconciled` when the table passes for the agreed number
    of consecutive runs.

1. **Cut over and decommission.** Follow the [cutover checklist](../../migration/cutover/checklist.md):
   the Databricks job gets its own trigger or schedule, the ADF trigger is stopped (not deleted)
   and `status` becomes `cut over`. After the hold period, delete the ADF pipeline and trigger,
   and set `status` to `decommissioned`.

## Verify

- The bundle validates for every target: `uv run just validate bundles/<domain>/<product>`, then
  with `test` and `prod` as the second argument.
- After the dev run, bronze holds one row per record of the landing files, and `_source_file`
  names each file once:

    ```sql
    SELECT _source_file, count(*) FROM dev_<domain>.dev_<user>_<product>_bronze_<source>.<product>
    GROUP BY _source_file;
    ```

    A second run without new files adds no rows.
- The prod job has an active file arrival trigger on the landing folder:
  `databricks jobs get <job-id> --profile <your-profile>` shows `settings.trigger.file_arrival.url`
  and `settings.trigger.pause_status` `UNPAUSED`.
- The reconciliation results pass for the wave's tables, in
  `<env>_platform.reconciliation.v_reconciliation_latest` (your dev deployment:
  `dev_platform.dev_<user>_reconciliation.v_reconciliation_latest`;
  [read the results](../migration/reconciliation.md#3-read-the-results)).
- The inventory row reads `decommissioned` once the ADF objects are deleted.

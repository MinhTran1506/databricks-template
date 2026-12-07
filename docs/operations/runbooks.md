# Runbooks

What to do when a mail, an alert or a red CI run says something broke. Each runbook has the
symptoms that lead to it, what to check first and the steps, in order. Three rules hold for all of
them:

- **Fix through Git.** A code, rule set or Terraform fix is a pull request; CD and the Terraform
  pipeline take it to test and prod. Nothing in test or prod is changed by hand.
- **Prod is run by the platform team.** Engineers can view prod jobs and pipelines, not run or
  repair them ([permissions.yml](../../bundles/_shared/permissions.yml)): the platform team (or a
  new CI run) repairs and reruns there. In dev you own your copy; in test engineers can run and
  repair.
- **Re-runs of a CI run of `main` are refused.** Start a new run of `main` instead
  ([change detection](../../ci/README.md#change-detection)).

| Runbook | Start here when |
|---|---|
| [Failed job run](#failed-job-run) | a job failure mail, the `job_failures` alert, a duration warning |
| [Failed pipeline update](#failed-pipeline-update) | a pipeline update or flow failure mail |
| [Pipeline full refresh](#pipeline-full-refresh) | a table must be rebuilt from its sources |
| [Backfill](#backfill) | a date range of a table must be reloaded |
| [Reconciliation failure](#reconciliation-failure) | a migration wave's reconciliation job failed |
| [Deployment rollback](#deployment-rollback) | a merged change must be taken back |
| [Approval timed out or stage incomplete](#approval-timed-out-or-stage-incomplete) | a CD or Terraform run of `main` stopped at an approval |
| [Terraform state lock or failed apply](#terraform-state-lock-or-failed-apply) | a plan cannot lock its state, an apply failed halfway |
| [Secret rotation](#secret-rotation) | a source credential changes |

The commands below take the resource IDs of a bundle's jobs and pipelines:
`databricks jobs list --name <job-name> --profile <your-profile>`,
`databricks pipelines list-pipelines --filter "name LIKE '%<name>%'" --profile <your-profile>`, or
their pages in the workspace. In test and prod, `bundle summary` from your machine does not find
them: CI deployed them as the deploy service principal.

## Failed job run

**Symptoms.** A failure mail (the job's `email_notifications.on_failure`, to `notification_emails`);
the [`job_failures`](../../bundles/platform-observability/resources/job_failures.alert.yml) alert (prod,
hourly); a duration warning mail when a run passes its `health` rule (3600 s in the generated
products), before the timeout (7200 s) stops it.

**Checks.**

- Which task failed, and its error: the run page linked in the mail, or
  `databricks jobs get-run <run-id> --profile <your-profile>` (task runs and their states) and
  `databricks jobs get-run-output <task-run-id> --profile <your-profile>` (error and trace).
- Did the task retry already? Tasks marked safe to retry have `max_retries: 1` (for example
  [s05_merge.job.yml](../../bundles/reference/resources/s05_merge.job.yml)); a failure after the
  retry is rarely transient.
- Has the job failed before? `v_job_failures` and the Reliability page of the dashboard show its
  recent failures ([observability](observability.md)). A first failure right after a deployment
  points to the change.
- Is the task safe to run again? Look for the "Safe to retry" comment on the task, or the
  idempotence notes in the scenario's README.

**Steps.**

1. Classify the cause: transient (a source briefly unavailable, throttling), code or data (a bug, an
   unexpected value), or access (a missing grant, an expired credential).
2. Transient: repair the run. Repair run in the UI lists the tasks it runs again; or
   `databricks jobs repair-run <run-id> --rerun-all-failed-tasks --profile <your-profile>`. In prod
   the platform team repairs.
3. Code or data: fix it in a branch, deploy and run your dev copy
   (`uv run just deploy bundles/<domain>/<product> <your-profile>` from the repository root, then
   `databricks bundle run <job-key> -t dev --profile <your-profile>` in the bundle's folder), open
   a pull request. After CD
   has deployed the fix, repair the failed run or wait for the next trigger.
4. Access: grants come from Terraform layer 30 ([access model](../governance/access-model.md)); an
   expired credential is a [secret rotation](#secret-rotation).
5. Duration warning only: the run is still going. Check what is slow (the task's run page, the
   warehouse queueing on the Reliability page). If it will not finish before the timeout, cancel it
   and fix the cause rather than raising the timeout.

## Failed pipeline update

**Symptoms.** A mail from the pipeline's `notifications` (`on-update-failure`,
`on-update-fatal-failure`, `on-flow-failure`); the job that runs it fails too (a `pipeline_task`),
so its mail and `job_failures` follow; `v_pipeline_updates` shows the update as failed.

**Checks.**

- The failed flow and its error: the update in the pipeline's UI, or
  `databricks pipelines list-updates <pipeline-id> --profile <your-profile>` and
  `databricks pipelines get-update <pipeline-id> <update-id> --profile <your-profile>`.
- The event log the pipeline publishes to its domain's ops schema (its name is `event_log.name` in
  the pipeline resource, e.g. [s06_silver.pipeline.yml](../../bundles/reference/resources/s06_silver.pipeline.yml)):

  ```sql
  SELECT timestamp, origin.flow_name, message, error
  FROM <catalog>.<ops_schema>.<product>_<pipeline>_event_log
  WHERE level = 'ERROR'
  ORDER BY timestamp DESC
  LIMIT 20;
  ```

- The kind of error decides the step:

  | Error | Usual cause |
  |---|---|
  | an expectation with action `fail` names its rule | data that the rule set says must stop the load ([rule sets](../standards/data-quality.md)) |
  | `UnknownFieldException` in an Auto Loader flow | a new source column with schema evolution `addNewColumns`: the stream stops once by design ([s01 README](../../src/pipelines/s01_files_autoloader/README.md)) |
  | a state or schema incompatibility after a deployment | a change of keys, `sequence_by`, `scd_type` or a stream's query that its checkpoint cannot follow ([s08 README](../../src/pipelines/s08_metadata_driven/README.md)) |
  | data loss, offsets no longer available | a streaming source past its retention (Event Hubs: 1 to 90 days, [s04 README](../../src/pipelines/s04_streaming/README.md)) |
  | permission denied, table or connection not found | a grant or a connection missing in Terraform layer 30 |

**Steps.**

1. A new column (`UnknownFieldException`): run the pipeline again; the next update adds the column.
   Check with the source owner that the column is expected.
2. A `fail` expectation: look at the failing records in the source or bronze. Fix the source with
   its owner, or change the rule in its rule set by pull request; changing `fail` to `drop` needs
   the data owner's agreement, because dropped rows go missing downstream.
3. Transient errors: repair the job run that started the update, so the pipeline runs with the job's
   settings. "Refresh failed tables" in the pipeline UI reruns only the failed tables.
4. A state incompatibility after a deliberate change: a selective full refresh of the affected table
   ([Pipeline full refresh](#pipeline-full-refresh)), the change and the refresh described in the
   pull request.
5. Access: fix the grant in layer 30 by pull request, then rerun.

## Pipeline full refresh

A full refresh empties a pipeline's table, resets its streaming checkpoints and rebuilds it from
what its sources hold now
([Databricks docs](https://learn.microsoft.com/en-us/azure/databricks/ldp/updates)). Use it when a
table's content or state cannot follow a change: a rule or parsing change that must apply to past
rows ([s06](../../src/pipelines/s06_silver/README.md)), new keys or SCD type of a source
([s08](../../src/pipelines/s08_metadata_driven/README.md)), an SCD history to rebuild
([s05](../../src/pipelines/s05_cdc_scd/README.md)), a new API field
([s03](../../src/pipelines/s03_saas_api/README.md)). A materialized view seldom needs one: its next
refresh recomputes it when its definition changes.

!!! warning "A full refresh can lose data"
    Rows that the source no longer holds do not come back: events past the Event Hubs retention,
    landing files deleted or moved from the volume, a CDC feed or an API that keeps only recent
    changes. Silver rebuilt from a raw bronze is safe; bronze rebuilt from an expired source is not.
    The repository does not set `pipelines.reset.allowed = false` on any table, so nothing stops a
    full refresh of a bronze table.

**Symptoms.** A scenario README or a pull request says the change needs a refresh; a pipeline update
fails on state after a deliberate change ([Failed pipeline update](#failed-pipeline-update)).

**Checks.**

- Which tables need it, and only those. A selective refresh first, never `--full-refresh-all` as a
  first step.
- Where each table's rows come from, and whether the source still holds all of them.
- What reads the table: a quarantine table keeps its history unless it is refreshed too; tables
  downstream in the same or another pipeline may need a refresh after it (the scenario READMEs say
  which).

**Steps.**

1. Rehearse in dev, against your own copy:

   ```bash
   cd bundles/reference
   databricks bundle run reference_s06_silver --full-refresh s06_order_lines \
     -t dev --profile <your-profile>
   ```

   List several tables in one quoted, space-separated list (`--full-refresh "<table> <table>"`),
   or repeat the flag. `--refresh <tables>` updates tables without resetting them.
2. Compare row counts and a sample with the table before the refresh.
3. Test and prod: CI deployed the pipeline as the deploy service principal, so `bundle run` from
   your machine does not find it. Start the update by pipeline ID: in test the product's
   engineers (`CAN_RUN`), in prod the platform team:

   ```bash
   databricks pipelines list-pipelines --filter "name LIKE '%<product>%'" --profile <your-profile>
   databricks pipelines start-update <pipeline-id> --profile <your-profile> \
     --json '{"full_refresh_selection": ["<table>", "<table>"]}'
   ```

   A job with a `pipeline_task` and `full_refresh: true`
   ([condition_and_run_job.job.yml](../../bundles/_shared/resource-library/resources/condition_and_run_job.job.yml))
   is not selective: it resets every table of the pipeline, with the data loss above for each.
   Agree the timing with the consumers: the table is incomplete until the refresh has finished.
4. Watch the update to its end, then check the downstream tables.

More on selective refreshes: [s09 pattern](../patterns/s09-backfill.md#selective-full-refresh-pipeline-tables).

## Backfill

**Symptoms.** A date range must be reloaded: history copied once in a migration, a logic fix that
changes past results, a late correction in a source. Or a backfill run failed.

**Checks.**

- Who owns the table. A table outside a pipeline is backfilled by a windowed job like
  `reference_s09_backfill` ([s09_backfill.job.yml](../../bundles/reference/resources/s09_backfill.job.yml)):
  `start_date`, `end_date` (exclusive), `window_days`, `restart`. A pipeline's table is
  reprocessed by its pipeline: a [full refresh](#pipeline-full-refresh), or a ONCE append flow for
  history.
- The size of the plan: about 1,000 windows fit in one run.
- The load on the source and the consumers of the table during the run.

**Steps.**

1. Follow [Run a backfill](../how-to/run-backfill.md); the mechanics are in the
   [s09 pattern](../patterns/s09-backfill.md).
2. A window failed after its retry: fix the cause, then repair the run; only the failed iterations
   run again.
3. The run was cancelled or timed out: start a new run with the same range and `restart=false`; the
   windows already logged are skipped.
4. The query changed and finished windows must be rebuilt: run the range again with `restart=true`.

The recovery table of the [s09 pattern](../patterns/s09-backfill.md#recovery) has the commands.

## Reconciliation failure

**Symptoms.** The failure mail of `reconciliation_<wave>` names the tables that do not reconcile
([migration/reconciliation](../../migration/reconciliation/README.md)). The results are written
before the job fails, and `report_view` refreshes `v_reconciliation_latest` even then.

**Checks.**

- Which tables and checks failed:

  ```sql
  SELECT wave, table_name, check_name, only_in_source, only_in_target, mismatched, sample
  FROM <env>_platform.reconciliation.v_reconciliation_latest
  WHERE NOT table_passed
  ORDER BY wave, table_name, check_name;
  ```

  Your dev deployment writes to your personal schema instead:
  `dev_platform.dev_<user>_reconciliation.v_reconciliation_latest`.

- An `error` row means the check could not run (table not found, no access, a column or key
  missing), not that the data differs.
- Did both sides load the same period? A `counts` difference of the last hours' rows is timing.

**Steps.**

1. Take a sampled key or group and query both sides: Synapse through the foreign catalog
   (`<env>_synapse_dw`) and the migrated table.
2. Match the difference against the causes table of the
   [reconciliation guide](../migration/reconciliation.md#4-find-the-cause) (padding, collation,
   `DATEDIFF`, time zones, floating-point sums, deletes, duplicates, `tinyint`).
3. Fix the migrated code or load by pull request. A difference the new platform makes on purpose is
   written in the wave plan and excluded with a `filter` or `tolerance` in the wave file.
4. Rerun the wave: in dev
   `databricks bundle run reconciliation_<wave> -t dev --profile <your-profile>`; in prod the next
   scheduled run, or a run started by the platform team.
5. The wave does not go to cutover while a table fails.

## Deployment rollback

**Symptoms.** A change merged to `main` broke test or prod: jobs fail since the deployment, results
are wrong, a resource is missing.

**Checks.**

- Which merge introduced it, and whether a fix forward is small and safe. A fix forward is a normal
  pull request; a rollback is a revert.
- Whether the change deleted or recreated resources: the revert recreates them, and a recreated
  pipeline starts its tables empty.
- Whether the bad version wrote data: a redeployment does not take data back.

**Steps.**

1. Revert the merge commit in a branch (`git revert <merge-commit>`) and open a pull request. It is
   reviewed and checked like any change.
2. Merge it. CD deploys test, runs the integration suite, then waits for the prod approval
   ([ci/README.md](../../ci/README.md)). That is the redeployment of the earlier version: CD only
   deploys `main`, so the earlier state reaches prod as a new commit.
3. If CD fails because the revert deletes or recreates resources, read the list in the failed
   run, then run CD manually with `allow_destructive` (GitHub) or `allowDestructive` (Azure
   DevOps), as in [destructive deployments](../../ci/README.md#destructive-deployments).
4. Repair the data the bad version wrote: a selective [full refresh](#pipeline-full-refresh) of the
   pipeline tables it fed, a [backfill](#backfill) of the affected windows, or Delta time travel
   (`RESTORE TABLE … TO VERSION AS OF`) for a plain Delta table a job writes.
5. A Terraform change is reverted the same way; read the plan of the revert before approving it.

Never deploy prod by hand. The prod target deploys only from `main`
([targets.yml](../../bundles/_shared/targets.yml) `git.branch`), as the deploy service principal,
and engineers can only view prod resources.

## Approval timed out or stage incomplete

**Symptoms.**

- GitHub: a job of the `prod`, `infra-test` or `infra-prod` environment waits for a reviewer. A
  rejected approval, or one left for 30 days, fails the job and the run.
- Azure DevOps: an approval that times out skips its stage; the later stages do not run, and the
  last stage, `incomplete` ([report-incomplete.sh](../../ci/scripts/report-incomplete.sh)), fails
  the run with `a stage this run needed did not succeed (an approval timed out or a stage was skipped)`.
  Runs of `main` go one at a time, so a run waiting for an approval holds the next one back.

**Checks.**

- What the run would have deployed or applied: its changes step, the plan in its summary.
- Whether the rejection was deliberate: a change that must not reach prod stays on `main` and the
  next run deploys it.

**Steps.**

1. Do not re-run the old run or retry its stage: `refuse_rerun_of_main` in
   [lib.sh](../../ci/scripts/lib.sh) stops it, because a re-run keeps its commit and could deploy
   older code over a newer successful run.
2. If the change must not go to prod, revert it on `main` first
   ([Deployment rollback](#deployment-rollback)).
3. Start a new run of `main`: on GitHub, Run workflow on `cd-bundles` or `terraform` from `main`;
   on Azure DevOps, Run pipeline on `main`. Change detection starts from the last successful run,
   so the new run covers the changes of the failed one.
4. Approve when test and the integration suite have passed. Whoever started or pushed the run cannot
   approve it.

## Terraform state lock or failed apply

**Symptoms.** A plan or apply fails with `Error acquiring the state lock` after waiting ten minutes
(`-lock-timeout=10m` in [lib.sh](../../ci/scripts/lib.sh) and
[tf-apply.sh](../../ci/scripts/tf-apply.sh)), with the lock's ID, who holds it and since when. Or an
apply job fails with a provider error after creating part of the plan.

**Checks.**

- Is another run working on the same layer of the same environment (a CI run, a platform admin's
  session)? The lock info says who and since when. The azurerm backend locks with a lease on the
  state blob; a cancelled run or a killed process can leave it behind.
- For a failed apply: the error, and what the state now holds. Terraform records every resource it
  created before the failure.
- Whether the cause is outside the code: a permission, a quota, a manual step still open (approving
  private endpoints, [infra/README.md](../../infra/README.md#4-manual-steps-after-layer-20-cannot-be-automated-safely)).

**Steps.**

1. A run in progress: wait for it, then start a new run of `main`.
2. A stale lock: an identity with access to the environment's state (its Terraform service
   principal, or the administrator who bootstrapped layer 00) removes it, after making sure nothing
   runs:

   ```bash
   terraform -chdir=infra/layers/<layer> init -reconfigure \
     -backend-config=../../envs/<env>/backend.hcl -backend-config="key=<env>/<layer>.tfstate"
   terraform -chdir=infra/layers/<layer> force-unlock <lock-id>
   ```

   Layer 15 uses `../../envs/_global/backend.hcl` and the key `_global/15-account-global.tfstate`.
3. A failed apply: fix the cause by pull request (code or `infra/envs/<env>/*.tfvars`), or finish
   the manual step. The next run of `main` plans from the current state, so it creates what is still
   missing; a manual run with `all` re-plans every layer (drift correction). Layers apply in order
   (10, 20, 30); a failure in an earlier layer leaves the later ones for the next run.
4. A plan that refuses to destroy a protected resource (`prevent_destroy` on the storage accounts,
   Key Vault, workspace and state storage) is a signal: find out why the resource would be replaced
   before changing anything.

Never apply test or prod by hand, never edit the state file; a resource created outside Terraform
is adopted with an `import` block in a pull request.

## Secret rotation

Secrets live in each environment's Key Vault, created by layer 10. Databricks reads them through
the Key Vault-backed secret scope `keyvault` (layer 30 `secret_scope`, the same name in every
environment, READ for the run service principal), a read-only view of the vault
([secret-scopes module](../../infra/modules/workspace/secret-scopes/main.tf)). Unity Catalog
connections get their secrets from Key Vault when Terraform applies them, never through the plan or
the state ([uc-connections module](../../infra/modules/workspace/uc-connections/variables.tf)).

**Symptoms.** A source system's password or key changes on schedule, leaks, or expires; a job or a
foreign catalog fails with an authentication error.

**Checks.**

- Who reads the secret: grep its name in `bundles/`, `src/` and `infra/envs/`. Jobs and pipelines
  read it through the scope (the JDBC extract's `--secret-scope`, the s03 pipeline's `secret_scope`
  setting, `dataplatform.common.secrets.get_secret`); connections through `secret_options`.
- Whether the source accepts the old and the new credential at the same time. Then the rotation
  needs no downtime.

**Steps.**

1. A secret administrator (layer 10 `key_vault.secret_admin_object_ids`) sets the new value as a new
   version of the **same secret name**, in the portal or with
   `az keyvault secret set --vault-name <vault-name> --name <secret-name> --file <file>` (the file
   keeps the value out of the shell history). Code refers to the name, so nothing else changes.
2. Jobs and pipelines read the secret when they start: the next run or update uses the new value.
   A pipeline or stream that runs continuously keeps the old one until it restarts: stop it and
   start a new update.
3. Connections (Lakehouse Federation, Lakeflow Connect): increment
   `connections.<name>.secret_version` in `infra/envs/<env>/30-databricks-workspace.tfvars` by pull
   request; the Terraform pipeline pushes the new value (rotation in the
   [Day-2 changes](../../infra/README.md#day-2-changes)).
4. Check: run the job, query a table of the foreign catalog, or watch the gateway's next update.
5. Revoke the old credential at the source.

Never put a secret value in `*.tfvars`, bundle variables, job parameters or a notebook.

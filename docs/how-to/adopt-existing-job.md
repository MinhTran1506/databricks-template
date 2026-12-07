# Adopt an existing job

Use this guide when a Lakeflow job or pipeline already exists in a workspace (created in the UI,
by a script or by a migration tool) and a bundle should manage it from now on, without recreating
it. Binding keeps the object: a job keeps its ID and run history, a pipeline keeps its ID and its
tables. In prod the bind runs in CI, through the `bundle-bind` workflow (Azure DevOps: pipeline),
after the pull request is merged and before the prod deployment is approved; the
[bundles README](../../bundles/README.md#adopting-existing-jobs-and-pipelines) gives the short
version.

| Option | Use when | Cost |
|---|---|---|
| Recommended: generate the YAML, then bind it in prod, where the object lives | the object runs in prod and its history, ID or tables matter | one manual run of `bundle-bind`, which runs as the prod deploy service principal and waits for the prod approval |
| Alternative: let the bundle create a new object, then delete the old one | a job whose run history does not need to continue under the same ID | a new job ID (update callers such as an ADF Databricks Job activity); not for pipelines, whose tables belong to the old pipeline |

!!! warning "Bind as the identity that deploys the target"
    A bundle's deployment state lives under the deploying identity's home folder: in test and prod
    `root_path` is `/Workspace/Users/${workspace.current_user.userName}/.bundle/...`
    ([targets.yml](../../bundles/_shared/targets.yml)), and CI deploys as the environment's deploy
    service principal. A `bundle deployment bind -t prod` run with your own profile records the
    binding in your folder; the next CI deployment does not see it and creates a second job. For
    the same reason `bundle plan -t prod` with your own profile cannot show what CI will deploy.
    The bind therefore runs in CI, as the deploy service principal:
    [bundle-bind.yml](../../.github/workflows/bundle-bind.yml) (Azure DevOps:
    [bundle-bind.yml](../../.azuredevops/pipelines/bundle-bind.yml)) runs
    [bundle-bind.sh](../../ci/scripts/bundle-bind.sh).

## Prerequisites

- The object's ID: `databricks jobs list --name <job-name> --profile <your-profile>` or
  `databricks pipelines list-pipelines --filter "name LIKE '%<name>%'" --profile <your-profile>`,
  and at least `CAN_VIEW` on it.
- The bundle that will own it: an existing data product, or one generated with
  `uv run just new-product <domain> <your-profile>` ([Add a domain or team](add-domain.md)).
- In test and prod, the deploy service principal must be able to change the object: give it
  `CAN_MANAGE` on the job or pipeline (job or pipeline permissions in the UI, or
  `databricks jobs update-permissions <job-id> --json ...`).
- The right to start `bundle-bind` on `main` (GitHub: Run workflow; Azure DevOps: run the
  pipeline), and a reviewer of the `prod` environment, who approves the bind and then the prod
  deployment.
- Databricks CLI 1.9.0 or later for `--download-spark-python-files`; the repository pins 1.30.0
  (`ci/versions.env`).

## Steps

1. **Look at the object.** `databricks jobs get <job-id> --profile <your-profile>` (or
   `databricks pipelines get <pipeline-id> --profile <your-profile>`). Note the task types: the
   generator downloads notebooks and, with the flag below, Python files; wheels, SQL files and
   dbt projects that live elsewhere are added to the bundle by hand.

1. **Generate the YAML**, from the bundle folder, against the target whose workspace holds the
   object. Generating only writes files; it changes nothing in the workspace.

    ```bash
    cd bundles/<domain>/<product>
    databricks bundle generate job --existing-job-id <job-id> --key <job_key> \
      --download-spark-python-files -t prod --profile <your-profile>
    databricks bundle generate pipeline --existing-pipeline-id <pipeline-id> --key <pipeline_key> \
      -t prod --profile <your-profile>
    ```

    The YAML lands in `resources/` and the downloaded sources in `src/` (`--config-dir` and
    `--source-dir` change them). `--bind` would bind in the same step, as you: leave it out, so
    that the YAML is aligned first and the bind runs in CI as the deploy service principal
    (step 6).

1. **Align the YAML with the conventions.** Compare it with the product's other resources and the
   [resource library](../../bundles/_shared/resource-library/README.md):

    - names, catalogs and schemas from variables (`${var.product}`, `${var.catalog}`,
      `${var.silver_schema}`), never literal environment names, hosts or IDs;
    - no `run_as` and no `permissions` of its own: the targets set `run_as` to the run service
      principal and [permissions.yml](../../bundles/_shared/permissions.yml) sets the levels;
    - serverless compute (`environments` with `environment_key` on the tasks) instead of a job
      cluster, or a `classic_compute_reason` tag when it must stay classic;
    - on a job with serverless tasks, `performance_target: ${var.performance_target}`;
    - `email_notifications` to `${var.notification_emails}`; a pipeline publishes its `event_log`
      to the ops schema; the mandatory tags come from the shared presets;
    - the schedule's pause status follows the target presets (paused in dev and test).

    Then check it offline, as CI does: `uv run just validate bundles/<domain>/<product> prod`
    (and `dev`, `test`). This is the check before the merge: what the prod deployment will change
    shows in the plan of step 6.

1. **Dev and test get their own copies.** Do not bind in dev: your deploy creates a personal copy,
   prefixed `[dev <user>]`, with `uv run just deploy bundles/<domain>/<product> <your-profile>`.
   In test, CI creates a new copy on its first deployment, right after the merge, so a bind cannot
   come first there. If the object also runs in test, keep the copy: check its first runs, then
   delete the old test job. A pipeline is the exception: a table belongs to one pipeline, so the
   copy's first update would fail on the tables the old test pipeline manages; delete the old test
   pipeline (and with it its tables) before the merge, and the copy rebuilds them from its
   sources.

1. **Open the pull request and merge it.** Register the bundle if it is new
   ([Add a domain or team](add-domain.md), steps 7 and 8). A new bundle also changes the
   configuration reference: regenerate it, then lint:

    ```bash
    uv run --frozen python ci/scripts/config_reference.py --write
    uv run just lint
    ```

    After the merge `cd-bundles` deploys to test and then waits for the prod approval. Do not
    approve it yet: without the bind, the prod deployment creates a second job.

1. **Bind in prod with `bundle-bind`**, while the prod deployment waits. On GitHub: Actions >
   bundle-bind > Run workflow, from `main`. On Azure DevOps: run the `bundle-bind` pipeline on
   `main`. The inputs:

    | Input | Value |
    |---|---|
    | `target` | `prod` |
    | `bundle` | `bundles/<domain>/<product>` |
    | `key` | `<job_key>` (or `<pipeline_key>`) |
    | `resource_id` (Azure DevOps: `resourceId`) | the job ID, or the pipeline ID |

    The run waits for the `prod` environment's approval, then runs as the prod deploy service
    principal: it validates the bundle (`--strict` and the conformance check), binds the key to
    the object (`--auto-approve`) and prints `databricks bundle plan -t prod`.

1. **Check the plan, then approve the prod deployment.** The plan must list `update` (or nothing)
   for the key, never `create` or `delete`. A field it changes is a difference between the YAML
   and the live object: accept it, or reject the pending deployment and align the YAML by pull
   request (the binding stays). Then approve the pending prod deployment of `cd-bundles`: it
   updates the bound object.

1. **Undo, if needed.** Run `bundle-bind` again with the same target, bundle and key and the
   resource ID `unbind`: it releases the object without deleting it. The next deployment then
   creates a new object for the key, unless a pull request has removed it from the bundle.

**Where CI cannot run the bind:** a `servicePrincipal.manager` of the deploy service principal
creates a short-lived OAuth secret for it, and the platform team runs the same script from an
up-to-date checkout of `main`, on a machine in the VNet, with the pinned Databricks CLI and `uv`.
Then the secret is deleted.

```bash
export DATABRICKS_AUTH_TYPE=oauth-m2m DATABRICKS_CLIENT_ID=<deploy SP application ID>
read -rs DATABRICKS_CLIENT_SECRET && export DATABRICKS_CLIENT_SECRET   # paste the secret
bash ci/scripts/bundle-bind.sh bundles/<domain>/<product> prod <job_key> <job-id>
```

**The alternative, without bind:** keep the generated YAML, merge, and let CI create the new job.
Pause the old job's schedule before the prod deployment, check the new job's first runs, then
delete the old job (its run history goes with it).

## Verify

- The plan of the `bundle-bind` run lists `update` or nothing for `jobs.<job_key>` (or
  `pipelines.<pipeline_key>`), and the prod deployment was approved after it.
- After the CI deployment, the object kept its ID and its history, and carries the bundle's
  settings:

    ```bash
    databricks jobs get <job-id> --profile <your-profile>          # name, tags, run_as from the bundle
    databricks jobs list-runs --job-id <job-id> --limit 5 --profile <your-profile>
    ```

    The tags include `cost_center`, `domain`, `product`, `owner`, `environment` and
    `data_classification`, and `run_as` is the run service principal.
- No duplicate: `databricks jobs list --name <job-name> --profile <your-profile>`, with the job
  name the bundle sets, returns one job, with the adopted ID.

# Troubleshooting

Symptoms and their fixes, grouped by where they show up. The scripts in `ci/scripts` print a line
that starts with `error:` and exit 1 when something fails, and one that starts with `usage:` (exit
2) for wrong arguments, before anything has run. In the messages below, `…` stands for the part
that varies, or, at the end of a message, for the rest of a long one.

The guides behind the entries: [CI/CD](../ci/README.md), [infrastructure](../infra/README.md),
[bundles](../bundles/README.md) and the [glossary](reference/glossary.md).

## Local setup

### A script stops with "bash 4.4 or newer required"

`error: bash 4.4 or newer required (this is …)`

**Cause.** Every script sources [lib.sh](../ci/scripts/lib.sh), which needs bash 4.4 or newer
(`mapfile`, and empty arrays under `set -u`). macOS ships bash 3.2 as `/bin/bash`, RHEL 7 ships 4.2.

**Fix.** On macOS, `brew install bash` and put Homebrew's `bin` folder before `/bin` on `PATH`: the
recipes and the pipelines call `bash` from `PATH`, so `bash --version` must print 4.4 or newer. On
Windows, use Git Bash. The devcontainer (`.devcontainer/`) has everything at the pinned versions.

### The bundle tests skip, or report a Databricks CLI older than 1.30.0

The bundle tests (`uv run just validate <bundle> <target>`, `ci/scripts/test.sh bundles`) skip with
`Databricks CLI not found: install it or set DATABRICKS_CLI` or
`Databricks CLI … is older than 1.30.0 (DATABRICKS_CLI)`. In CI, `REQUIRE_DATABRICKS_CLI=1` turns
the skip into a failure, so a missing CLI never passes a run.

**Cause.** Every bundle requires `databricks_cli_version: ">= 1.30.0, < 2.0.0"`, and
[ci/versions.env](../ci/versions.env) pins the version CI uses (`DATABRICKS_CLI_VERSION`). The CLI
on your `PATH` is missing or older.

**Fix.** Install the Databricks CLI at the pinned version
([install the CLI](https://learn.microsoft.com/en-us/azure/databricks/dev-tools/cli/install)). On
Linux or macOS, `bash ci/scripts/install-tools.sh databricks` installs it into `.cache/tools` with
its checksum checked; put that folder on `PATH` or point `DATABRICKS_CLI` at the binary. The script
installs Linux and macOS releases only; on Windows it stops with

`error: no release for platform … (linux or darwin, amd64 or arm64)`

### Unit tests are skipped on Windows because HADOOP_HOME is not set

Tests that write files skip with
`local Spark cannot write files on Windows without HADOOP_HOME (winutils.exe); CI runs on Linux`.

**Cause.** Local Spark writes streaming checkpoints, file sinks and Delta tables through Hadoop,
which on Windows needs `winutils.exe` under `HADOOP_HOME`. Reading files works everywhere, so only
the tests that write are skipped ([tests/skips.py](../tests/skips.py)).

**Fix.** None needed for a pull request: CI runs every test on Linux. To run them locally, work in
the devcontainer or WSL, or set `HADOOP_HOME` to a folder whose `bin` holds `winutils.exe`.

### The unit tests fail before the first test because Spark does not start

**Cause.** The unit, contract and data-quality tests run on local Spark, which needs Java 17 or 21
(`JAVA_VERSION` in [ci/versions.env](../ci/versions.env)).

**Fix.** Install a JDK 17 or 21 and set `JAVA_HOME` to it, or use the devcontainer. Then
`uv run just test`.

## Tests

### The Delta tests skip

The tests marked `delta` skip with
`delta-spark is not installed (it lags PySpark releases; ci/scripts/test.sh delta)`.

**Cause.** delta-spark releases lag PySpark, so the dev environment has no delta-spark, and
`uv run just test` leaves the Delta tests out (`-m "not delta"`).

**Fix.** Run `bash ci/scripts/test.sh delta`: it layers the pinned pair (`DELTA_SPARK_VERSION`,
`DELTA_PYSPARK_VERSION` in `ci/versions.env`) over the dev environment for that run and sets
`REQUIRE_DELTA=1`. On Windows the Delta tests also need `HADOOP_HOME` (see above).

### The integration suite skips every test

The tests in `tests/integration` skip with `INTEGRATION_TARGET is not set: …` or
`set DATABRICKS_HOST (CI identity) or DATABRICKS_CONFIG_PROFILE (a profile you choose): the integration suite never falls back to a default profile`.

**Cause.** The suite checks the tables a deployed `bundles/reference` wrote; it never deploys or
starts jobs itself and never picks a profile ([conftest](../tests/integration/conftest.py)).

**Fix.** Deploy the reference bundle to your dev target, then run the stages in order with the
recipe, which starts the stage's job and then checks its tables. Your dev deployment writes personal
schemas, so pass their prefix (`databricks bundle plan -t dev --profile <your-profile>` in
`bundles/reference` shows the resolved names):

```bash
uv run just deploy bundles/reference <your-profile>
uv run just integration reset <your-profile> dev_<user>_reference_
uv run just integration e2e-1 <your-profile> dev_<user>_reference_
uv run just integration e2e-2 <your-profile> dev_<user>_reference_
```

`reset` empties the shared dev landing volume for every developer. The suite runs in dev or test
only (`usage: INTEGRATION_TARGET must be dev or test, got '…'`): Terraform creates the reference
domain in those two environments.

### The validate recipe reports the test as not found

**Cause.** `uv run just validate <bundle> <target>` selects the pytest node
`tests/bundles/test_bundles.py::test_bundle_validates_and_conforms[<bundle>-<target>]`. Its ID is
the bundle folder relative to the repository root, with forward slashes, and the target `dev`,
`test` or `prod`.

**Fix.** Write the folder as listed in [ci/bundle-paths.yml](../ci/bundle-paths.yml), for example
`uv run just validate bundles/sales/orders test`: no backslashes (also on Windows), no trailing
slash.

## Bundles

### Bundle validate or a deployment fails the conformance check

[check_bundle_conformance.py](../ci/scripts/check_bundle_conformance.py) runs after
`databricks bundle validate --strict` in `bundle-validate.sh`, `bundle-deploy.sh` and the bundle
tests. It prints one line per violation, `<bundle> [<target>]: <violation>` (or `conforms`), and
fails the step.

| Violation | Fix |
|---|---|
| `run_as: target '…' must run as a service principal (bundles/_shared/targets.yml)` | Test and prod run as the run service principal: fill `run_as_service_principal` in `bundles/_shared/targets.yml` from layer 30 `bundle_settings`, and do not override `run_as` in the product. |
| `….…: … are managed by Terraform (infra/), not by bundles` | Catalogs, external locations, secret scopes, secrets, cluster policies, SQL warehouses, clusters and instance pools belong to layer 30 ([Day-2 changes](../infra/README.md#day-2-changes)). Remove the resource from the bundle and ask the platform team. |
| `….…: bundles create … only in dev (personal schemas); shared … come from Terraform` | Declare schemas under `targets.dev.resources.schemas` only ([personal dev schemas](../bundles/README.md#personal-dev-schemas)); the shared schemas come from layer 30 `domains`. |
| `job …: missing mandatory tag '…'` (or `pipeline …:`) | The tags come from `presets.tags` in `bundles/_shared/targets.yml`: include the shared files and set the product variables (`domain`, `product`, `cost_center`, `owner_group`, `data_classification`). |
| `job …: classic compute needs tag 'classic_compute_reason' (why serverless cannot run it)` | Use serverless (an `environments` entry instead of a job cluster), or tag the job with the reason ([compute](decisions/compute.md)). |
| `job …: serverless tasks need performance_target (${var.performance_target}: STANDARD, or PERFORMANCE_OPTIMIZED where startup time matters)` | Set `performance_target: ${var.performance_target}` on the job (`STANDARD` in the shared variables; a target or the job may choose `PERFORMANCE_OPTIMIZED` where startup time matters). Left out, the job runs in the costlier `PERFORMANCE_OPTIMIZED` mode. |
| `pipeline …: serverless: true is the default; classic needs tag 'classic_compute_reason'` | Set `serverless: true`, or add the tag with the reason. Lakeflow Connect gateways are exempt. |
| `pipeline …: publish the event log (event_log: <catalog>.ops.<name>)` | Add `event_log` with the product's catalog and the `ops` schema ([observability](operations/observability.md)). |
| `budget_policy_id: set the environment's usage policy (layer 20 output usage_policy_ids)` | Only with `--require-budget-policy`: set `budget_policy_id` from layer 20 (`terraform output usage_policy_ids`). |

Check a bundle before you push with `uv run just validate <bundle> <target>` (offline, the fake
workspace), or against a workspace you can reach with
`bash ci/scripts/bundle-validate.sh <bundle> <target>`.

### Bundle validate --strict fails for test or prod

**Cause.** Test and prod use `mode: production`, which checks that `run_as` is set, the root path is
not shared and the run identity has a permission on the bundle. It reports a problem as a warning,
and `--strict` (what CI runs) makes every warning an error. The usual reason is a `<<FILL_ME>>`
left in `bundles/_shared/targets.yml`.

**Fix.** Fill in the values from
`terraform -chdir=infra/layers/30-databricks-workspace output bundle_settings`
([values to fill in](../bundles/README.md#values-to-fill-in)). Prod deploys only from `main`
(`git.branch`); CI never passes `--force`.

### A deployment is refused because it would delete or recreate resources

**Cause.** In a run without a terminal, the CLI refuses a deployment that deletes or recreates
resources unless it gets `--auto-approve`, because a removed pipeline takes its tables with it.
Renaming a resource key counts as a delete and a create.

**Fix.** Read the list of resources in the failed run's log.

- Not intended: restore the resource or its key, or keep the existing object by binding it with
  the `bundle-bind` workflow (Azure DevOps: pipeline), as the target's deploy service principal
  ([adopt an existing job](how-to/adopt-existing-job.md)).
- Intended: describe it in the pull request, then start CD manually from `main` right after the
  failed run, with the same selection and `allow_destructive` (GitHub) or `allowDestructive`
  (Azure DevOps) set. The flag approves every deletion of that run, for every bundle it deploys,
  in test and then in prod ([destructive deployments](../ci/README.md#destructive-deployments)).

The flag reaches the scripts as `ALLOW_DESTRUCTIVE`; any value but true or false (any case) stops
the run with `usage: ALLOW_DESTRUCTIVE must be true or false, got '…'`.

### A script says the bundle folder has no databricks.yml

`error: … has no databricks.yml`

**Cause.** The bundle scripts take a bundle folder relative to the repository root, such as
`bundles/sales/orders`.

**Fix.** Pass the folder as listed in [ci/bundle-paths.yml](../ci/bundle-paths.yml), with forward
slashes.

### A deployment job fails after deploying the other bundles

`error: failed: …`

**Cause.** On Azure DevOps, one deployment job per environment deploys its whole list
(`bundle-deploy-each.sh`): a failed bundle does not stop the others, and the job fails at the end
with the failed folders.

**Fix.** Read each failed bundle's log above that line. Once the fix is on `main`, the next run of
`main` deploys them again: change detection starts at the last successful run.

### A second product's dev deployment fails on a schema

**Cause.** Two bundles of one domain declare the same personal schema name, so both claim it: the
second deployment fails, and a destroy would drop the other's tables.

**Fix.** Keep the product in the schema name (`${var.product}_silver`), as the template does
([personal dev schemas](../bundles/README.md#personal-dev-schemas)).

## Terraform

### Terraform cannot reach the state storage or the workspace

`terraform init` or `plan` cannot read the state, or layer 30 cannot reach the workspace, from a
laptop or a Microsoft-hosted runner.

**Cause.** The state storage account's firewall denies by default, workspaces have
`public_network_access_enabled = false`, and layer 30 reads connection secrets from the Key Vault
data plane ([network reachability](../infra/README.md#network-reachability)).

**Fix.** Run Terraform from a self-hosted runner or agent in a VNet peered to the environment VNets,
with the privatelink DNS zones linked, or from a jump host there. Layer 00 (bootstrap) also needs
your address or runner subnet in `state_storage.allowed_ip_ranges` or `allowed_subnet_ids`.
`uv run just tf-plan <layer> <env>` uses your `az login` session, so it needs the same network.

### tf-plan refuses a layer or an environment

`usage: unknown layer '…' for …: … (00-bootstrap is applied by a platform admin)`, or
`usage: environment _global has only layer 15-account-global`.

**Cause.** The scripts plan layers 10, 20 and 30 per environment, and layer 15 in `_global` only;
layer 00 is applied once by a platform administrator. The recipe takes the layer first.

**Fix.** `uv run just tf-plan 20-databricks-account dev`, or
`uv run just tf-plan 15-account-global _global`.

### Layer 30 fails to create the Key Vault-backed secret scope

**Cause.** Creating an `AZURE_KEYVAULT` scope needs an Entra token of an identity with Key Vault
Contributor, Contributor or Owner on the vault. Layer 00 gives the Terraform SP Contributor on the
environment subscription, but some tenants still reject service principals here.

**Fix.** A platform administrator with Contributor on the vault creates the scope once:

```bash
databricks secrets create-scope --json @<scope-file> --profile <your-profile>
```

The JSON file holds `scope` (`keyvault`), `scope_backend_type` (`AZURE_KEYVAULT`) and
`backend_azure_keyvault` with the vault's `resource_id` and `dns_name`. Layer 30 then adopts the
scope with an `import` block
(`to = module.secret_scopes.databricks_secret_scope.this["keyvault"]`, `id = "keyvault"`)
([manual steps after layer 20](../infra/README.md#4-manual-steps-after-layer-20-cannot-be-automated-safely)).

### Serverless compute cannot reach the environment's storage

**Cause.** The private endpoints of the network connectivity configuration (NCC) wait for the
storage owner's approval after layer 20. Separately, the serverless egress policy may deny a
destination once it is `ENFORCED`.

**Fix.** List the pending endpoints with
`terraform -chdir=infra/layers/20-databricks-account output ncc_pending_approvals` and approve them
(Storage account > Networking > Private endpoint connections, or
`az network private-endpoint-connection approve`). For egress, query
`system.access.outbound_network` [PUBLIC PREVIEW] for denied destinations and add them to the policy
([networking](architecture/networking.md)).

### Prod layer 30 fails because a governed tag already exists

**Cause.** The environment with `manage_shared_objects = true` (prod) creates the governed tags; an
account that already has a tag policy with the same key (for example `data_classification`) refuses
a second one.

**Fix.** Import the existing tag first with an `import` block
(`to = module.governed_tags[0].databricks_tag_policy.this["<key>"]`, `id = "<key>"`), then apply.

### Destroying an environment stops before deleting data

**Cause.** By design: storage accounts, Key Vaults, workspaces and the state storage have
`prevent_destroy = true`, and catalogs, schemas and external locations use `force_destroy = false`.

**Fix.** Follow [tearing down an environment](../infra/README.md#tearing-down-an-environment): keep
what you need, drop the data, destroy layer 30, then remove `prevent_destroy` in a short-lived
branch (never on `main`) and destroy layers 20 and 10.

## CI runs

### A job cannot reach the private workspace or the Terraform state

A deployment, an integration stage or a Terraform plan times out or is refused on a hosted runner.

**Cause.** Workspaces and the state storage are private. Offline jobs run on `ubuntu-latest`; the
jobs that reach a workspace or the state need self-hosted runners in the VNet.

**Fix.** Point the runner settings at runners in a peered VNet: the repository variables
`DEV_RUNNER_LABELS` and `RELEASE_RUNNER_LABELS` (JSON lists of labels) on GitHub, `DEV_POOL` and
`RELEASE_POOL` in `.azuredevops/templates/variables.yml` on Azure DevOps. The dev and release
runners stay separate; their requirements are in [runners](../ci/README.md#runners).

### A re-run of a run of main is refused

`error: attempt … of a run of main: a re-run keeps this run's commit and could deploy or apply older code over a newer successful run; start a new run of main instead`

**Cause.** GitHub "Re-run jobs" and Azure DevOps "Retry stage" or "Rerun failed jobs" keep the run's
commit and its change detection: after a newer successful run, a re-run would deploy or apply
older code over newer. Every deploying, planning and applying script refuses it first
(`refuse_rerun_of_main` in `lib.sh`). Runs of other branches (shared dev, pull requests) may be
re-run.

**Fix.** Start a new run of `main`. It diffs from the last successful run, so it covers the same
changes ([change detection](../ci/README.md#change-detection)). A run whose commit is older than
the last successful run fails the same way in change detection:

`error: this run's commit … is older than the last successful run (…): start a new run of … instead of re-running an old one`

### Azure DevOps: an approval timed out and the incomplete stage failed

`error: a stage this run needed did not succeed (an approval timed out or a stage was skipped): the run fails so that the next run of main deploys or applies these changes again; start a new run of main (retrying a stage of this run is refused)`

**Cause.** On Azure DevOps a timed-out approval skips its stage instead of failing it, so the later
environments do not run either. The last stage (`incomplete`,
[report-incomplete.sh](../ci/scripts/report-incomplete.sh)) fails the run, so that the run does not
count as the last success and the next run of `main` still covers its changes.

**Fix.** Start a new run of `main` and approve it in time; retrying the skipped stage is refused.
Runs of `main` go one at a time, so a run waiting for an approval holds the next one back: approve
or reject it. On GitHub a rejected approval, or one left for 30 days, fails the job and the run;
the next run of `main` covers its changes ([GitHub Actions](../ci/README.md#github-actions)).

### Change detection cannot list the pipeline's runs

`error: cannot list the pipeline's runs (…)`, or, outside a pipeline,

`error: last_success.py runs inside GitHub Actions or Azure Pipelines`

**Cause.** CD and Terraform runs of `main` diff from the commit of the pipeline's last successful
run, which [last_success.py](../ci/scripts/last_success.py) reads from the CI API; a failure stops
the run rather than guess. On GitHub the job needs `actions: read`; on Azure DevOps the step must
map `SYSTEM_ACCESSTOKEN`. Outside a pipeline there is no API to ask.

**Fix.** Keep the permissions the workflows and pipelines set, and re-check the token settings if
they were changed. Locally, use `ci/scripts/changes.sh --base <ref>` or `--all`. Change detection
that selects everything usually means a shallow clone: the checkouts use `fetch-depth: 0`.

### Change detection refuses an environment folder

`error: infra/envs/…: not a CI environment; add it to _KNOWN_ORDER in …`

**Cause.** [changed_layers.py](../ci/scripts/changed_layers.py) reads the environment folders
under `infra/envs/` and refuses one that `_KNOWN_ORDER` does not list: the workflows plan and apply
only those environments, so a change under another folder would be listed and then planned by no
job. The message goes on to name `ci/scripts/changed_layers.py` and the workflows.

**Fix.** Make the code changes of [add an environment](how-to/add-environment.md) in the same pull
request as the folder: the environment in `_KNOWN_ORDER`, in promotion order, and its plan and
apply jobs in the workflows. A folder that is not an environment does not belong under
`infra/envs/`.

### Lint fails: the configuration reference is stale

`error: lint failed: …` lists `configuration reference`; above it, `config_reference.py` prints a
diff and says the page is stale.

**Cause.** The [configuration reference](reference/configuration.md) is generated from the files
that define the settings: the `<<FILL_ME>>` placeholders, Terraform layer variables, bundle
variables, the template's prompts, the configuration schemas, tool versions and CI settings. A
change to one of them needs the page regenerated in the same change.

**Fix.** Run `uv run --frozen python ci/scripts/config_reference.py --write` and commit the page.

### Lint or a tool install fails on a missing pinned checksum

In lint (check `tool checksums`):

`error: no pinned checksum in … for: … (run ci/scripts/install-tools.sh --update-checksums)`

When a tool is installed:

`error: no pinned checksum for … in …: run ci/scripts/install-tools.sh --update-checksums`

**Cause.** A version in `ci/versions.env` changed, and
[ci/tool-checksums.txt](../ci/tool-checksums.txt) has no SHA-256 for some release archives of the
new version.

**Fix.** Run `bash ci/scripts/install-tools.sh --update-checksums` (it needs the network) and review
the new checksums like code: they are trusted from then on. A checksum that no longer matches its
archive stops the install:

`error: checksum of … is …, ci/tool-checksums.txt pins …: not installed`

Do not update the pin without finding out why the release changed.

### The Azure Pipelines schema check fails offline

`error: cannot download …: … (offline?)`, then `error: lint failed: …` lists
`azure pipelines schema`.

**Cause.** [check_ado_pipelines.py](../ci/scripts/check_ado_pipelines.py) validates the pipelines
against the published Azure Pipelines schema at a pinned commit. It downloads the schema once into
`.cache/azure-pipelines` and uses it only when its SHA-256 matches.

**Fix.** Run the lint once with network access; later runs use the cached copy. The check runs
only while `.azuredevops/` exists.

## Documentation build

### The strict build fails on a broken link or anchor

`uv run just docs` (or `bash ci/scripts/docs.sh`) fails, and MkDocs reports a link whose target or
anchor does not exist.

**Cause.** The build runs `mkdocs build --strict` with every check at `warn`, so any warning fails
it ([documentation site](../ci/README.md#documentation-site)). Anchors are made the way the Git host
makes them: lower case, spaces to hyphens, punctuation dropped (`## Use when / avoid when` is
`#use-when--avoid-when`). A link to a repository file that does not exist fails in the hook, with
`<page>: link '<target>' points to <path>, which does not exist`.

**Fix.** Link docs pages relatively within `docs/` and repository files by their path relative to
the page, as the Git host renders them (from `docs/how-to/`: `../../ci/README.md`). Check the
heading of an anchor in the target page. Then `uv run just docs` again, or `uv run just docs-serve`
to see the page.

### The strict build fails because a page is not in the nav

**Cause.** A Markdown file under `docs/` that `mkdocs.yml` does not list in `nav` is a warning,
which the strict build turns into an error. A README that should be a page must be listed in
`extra.repository.pages`.

**Fix.** Add the page to `nav` in [mkdocs.yml](../mkdocs.yml) (and, for a README, to
`extra.repository.pages`), or remove the file.

### A link to a repository file shows as code, not as a link

**Cause.** The hook turns a link to a README that is a page into a site link, and any other
repository file into its path as code, unless `extra.repository.file_url` in `mkdocs.yml` names the
repository's file URL.

**Fix.** Set `extra.repository.file_url` (examples in `mkdocs.yml`), or leave it empty for internal
documentation.

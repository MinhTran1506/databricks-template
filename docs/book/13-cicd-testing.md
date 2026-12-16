# Chapter 13: CI/CD and testing

## What you'll learn

- Why both CI systems (GitHub Actions and Azure DevOps) run the same scripts, and what each script
  does.
- The path of a change, from a pull request to production, for bundles and for Terraform.
- How a run decides what to deploy or plan (change detection), and why a re-run of `main` is
  refused.
- How CI signs in without a single stored secret, and why there are two groups of runners.
- The test layers, from fast unit tests on a laptop to the integration suite in the test workspace,
  and what each one proves.

Earlier chapters mentioned CI in passing: the conformance check ([Chapter 6](06-bundles.md)), the deploy and run
service principals ([Chapter 12](12-governance-security.md)), the lockfile and `--frozen` ([Chapter 5](05-python-and-uv.md)). This chapter follows a
change through the pipelines and explains the tests that guard each step. The reference pages are
the [CI/CD overview](../architecture/cicd.md) and [ci/README.md](../../ci/README.md), which has
every repository setting.

## One set of scripts, two CI systems

The repository ships two complete CI options: **GitHub Actions** (`.github/workflows/`) and
**Azure DevOps Pipelines** (`.azuredevops/pipelines/` with its `templates/`). A company keeps the
one of its Git platform and deletes the other folder
([choose one option](../../ci/README.md#choose-one-option)).

Two options would normally mean two sets of logic that drift apart. Here the YAML only wires
runners, identities and approvals. **Every step calls a script in `ci/scripts/`**, the same
scripts the `justfile` runs on a laptop. A failure in CI can therefore be reproduced locally with
the same command, and the two options behave alike.

| Script | Does |
|---|---|
| `lint.sh` | every linter (ruff, sqlfluff, yamllint, shellcheck, actionlint or the Azure Pipelines schema check), reporting every failure at the end |
| `test.sh unit\|bundles\|delta\|integration` | the test suites as CI runs them (below) |
| `changes.sh`, with `changed_bundles.py`, `changed_layers.py` and `last_success.py` | what a run covers: changed bundles per target, Terraform layers, whether the integration suite runs |
| `bundle-validate.sh`, `bundle-deploy.sh`, `bundle-deploy-each.sh`, `bundle-run.sh` | validate with the conformance check, deploy one bundle or a list, run a job and wait |
| `bundle-bind.sh` | binds a bundle resource to an existing job or pipeline, or releases it ([Chapter 6](06-bundles.md)) |
| `tf-check.sh`, `tf-plan.sh`, `tf-apply.sh` | offline Terraform checks (fmt, validate, `terraform test` with mocked providers, tflint, Checkov), plan, plan and apply layer by layer |
| `docs.sh` | the strict build of this site |
| `install-tools.sh` | installs uv, the Databricks CLI, Terraform and tflint, refusing any archive whose checksum differs from `ci/tool-checksums.txt` |
| `report-incomplete.sh` | fails an Azure DevOps run of `main` that skipped a stage it needed |

Every tool version is pinned in one file, `ci/versions.env`, which the CI systems and the scripts
read (`export-versions.sh` hands it to the CI system). GitHub actions are pinned to full commit
SHAs, and the contract tests accept only the SHAs listed in `ALLOWED_ACTIONS`
(`tests/contract/test_ci.py`). `setup-uv` runs with `require-checksums: "true"`.

!!! warning "Pitfall"
    Changing a version in `ci/versions.env` is not enough. Run
    `bash ci/scripts/install-tools.sh --update-checksums` and commit the new
    `ci/tool-checksums.txt`, then review those checksums like code: from then on they are trusted.
    And because `ci/versions.env` is a global path of the bundle registry, the change redeploys
    every bundle.

!!! warning "Pitfall"
    The GitHub option needs **GitHub Enterprise Cloud**. On the Free, Pro and Team plans, required
    reviewers on environments work only in public repositories, and the approvals of `prod`,
    `infra-test` and `infra-prod` need them in a private one. On another plan, use the Azure DevOps
    option ([GitHub Actions](../../ci/README.md#github-actions)).

## The path of a change

The workflows and pipelines of this chapter (CD, Terraform in CI, the integration suite, the
bind workflow) are **built, not yet run**: they are tested offline, by contract tests and the
Azure Pipelines schema check, but have not yet run against a workspace. "What has not run yet",
at the end of the integration suite section, lists what has.

```mermaid
flowchart LR
  pr["pull request"] --> ci["CI: lint, tests,<br/>validate every bundle,<br/>Terraform checks, docs"]
  pr --> tfpr["Terraform plan of the<br/>changed dev layers"]
  ci --> merge["merge to main"]
  tfpr --> merge
  merge --> t["deploy the changed<br/>bundles to test"]
  t --> it{"reference<br/>changed?"}
  it -->|"yes"| suite["integration suite<br/>in test"]
  it -->|"no"| pa{"prod approval"}
  suite --> pa
  pa --> p["deploy the changed<br/>bundles to prod"]
  merge --> tdev["Terraform: dev<br/>plan and apply"]
  tdev --> ttest["test: plan,<br/>approval, apply"]
  ttest --> tprod["prod: plan,<br/>approval, apply"]
  tprod --> tglob["layer 15: plan,<br/>approval, apply"]
```

| Stage | When | What | GitHub | Azure DevOps |
|---|---|---|---|---|
| CI | every pull request to `main`, every commit on `main` | lint, tests, validation of every bundle and target, Terraform checks when Terraform changed | `ci.yml` | `ci.yml` |
| Docs | the same | the strict site build | `docs.yml` | `ci.yml`, job `docs` |
| Terraform pull request | a pull request touching a dev layer | plan of the changed dev layers, shown on the pull request | `terraform.yml` | `terraform.yml` |
| Terraform | merge to `main` | dev, then test, prod and layer 15, each apply after its approval (dev has none) | `terraform.yml` | `terraform.yml` |
| Test, then Prod | merge to `main` | changed bundles to test, the integration suite when needed, then prod after its approval | `cd-bundles.yml` | `cd-bundles.yml` |
| Dev (optional) | manual, any branch | the bundles changed since `main` to the shared dev deployment | `cd-bundles.yml` | `cd-bundles.yml` |
| Bind (manual) | manual, from `main` | adopts an existing job or pipeline into a bundle ([Chapter 6](06-bundles.md)) | `bundle-bind.yml` | `bundle-bind.yml` |

Branching is **trunk-based**: short-lived branches, pull requests to a protected `main`, and every
merge goes to test. A release is the promotion of a `main` commit through the prod approval. A
hotfix is a branch and a pull request like any other change. Prod refuses any other branch
(`git.branch` in `bundles/_shared/targets.yml`, [Chapter 6](06-bundles.md)). Engineers deploy their own work to
their personal dev target with `uv run just deploy <bundle> <your-profile>`. CI deploys test and
prod, and only from `main`.

## Pull request checks

The CI workflow runs offline, on hosted runners (`ubuntu-latest`), and needs no workspace:

| Job | Runs | Proves |
|---|---|---|
| `changes` | `changes.sh --base <merge base>` | which bundles and layers the pull request touches |
| `lint` | `lint.sh` | style and static checks of Python, SQL, YAML, shell and the CI YAML |
| `tests` | `test.sh unit` | unit, contract and data-quality tests, then each product's own tests |
| `delta` | `test.sh delta` | the SQL that needs Delta (`MERGE`, writes) runs on local Delta Lake |
| `bundles` | `test.sh bundles` | every bundle validates `--strict` for every target and conforms |
| `terraform-checks` | `tf-check.sh`, when Terraform changed | fmt, validate, `terraform test`, tflint and Checkov on `infra/` |

How can `databricks bundle validate` run without a workspace? It needs one for a few calls (the
current user, warehouse and cluster policy lookups, the bundle's workspace path).
`tests/bundles/fake_workspace.py` is an in-process HTTP server that answers exactly those calls,
with warehouse and policy names that follow Terraform layer 30. Any other call returns 404, so a
new CLI call shows up as a test failure instead of passing silently. Every bundle and every target,
including prod, is validated on every pull request without network access.

!!! warning "Pitfall"
    On a laptop, a suite whose tool is missing **skips**: the bundle tests without a Databricks
    CLI of at least the pinned version (1.30.0 in `ci/versions.env`), the Delta tests without
    `delta-spark`, the integration suite without a workspace. On Windows without `HADOOP_HOME`, the
    tests that write files through local Spark (Delta, stream checkpoints) skip too. In CI a skip
    would pass silently, so `test.sh` sets `REQUIRE_DATABRICKS_CLI=1`, `REQUIRE_DELTA=1` and
    `REQUIRE_INTEGRATION=1`, which turn those skips into failures (`tests/skips.py`). A green local
    run with skips is not a green CI run: read the summary line. If the CLI on your `PATH` is
    older, point the suite at another binary: `DATABRICKS_CLI=<path> bash ci/scripts/test.sh bundles`.

## Change detection

A run deploys or plans only what its changes touch. For bundles, the registry
`ci/bundle-paths.yml` lists each bundle with the paths that trigger it:

```yaml
global_paths:
  - ci/versions.env
  - ci/bundle-paths.yml
  - ci/scripts/bundle-*.sh
  - ci/scripts/lib.sh
  - ci/scripts/check_bundle_conformance.py

bundles:
  # Copy-ready resource snippets: validated for every target, never deployed.
  bundles/_shared/resource-library:
    paths:
      - bundles/_shared/**
    deploy: []

  bundles/platform-observability:
    paths:
      - bundles/platform-observability/**
      - bundles/_shared/**
      - src/dataplatform/** # the wheel it builds and installs
      - src/jobs/** # synced: the DQ collector script
    deploy: [test, prod]
```

- `global_paths` select **every** bundle. They change how every bundle is validated and deployed.
- A bundle's `paths` are its own folder, the shared includes, and everything it syncs or builds
  from outside its folder. `tests/contract/test_ci.py` fails when a path a bundle uses is missing
  from its triggers, and when a bundle is missing from the registry.
- `deploy` lists where CD takes it after a merge. The registry refuses a bundle that deploys to
  prod but not to test, because prod follows a successful test deployment. `bundles/reference`
  deploys to test only and has `integration: true`: its changes start the integration suite.
- A new product pastes the `ci-paths.snippet` the template generates for it ([Chapter 2](02-repository-tour.md), [Chapter 15](15-walkthroughs.md)).
- A renamed or moved file counts for its old and its new place (`git diff --no-renames`), so a file
  moved from one bundle to another selects both.

For Terraform, `changed_layers.py` selects layers by what changed. A change under `infra/modules/`
selects every layer of every environment and the global layer (it does not work out which layers
use the module), a layer folder selects that layer in every environment, and a layer's tfvars selects
that layer in one environment. A selected layer also re-plans the later layers that read its
outputs (layer 10 selects 20 and 30, layer 20 selects 30). Layer 00 is never planned: a platform
administrator applies it by hand.

**The base of the diff** is what makes this safe:

- On a pull request, it is the merge base with `main`.
- On `main`, it is the commit of **the pipeline's last successful run**
  (`changes.sh --since-last-success`, through `last_success.py`). A failed run, a rejected approval
  or a run replaced while it waited loses nothing: the next successful run covers its changes.
  Without a successful run yet, when that commit is not in the clone, or when `main` was rewritten,
  everything is selected. If the CI API fails, the job fails rather than guess.
- A manual run can select everything (`all`), for a redeploy or a Terraform drift correction.

!!! warning "Pitfall"
    **Never re-run a run of `main`.** A re-run keeps its old commit and its old change detection, so
    after a newer successful run it would deploy older code over newer. `refuse_rerun_of_main` in
    `ci/scripts/lib.sh` makes such a re-run fail before it deploys, plans or applies anything. Start a new run of
    `main` instead: it covers the same changes. Runs of other branches can be re-run. And a bundle
    removed from the registry is no longer deployed, but what it deployed stays until someone runs
    `databricks bundle destroy` for each target.

## Deploying bundles

The test deployment job of `.github/workflows/cd-bundles.yml`:

```yaml
deploy-test:
  needs: changes
  if: github.ref == 'refs/heads/main' && inputs.environment != 'dev' && needs.changes.outputs.test != '[]'
  runs-on: ${{ fromJSON(vars.RELEASE_RUNNER_LABELS) }}
  environment: test
  timeout-minutes: 60
  permissions:
    contents: read
    id-token: write
  strategy:
    fail-fast: false # every bundle gets its deployment; prod waits for all of them
    matrix:
      bundle: ${{ fromJSON(needs.changes.outputs.test) }}
  env:
    DATABRICKS_AUTH_TYPE: azure-cli
  steps:
    ...
    - uses: azure/login@a641126d1b8aa4d1fa005f4f92df94a3a4c4c906 # v3.1.0
      with:
        client-id: ${{ vars.AZURE_CLIENT_ID }}
        tenant-id: ${{ vars.AZURE_TENANT_ID }}
        allow-no-subscriptions: true
    - run: bash ci/scripts/bundle-deploy.sh "$BUNDLE" test
      env:
        BUNDLE: ${{ matrix.bundle }}
        ALLOW_DESTRUCTIVE: ${{ inputs.allow_destructive }}
```

- `if:` deploys only from `main`, and only when change detection found bundles for test.
- `runs-on` picks the **release** runners. The workspaces are private, so the job runs on a
  self-hosted runner inside the network.
- `environment: test` is what gives the job its identity. The environment holds
  `AZURE_CLIENT_ID`, the test deploy service principal, and the federated credential trusts only
  jobs of that environment.
- `id-token: write` lets the job ask GitHub for the token it exchanges for that identity. Apart
  from `contents: read`, to check out the code, no other permission is granted.
- The `matrix` deploys each changed bundle in its own job, and `fail-fast: false` lets every bundle
  finish, so one failure does not hide another.
- `DATABRICKS_AUTH_TYPE: azure-cli` makes the Databricks CLI use the Azure session that
  `azure/login` created.

`bundle-deploy.sh` does three things. It calls `refuse_rerun_of_main`. It validates the bundle
`--strict` and runs the conformance check (`validate_bundle`). Then it deploys. The prod job is the
same with `environment: prod`, whose required reviewers make it wait for the **prod approval**. It
runs only when every test deployment succeeded and the integration suite passed or was not needed.
With **Prevent self-reviews** on, whoever started or pushed the run cannot approve it.

Azure DevOps has no matrix for deployments. One job per environment deploys its list of bundles
with `bundle-deploy-each.sh` and reports every failure at the end. Its runs of `main` go one at a
time (`trigger: batch`), so a run waiting for the prod approval holds the next one back. An
approval that times out **skips** its stage instead of failing it, so the last stage
(`report-incomplete.sh`) fails the run, and the next run of `main` picks the changes up again.

!!! warning "Pitfall"
    A deployment that would **delete or recreate** resources fails instead of asking. A removed
    pipeline takes its tables with it. Read the list in the failed run, then run CD by hand with
    `allow_destructive` (GitHub) or `allowDestructive` (Azure DevOps). The flag is not bound to the
    list you read. It approves every deletion of that run, for every bundle it deploys, in test and
    then in prod. Run it from `main` right after the failed run, with the same selection, check the
    deploy log of each environment, and describe the change in the pull request
    ([destructive deployments](../../ci/README.md#destructive-deployments)).

## How CI signs in

No client secret, token or personal access token is stored anywhere. Every CI sign-in uses
**workload identity federation** with Microsoft Entra ID: the CI system issues a short-lived token
for one job, and Entra ID exchanges it for an access token of a service principal whose federated
credential trusts exactly that job. Layer 00 creates the federated credentials.

```mermaid
sequenceDiagram
  participant J as CI job in environment test
  participant G as GitHub token issuer
  participant E as Microsoft Entra ID
  participant W as test workspace
  J->>G: request an ID token (id-token write)
  G-->>J: token whose subject names the repository<br/>and the environment test
  J->>E: azure/login exchanges it for the test deploy SP
  E-->>J: access token, about one hour,<br/>only if the subject matches the federated credential
  J->>W: bundle-deploy.sh, Databricks CLI with azure-cli auth
  W-->>J: deployed as the test deploy SP
```

| Identity | GitHub | Azure DevOps | Used for |
|---|---|---|---|
| deploy SP of each environment | environment `<env>` | service connection `sc-<prefix>-deploy-<env>` | bundle deployments, binds, the integration suite (test) |
| Terraform SP of each environment | environment `infra-<env>` | service connection `sc-<prefix>-tf-<env>` | Terraform plans and applies; the prod one also runs layer 15 |
| run SP | none | none | runs the deployed jobs; nothing signs in as it |

Terraform signs in the same way. The `azurerm` provider uses `ARM_USE_OIDC=true` with the
environment's client ID, and the Databricks provider uses the Azure CLI session ([Chapter 4](04-infrastructure.md)).

!!! warning "Pitfall"
    A federated access token lasts about an hour, so long work is split so that each part signs in
    again. Each stage of the integration suite has its own `azure/login` on GitHub and its own
    `AzureCLI@2` task on Azure DevOps. On Azure DevOps, Terraform asks for a fresh token whenever it
    needs one (`tf_identity` in `lib.sh`). On GitHub, a Terraform apply must finish within the hour.

## Terraform in CI

The Terraform pipeline follows the order of the layers and the environments:

- A **pull request** that touches a dev layer gets a plan of the changed dev layers, as the dev
  Terraform service principal on a dev runner. GitHub shows it as a comment, Azure DevOps in the
  run summary.
- After the **merge**, dev is planned and applied without approval, then test is planned, approved
  and applied, then prod, then the account-wide layer 15 as prod.
- On GitHub, the identity comes with the environment, so the reviewers of `infra-test` and
  `infra-prod` approve twice: the plan job, then the apply job, which runs only when the plan has
  changes. On Azure DevOps, plans need no approval (the service connection's branch control keeps
  test and prod to `main`), and each apply waits for one.

The apply plans **again** after the approval and applies that plan, layer by layer, because layers
20 and 30 read the outputs of the layers before them. A plan saved before layer 10 applied would be
stale. This is an accepted risk: drift while the approval waited can make the applied plan differ
from the one the reviewers read. The apply log shows every plan, and the resources that hold data
refuse deletion (`prevent_destroy`).

## Runners and trust

Offline jobs run on hosted runners. Jobs that reach a workspace or the Terraform state run on
self-hosted runners in the VNet, because both are private. They come in two groups that never share
a runner:

| Group | Jobs | Branches |
|---|---|---|
| dev | pull request plans, the dev apply, the shared-dev run | any branch |
| release | test, prod, layer 15, the bind | `main` only |

Why two groups? Anyone who can push a branch can run code on a dev runner: a pull request plan
runs the branch's Terraform. Anything such a job left behind (a tool in a cache, a git hook, an
Azure CLI login) would run with the next job's identity. So release runners never run a dev job,
every runner is **ephemeral** (one job, then discarded). On GitHub, the release group is limited to
`terraform.yml`, `cd-bundles.yml` and `bundle-bind.yml` at `refs/heads/main`. On Azure DevOps, the
release pool has a Branch control check for `refs/heads/main`. Fork pull requests never reach the
self-hosted runners. The [runners section](../../ci/README.md#runners) lists the requirements and
outbound addresses.

The accepted risk is stated plainly in the [accepted risks](../../ci/README.md#accepted-risks).
Anyone who can push a branch can act as the **dev** identities, which can write to every dev domain
catalog. That reaches dev data only, and CODEOWNERS or required reviewers on `.github/` and
`.azuredevops/` review pipeline changes before they reach `main`.

## The testing strategy

```mermaid
flowchart TB
  i["integration suite<br/>4 stages in the test workspace: few, slow, real"]
  d["delta tests<br/>MERGE and writes on local Delta Lake"]
  b["bundle tests<br/>every bundle and target against the fake workspace"]
  c["contract tests<br/>the repository agrees with itself"]
  u["unit and data-quality tests<br/>functions, jobs and rule sets on local Spark: many, fast"]
  i --- d --- b --- c --- u
```

| Layer | What it proves | Where | Run it |
|---|---|---|---|
| unit | each library function, job script and pipeline module does what it says, on small DataFrames | `tests/unit` (local Spark, Java 17 or 21) | `uv run just test` |
| data quality | each rule catches the rows it must and keeps the rows it must | `tests/data_quality` | `uv run just test` |
| contract | the repository is consistent: pipeline graphs match their bundle settings, SQL file tasks pass exactly the parameters their files read, every configuration file matches its JSON schema, every wheel builds where its bundle installs it from, the CI registry and pipelines are complete, the docs build and name existing recipes, values agree across Terraform, bundles and the template | `tests/contract` | `uv run just test` |
| product | a product's own transformation functions | `bundles/<domain>/<product>/tests` | `uv run just test` |
| bundles | every bundle validates `--strict` for every target and conforms; every dashboard definition is well-formed; the template generates bundles that validate and pass their own tests | `tests/bundles` | `uv run just validate <bundle> [target]` (one bundle), `bash ci/scripts/test.sh bundles` (all) |
| delta | the SQL that local Spark cannot run without Delta, executed for real | tests marked `delta` | `bash ci/scripts/test.sh delta` |
| integration | the reference jobs and pipelines produce the expected tables in a real workspace | `tests/integration` | `uv run just integration <stage> <your-profile> <schema prefix>` |

A few test helpers deserve a name, because you will meet them when you add code:
`tests/fake_dp.py` records what a pipeline file declares ([Chapter 7](07-shared-library.md)), `tests/recording_session.py`
records the SQL a job sends without running it, and `tests/sql_script.py` runs a converted SQL file
on local Spark ([Chapter 11](11-migration.md)).

### The integration suite

The integration suite is the only layer that runs in Databricks. CD runs it in test after the
reference bundle (or something it uses) was deployed, in four stages:

| Stage | Runs | Then checks |
|---|---|---|
| `reset` | `reference_reset`: empties the reference domain, seeds batch 1, fully refreshes the pipelines ([Chapter 10](10-quality-backfill-reconciliation.md)) | nothing |
| `e2e-1` | `reference_e2e` with one seed batch | exact row counts and contents of the reference tables (`test_reference_e2e.py`) |
| `e2e-2` | `reference_e2e` with two seed batches | the same after the second batch: updates, deletes and SCD type 2 history |
| `sql-examples` | `reference_sql_examples` ([Chapter 11](11-migration.md)) | the tables the converted Synapse examples wrote, and their failure paths |

Each stage starts its job with `bundle run`, which waits for the run and fails with it, and then
runs pytest against the tables. The reference domain exists in dev and test only, and
`test.sh` refuses any other target.

To run a stage against your own dev deployment of `bundles/reference`:

```bash
uv run just integration e2e-1 <your-profile> dev_<user>_reference_
```

The checks never fall back to a default profile, because it could point at another workspace. The
recipe passes the profile you name, and in CI `test.sh` gives them the host of the target the job
ran in. Run directly without either, the checks skip. The schema prefix is needed because dev
writes to personal schemas ([Chapter 6](06-bundles.md)). In test it is empty.

!!! warning "Pitfall"
    The `reset` stage empties the shared dev landing volume for every developer, not only for you
    ([Chapter 10](10-quality-backfill-reconciliation.md)). Warn your colleagues before you run it in dev, or leave the full suite to CI in
    test.

**What has not run yet.** The CI/CD pipelines themselves, the integration suite, the Terraform
applies and the bind have not been run against real workspaces. On the Windows machine the template
was built on, lint, the unit, contract, data-quality and bundle tests, the Terraform checks and the
docs build run and pass. The Delta tests and the unit tests that write files through local Spark
were skipped there (no `HADOOP_HOME`), and the products' own tests have only run locally. The first
Linux CI run is the first run of those, and the first runs of CD and of the integration suite in a
real test workspace are the template's next proof.

## Running it all locally

| You want to | Run |
|---|---|
| set up the environment and the git hooks | `uv run just setup` |
| lint as CI does | `uv run just lint` |
| run unit, contract, data-quality and product tests | `uv run just test` (arguments go to pytest) |
| validate one bundle for one target, offline | `uv run just validate bundles/sales/orders test` |
| deploy your dev copy | `uv run just deploy bundles/sales/orders <your-profile>` |
| plan one Terraform layer | `uv run just tf-plan <layer> <env>` |
| build the docs site | `uv run just docs` |
| run the Delta tests | `bash ci/scripts/test.sh delta` |

The git hooks (`.pre-commit-config.yaml`, installed by `uv run just setup`) run the same linters on
the files of each commit, plus `terraform fmt`, tflint, Checkov and gitleaks, a secret scanner.
The devcontainer (`.devcontainer/`) brings Python 3.12, Java 21 and the Azure CLI, installs uv, the
Databricks CLI, Terraform and tflint at the versions in `ci/versions.env`, then runs `uv sync` and
installs the hooks. It holds no credentials: sign in yourself (`az login`,
`databricks auth login --profile <your-profile>`).

## Key takeaways

- Both CI options are thin wiring around the same `ci/scripts/`, which the `justfile` also runs:
  reproduce a CI failure locally with the same command.
- A change goes through pull request checks, then test, the integration suite when the reference
  bundle changed, and the prod approval. Terraform goes environment by environment, each apply
  after its approval.
- Change detection compares against the last successful run of `main`, so nothing is lost when a
  run fails, and a re-run of `main` is refused.
- CI signs in with workload identity federation: no stored secret, one identity per environment and
  purpose, tokens that last about an hour. Dev and release runners never mix.
- The test layers go from many fast unit tests on local Spark, through contract and offline bundle
  tests, to a four-stage integration suite in the test workspace. In CI, a skipped suite fails.
- The pipelines and the integration suite have not yet run against real workspaces.
- Next, [Chapter 14](14-operations.md) covers operations: what to watch once the platform runs, and what to do when
  something fails.

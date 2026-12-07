# CI/CD

Two ready options run the same stages (design §8.4) with the same scripts: **GitHub Actions**
(`.github/`) and **Azure DevOps Pipelines** (`.azuredevops/`). Keep one ("Choose one option"). The
YAML only wires tools, identities and approvals; every step calls a script in `ci/scripts`, so both
options behave alike and a developer runs the same commands locally (`justfile`).

| Stage (design §8.4) | When | What | GitHub | Azure DevOps |
|---|---|---|---|---|
| PR | every pull request to `main`, every commit on `main` | lint, unit/contract/data-quality tests, Delta tests, `bundle validate --strict` of every bundle and target (fake workspace), offline Terraform checks when Terraform changed | `workflows/ci.yml` | `pipelines/ci.yml` |
| Terraform PR | pull request touching dev layers | plan of the changed dev layers, shown on the pull request | `workflows/terraform.yml` (comment) | `pipelines/terraform.yml` (run summary) |
| Terraform | merge to `main` | changed layers: dev → plan test → *approval* → test → plan prod → *approval* → prod → account-global | `workflows/terraform.yml` | `pipelines/terraform.yml` |
| Test | merge to `main` | changed bundles to test; the integration suite when `bundles/reference` (or what it uses) changed | `workflows/cd-bundles.yml` | `pipelines/cd-bundles.yml` |
| Prod | after Test | the changed bundles to prod, after the prod *approval* | `workflows/cd-bundles.yml` | `pipelines/cd-bundles.yml` |
| Dev (optional) | manual run, any branch | the bundles changed since `main` to the shared dev workspace, as the dev deploy SP | `cd-bundles.yml`, `environment: dev` | `cd-bundles.yml`, `environment: dev` |
| Bind (manual) | by hand, from `main` | binds a bundle resource to an existing job or pipeline in test or prod (or releases it) as that environment's deploy SP, then prints the plan ([adopt an existing job](../docs/how-to/adopt-existing-job.md)) | `workflows/bundle-bind.yml` | `pipelines/bundle-bind.yml` |
| Docs | every pull request to `main`, every commit on `main` | `mkdocs build --strict` of the documentation site; on GitHub, optionally published to Pages from `main` ("Documentation site") | `workflows/docs.yml` | `pipelines/ci.yml` (job `docs`) |

Engineers deploy their own work to their dev target themselves (`just deploy <bundle> <profile>`);
CI deploys test and prod only from `main`.

## Scripts

| Script | Does |
|---|---|
| `lint.sh` | every linter: ruff, sqlfluff (dbt separately), yamllint, shellcheck, actionlint (GitHub option), the Azure Pipelines schema check (Azure option); lists every failed check |
| `test.sh unit\|bundles\|delta\|integration <stage>` | the test suites as CI runs them; CI suites fail instead of skipping (`REQUIRE_*`) |
| `changes.sh --base <ref> \| --all \| --since-last-success` | what a run covers: changed bundles per target, Terraform layers and environments, whether the integration suite runs (job outputs) |
| `changed_bundles.py`, `changed_layers.py` | the change detection behind `changes.sh` (registry `ci/bundle-paths.yml`, layer order) |
| `last_success.py` | the commit of the pipeline's newest successful run on `main` (GitHub or Azure DevOps API) |
| `bundle-validate.sh`, `bundle-deploy.sh`, `bundle-deploy-each.sh`, `bundle-run.sh` | validate (with the conformance check `check_bundle_conformance.py`), deploy one bundle or a list, run a job and wait |
| `bundle-bind.sh` | bind one resource of a bundle to an existing job or pipeline in test or prod, or release it, then show the next deployment's plan |
| `tf-check.sh`, `tf-plan.sh`, `tf-apply.sh` | offline Terraform checks; plan; plan and apply layer by layer |
| `export-versions.sh` | hand `ci/versions.env` to the CI system; on GitHub, also keep the Azure CLI login in the job's temporary folder (`AZURE_CONFIG_DIR`) |
| `install-tools.sh <tool>...`, `--update-checksums`, `--check-checksums` | install uv, the Databricks CLI, Terraform and tflint from their releases, refusing an archive whose SHA-256 differs from `ci/tool-checksums.txt`; write that file after a version change; check that it covers every release (`lint.sh`) |
| `docs.sh [--serve]` | the documentation site: `mkdocs build --strict` into `SITE_DIR` (a check without it), or a local preview |
| `report-incomplete.sh` | fail an Azure DevOps run of `main` that skipped a stage it needed (an approval timed out) |
| `check_ado_pipelines.py` | the Azure Pipelines YAML against the pinned schema; template references and parameters |

Scripts need bash 4.4 or newer and run from any directory (they `cd` to the repository root). Each
prints the commands it runs and stops at the first failure, except `lint.sh` and
`bundle-deploy-each.sh`, which report every failure at the end.

## Change detection

`ci/bundle-paths.yml` lists every bundle with the paths that trigger it (its folder, the shared
files and the code it builds or syncs) and where CD deploys it. A contract test keeps the registry
complete: a bundle missing from it, or a path it uses that its triggers miss, fails the tests. A new
data product pastes its `ci-paths.snippet` into the registry (the template generates it).

- Pull requests: the diff against the merge base with `main`.
- `main` (CD and Terraform): the diff since the commit of the pipeline's **last successful run**
  (`--since-last-success`). A failed run, a rejected or timed-out approval or a run that a newer one
  replaced therefore loses nothing: the next successful run covers it (on Azure DevOps, a timed-out
  approval skips its stage instead of failing it, so the last stage fails such a run). Without a
  successful run yet, when that commit is not in the clone, or when `main` was rewritten,
  everything is selected. If the CI API fails, the job fails rather than guess.
- A re-run of a run of `main` deploys, plans and applies nothing (GitHub "Re-run jobs" and "Re-run
  failed jobs", Azure DevOps "Retry stage" and "Rerun failed jobs"; `refuse_rerun_of_main` in
  `lib.sh`): it keeps its commit and change detection, so after a newer successful run it would
  deploy older code over newer. Start a new run of `main` instead: it covers the same changes.
  Runs of other branches (the shared-dev run, pull requests) can be re-run.
- A manual run can select everything (`all`): a redeploy or a Terraform drift correction.
- A renamed or moved file counts for its old and its new place (`git diff --no-renames`): a file
  moved from one bundle to another selects both.
- A Terraform layer that changed also re-plans the later layers of its environment that read its
  outputs (layer 10 → 20 and 30, layer 20 → 30).
- The registry refuses a bundle that deploys to prod but not to test: prod follows a successful
  test deployment, so such a bundle would never reach prod.

## Identities

Layer 00 (`infra/layers/00-bootstrap`) creates three service principals per environment and the
federated credentials CI signs in with; no secret is stored anywhere.

| SP | Used by | Rights |
|---|---|---|
| Terraform `<env>` | Terraform plan and apply of the environment (`_global` uses the prod one) | Azure roles on the environment's subscription; owner of its Unity Catalog objects |
| deploy `<env>` | bundle deployments; the integration suite (test) | Databricks only (no Azure role). Test and prod: sees names in the domain catalogs, plus reads of the domains with `ci_reads` (the integration suite). Dev: the engineer write privileges (layer 30 `deploy_access = "write"`) for the manual shared-dev run |
| run `<env>` | runs the deployed jobs and pipelines (bundle `run_as` in test and prod) | none in CI: it has no federated credential |

**GitHub**: the federated credentials trust GitHub environments, `environment:<env>` for the deploy
SP and `environment:infra-<env>` for the Terraform SP (layer 00 `ci.github`, immutable subjects by
default; infra/README.md "CI identities"). A job gets an identity only through its environment.

**Azure DevOps**: each environment has two service connections (workload identity federation):
`sc-<prefix>-tf-<env>` (scope: the environment's subscription) and `sc-<prefix>-deploy-<env>`
(scope: a management group, as the deploy SP has no Azure role). Azure DevOps generates their
issuer and subject; layer 00 takes them as input (`ci.azure_devops.federated_credentials`).

Credentials last about an hour. Long work is split so that each part signs in again: each
integration stage is its own login (`azure/login` before each step on GitHub, one `AzureCLI@2` task
per stage on Azure DevOps). On Azure DevOps, Terraform requests a fresh token whenever it needs one
(`tf_identity` in `lib.sh`); on GitHub, a Terraform apply must finish within the hour.

## GitHub Actions

The GitHub option needs **GitHub Enterprise Cloud**: on Free, Pro and Team, required reviewers
(and the administrator bypass setting) are available only in public repositories, and the
approvals of `prod`, `infra-test` and `infra-prod` need them in a private one. Restricting a runner
group to selected workflows is documented for Enterprise Cloud too. On another plan, use the Azure
DevOps option.

Repository settings. All of them are required: the workflows rely on them, and a workflow file
cannot enforce them.

| Setting | Value |
|---|---|
| Repository | private or internal |
| Environments | `dev` (no reviewers, any branch: the manual shared-dev run), `test` (deployment branches: `main`), `prod` (`main`, required reviewers), `infra-dev` (no branch rule: pull request plans), `infra-test` and `infra-prod` (`main`, required reviewers). On `prod`, `infra-test` and `infra-prod`: **Prevent self-reviews** on, **Allow administrators to bypass** off |
| Environment variables | `AZURE_CLIENT_ID`: that environment's deploy SP (`dev`, `test`, `prod`) or Terraform SP (`infra-*`), from layer 00's `service_principal_application_ids` |
| Repository variables | `AZURE_TENANT_ID`; `DEV_RUNNER_LABELS` and `RELEASE_RUNNER_LABELS`: the labels of the two self-hosted runner groups ("Runners") as JSON lists, e.g. `["self-hosted", "linux", "lakehouse-dev"]` and `["self-hosted", "linux", "lakehouse-release"]` |
| Runner groups | one per trust level, each limited to this repository; the release group also to the selected workflows `terraform.yml`, `cd-bundles.yml` and `bundle-bind.yml` at `refs/heads/main` |
| Branch protection of `main` | pull request required, **Require review from Code Owners**, **Dismiss stale pull request approvals when new commits are pushed**, **Require approval of the most recent reviewable push**, the `ci` checks and the `docs` build (`docs.yml`) required, **Do not allow bypassing the above settings**, no force pushes |
| Actions | workflow permissions read-only; allowed actions: the ones in `ALLOWED_ACTIONS` (`tests/contract/test_ci.py`), **Require actions to be pinned to a full-length commit SHA**; fork pull requests: **Require approval for all external contributors**, no write tokens or secrets for fork workflows |

Optional, only to publish the documentation site to GitHub Pages ("Documentation site"): the
repository variable `DOCS_PUBLISH` (`true`), Settings > Pages > Source "GitHub Actions", and a
deployment branch rule for `main` in the `github-pages` environment that GitHub creates.

Approvals: reviewers of `infra-test` and `infra-prod` approve twice per environment: the plan job
(the identity comes with the environment, so even planning needs it; its summary shows the plan),
then the apply job, which runs only when the plan has changes. `prod` approves the bundle
deployment after test and the integration suite. With **Prevent self-reviews**, whoever started
or pushed the run cannot approve it. A rejected approval, or one left for 30 days, fails the job
and the run, and the next run of `main` covers its changes.

Actions are pinned to a commit SHA, with the version as a comment; the contract tests accept only
the SHAs in `ALLOWED_ACTIONS`. Dependabot proposes action and `uv.lock` updates weekly; an action
update also updates `ALLOWED_ACTIONS` (SHA and version). The CLIs are not actions: change
`ci/versions.env`, run `ci/scripts/install-tools.sh --update-checksums` and review the new
checksums in `ci/tool-checksums.txt` like code (they are trusted from then on).

## Azure DevOps

Project settings. All of them are required: test and prod are planned without an approval
("Accepted risks"), which is safe only while nobody can change what a run of `main` executes
outside a reviewed pull request.

1. Create four pipelines from existing YAML: `.azuredevops/pipelines/ci.yml`, `cd-bundles.yml`,
   `terraform.yml`, `bundle-bind.yml`. Fill in `.azuredevops/templates/variables.yml` (`DEV_POOL`, `RELEASE_POOL`,
   `SERVICE_CONNECTION_PREFIX`). Restrict "Edit build pipeline", "Delete build pipeline" and "Edit
   queue build configuration" (pipeline security) to the platform administrators, and define no
   pipeline variables in the UI: a variable such as `BASH_ENV` would run code in every step.
2. Service connections `sc-<prefix>-tf-<env>` and `sc-<prefix>-deploy-<env>` (infra/README.md "CI
   identities"). Test and prod connections get a **Branch control** check allowing only
   `refs/heads/main`, with **Verify branch protection** on and **Allow unknown status branch** off;
   dev ones none, like GitHub's `dev` and `infra-dev` (the manual shared-dev run takes any branch,
   pull request plans run from `refs/pull/*`). Grant each connection only to the pipelines that use
   it.
3. Agent pools `DEV_POOL` and `RELEASE_POOL` ("Runners"): the release pool gets the same Branch
   control check; grant each pool only to `cd-bundles`, `terraform` and `bundle-bind`.
4. Environments `dev`, `test`, `prod`, `infra-dev`, `infra-test`, `infra-prod`; **Approvals** on
   `prod`, `infra-test` and `infra-prod`, with approvers not allowed to approve their own runs.
5. Branch policy of `main`: required reviewers (per path: `.azuredevops/`, `ci/`, `infra/`,
   `bundles/_shared/`, `src/dataplatform/` and each product folder), **Reset all approval votes**
   when new changes are pushed, **Prohibit the most recent pusher from approving their own
   changes**, and **Build validation** with the `ci` and `terraform` pipelines: Azure Repos ignores
   the `pr:` triggers in YAML. Nobody holds "Bypass policies when pushing" or "Bypass policies when
   completing pull requests".
6. Pipeline settings (organization and project): **Limit variables that can be set at queue
   time**, **Limit job authorization scope to current project for non-release pipelines**, **Limit
   job authorization scope to referenced Azure DevOps repositories**, **Protect access to
   repositories in YAML pipelines**. For repositories on GitHub: **Build pull requests from forks**
   off (or at least "Require a team member's comment"), never secrets for fork builds.

Approvals: plan jobs need none (their identity comes from the service connection, whose branch
control keeps test and prod to `main`); each apply waits for its `infra-<env>` approval with the
plan in the run's summary (Extensions tab), and runs only when the plan has changes. The pull request plan appears the same way, not as a
comment (that would need the build service's "Contribute to pull requests").

Runs of `main` go one at a time (`trigger: batch`): a run waiting for the prod approval holds the
next one back, so approve or reject it. An approval that times out skips its stage instead of
failing it: the later environments do not run (each depends on the earlier ones having succeeded),
and the last stage (`incomplete`, `report-incomplete.sh`) fails the run so that the next run of
`main` picks the changes up again: start one (retrying the skipped stage is refused). Deployment jobs have no matrix: one job per environment
deploys its list of bundles and reports every failure at the end. Tools come from
`install-tools.sh`, not marketplace extensions; `tflint --init` downloads its rulesets from GitHub
without a token, which GitHub rate-limits per address. There is no Dependabot: update
`ci/versions.env` (then `install-tools.sh --update-checksums`) and `uv.lock` by hand or with
Renovate.

## Runners

Offline jobs (lint, tests, validation, change detection, offline Terraform checks) run on hosted
runners (`ubuntu-latest`). Jobs that reach a workspace or the Terraform state run on self-hosted
runners in the VNet, because both are private. They are split by trust level and never share a
runner:

| Runners | GitHub | Azure DevOps | Jobs |
|---|---|---|---|
| dev | `DEV_RUNNER_LABELS` | `DEV_POOL` | pull request plans, the dev apply, the shared-dev run (any branch): the dev identities |
| release | `RELEASE_RUNNER_LABELS` | `RELEASE_POOL` | test, prod and account-global, from `main` only |

Anyone who can push a branch runs code on the dev runners (a pull request plan runs the branch's
Terraform, the shared-dev run builds its bundles). Whatever such a job leaves on a runner (a tool
in a cache, a git hook, an Azure CLI login) would run with the next job's identity, so the release
runners never run a dev job, and every runner is:

- **ephemeral**: one job, then discarded (GitHub: just-in-time runners or Actions Runner
  Controller; Azure DevOps: Managed DevOps Pools, or a scale set agent pool that deletes each agent
  after use);
- under an OS user of its own;
- in a runner group or pool reachable only as above: on GitHub, the release group is limited to
  this repository and to `terraform.yml`, `cd-bundles.yml` and `bundle-bind.yml` at
  `refs/heads/main`; on Azure
  DevOps, the release pool has a Branch control check for `refs/heads/main`.

Fork pull requests never reach them: the workflows skip forks, and the settings (fork approval,
fork builds off) keep it so even when a fork edits the YAML. Within a job, the tools and the Azure
CLI login live in the job's temporary folder (`install-tools.sh`; `AZURE_CONFIG_DIR` on GitHub,
`AzureCLI@2`'s own folder on Azure DevOps), Azure DevOps cleans the workspace first (`workspace:
clean: all`), and the scripts delete saved Terraform plans when they exit (they hold state values).

Self-hosted runner requirements: Linux (x64 or arm64); bash 4.4+, git, curl, tar, python3 3.12+
(`install-tools.sh` unzips with it), Azure CLI; outbound HTTPS to the workspaces, the state
storage account, Microsoft Entra ID (`login.microsoftonline.com`), Azure Resource Manager
(`management.azure.com`), `github.com` and its release downloads (`objects.githubusercontent.com`,
`release-assets.githubusercontent.com`: the CLIs, tflint rulesets and, through setup-uv, Python
builds), `registry.terraform.io` and `releases.hashicorp.com` (Terraform and its providers), and
PyPI (`pypi.org`, `files.pythonhosted.org`).

Where the release group cannot be restricted to selected workflows (see "GitHub Actions"), any
workflow of the repository can ask for the release labels. Such a job gets no release identity
(the `test`, `prod`, `infra-test` and `infra-prod` environments allow only `main`), and an
ephemeral runner leaves nothing behind for the next job: ephemerality is then the control that
matters.

## Destructive deployments

A bundle deployment that deletes or recreates resources (a removed pipeline drops its tables) fails
instead of asking. Read the list in the failed run, then run CD manually with `allow_destructive`
(GitHub) or `allowDestructive` (Azure DevOps). Describe such changes in the pull request.

The flag is not bound to the list you read: it approves every deletion of that run, for every
bundle it deploys, in test and then in prod (every bundle with `all`). Run it from `main` right
after the failed run, with the same selection, and check the deploy log of each environment.

## Documentation site

`docs.sh` builds `mkdocs.yml` with `--strict` and every MkDocs check at `warn`: a link or anchor to
nothing, a page left out of the nav, or a repository link to a file that does not exist fails the
build (docs/hooks/repository.py). Both options run it on every pull request and commit on `main`,
offline, on hosted runners.

Publishing is optional and, by default, off:

- **GitHub Pages** (`docs.yml`, job `publish`): set the repository variable `DOCS_PUBLISH` to `true`
  and Settings > Pages > Source to "GitHub Actions". The job runs only on `main`, in GitHub's
  `github-pages` environment (add a branch rule for `main` there), with `pages: write` and
  `id-token: write` and no cloud identity. A Pages site of a private repository can be restricted to
  readers of the repository only on GitHub Enterprise Cloud (private publishing); on other plans it
  is public, so keep `DOCS_PUBLISH` unset for internal documentation.
- **Azure DevOps**: not automated. Alternatives: publish the built folder (`SITE_DIR`) to an Azure
  Static Web App with Entra ID sign-in, or to a storage account static website behind a private
  endpoint, from a release job like the deployments; or read the Markdown in Azure Repos.
- **Links to repository files** that are not pages show as code unless `extra.repository.file_url`
  in `mkdocs.yml` names the repository's file URL (examples in the file).

## Choose one option

Keep the option of your platform and delete the other:

- GitHub Actions only: delete `.azuredevops/`.
- Azure DevOps only: delete `.github/workflows/`, `.github/dependabot.yml` and `.github/CODEOWNERS`
  (use branch policies instead); keep `.github/pull_request_template.md` only if useful.

`lint.sh` and the contract tests check whichever option is present and skip the removed one, so
nothing else changes. Layer 00's `ci.platform` selects the matching federated credentials.

## Branching

Trunk-based: short-lived branches, pull requests to a protected `main`, every merge goes to test.
A release is the promotion of a `main` commit to prod (the prod approval); prod deploys only from
`main` (bundles: `git.branch` in `bundles/_shared/targets.yml`). A hotfix is a branch from `main`
and a pull request like any other, through the same pipelines.

## Developer tooling

| Tool | Use |
|---|---|
| `justfile` | `uv run just` lists the recipes: `setup`, `lint`, `test`, `validate <bundle> [target]`, `deploy <bundle> <profile>` (dev only), `new-product <domain> <profile>`, `tf-plan <layer> <env>`, `integration <stage> <profile> <schema prefix>`, `docs`, `docs-serve` |
| `.pre-commit-config.yaml` | git hooks (`just setup`): the same linters on the files of a commit, terraform fmt, tflint, checkov, gitleaks |
| `.devcontainer/` | Python, Java, Azure CLI and the CLIs at `ci/versions.env` versions, then `uv sync` and the hooks |

`ci/versions.env` pins every tool version; change a version there only (the contract tests check
the places that cannot read it). A change redeploys every bundle, like any shared file.

## Not automated

- Layer 00 (bootstrap): applied by a platform administrator (infra/README.md).
- Lakebridge (`migration/lakebridge`): `analyze`, `transpile` and `reconcile` are run by the
  migration team against the Synapse exports and sources (migration/lakebridge/README.md); the
  template has not executed them.
- The end-to-end reconciliation against Synapse (`migration/reconciliation`): deployed by CD like any
  bundle, run per wave when the migration team decides; the integration suite covers only the
  reference data. On the first wave, check the pushdown of `counts` and `aggregates` (`EXPLAIN`),
  `tinyint` values above 127 and `char(n)` padding (docs/migration/reconciliation.md).
- Publishing the documentation site from Azure DevOps ("Documentation site").

## Accepted risks

- Anyone who can push a branch can act as the dev identities. A pull request from this repository
  (not a fork) can change the pipeline YAML and run as the dev Terraform SP, which pull request
  plans need; the manual shared-dev run deploys any branch as the dev deploy SP, which can write to
  every dev domain catalog, `platform` included (layer 30 `deploy_access = "write"`). Dev data
  only: the dev runners and identities are separate from the release ones ("Runners"), and
  CODEOWNERS or required reviewers on `.github/` and `.azuredevops/` review YAML changes before
  they reach `main`. Alternative: limit `deploy_access` to the domains the shared-dev run serves.
- Azure DevOps plans test and prod without an approval, as their Terraform SPs; the approval comes
  before the apply. That holds only while `main` contains reviewed code and nobody changes a run
  outside the repository: the pipeline permissions, branch policy and queue-time settings
  ("Azure DevOps", steps 1, 5 and 6) are required. Alternative: an **Approvals** check on the
  `sc-<prefix>-tf-test` and `-prod` connections too, so each environment is approved twice, as on
  GitHub.
- The apply plans again after the approval and applies that plan, layer by layer, because layers
  20 and 30 read the outputs of the layers before them: a plan saved before layer 10 applied would
  be stale. Drift while the approval waited can therefore make the applied plan differ from the
  one the reviewers read, and Terraform has no deletion switch like `allowDestructive`. The apply
  log shows each plan; workspaces, Key Vaults and storage accounts refuse deletion
  (`prevent_destroy`).
- The tool checksums (`ci/tool-checksums.txt`) are trusted when they are written: they come from
  each release's published sums, and HashiCorp's signatures are not checked. Review a checksum
  change like code; after that, a replaced release asset is refused.
- `allow_destructive` / `allowDestructive` approves every deletion of its run, for every bundle it
  deploys, in test (no reviewer) and then in prod ("Destructive deployments").
- Local tooling (the devcontainer image and features, the gitleaks pre-commit hook) uses version
  tags, not digests or commits. It runs on developer machines, never in CI.
- A run waiting for the prod approval delays the next deployment to test (one run at a time).
- The documentation site's diagrams load Mermaid in the reader's browser from Material's CDN
  (`unpkg.com/mermaid@11`, a floating major version): readers' browsers fetch a third-party script.
  The page contents never leave the site. To keep a published site self-contained, put a pinned
  `mermaid.min.js` under `docs/` and list it in `extra_javascript`: Material uses an already loaded
  Mermaid instead of fetching one.

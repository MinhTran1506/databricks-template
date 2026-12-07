# CI/CD

Two CI options ship the same stages: GitHub Actions (`.github/workflows/`) and Azure DevOps
Pipelines (`.azuredevops/pipelines/`); a company keeps one and deletes the other. Their YAML only
wires runners, identities and approvals. Every step calls a script in `ci/scripts/`, the same
scripts the `justfile` runs on a laptop, so the two options behave alike and a failure can be
reproduced locally. This page is the summary; [ci/README.md](../../ci/README.md) has the
settings, the scripts and the accepted risks.

## Bundles: pull request to production

```mermaid
flowchart LR
  pr["Pull request to main"] --> checks["Lint, tests, validation of every bundle"]
  checks --> merge["Merge to main"]
  merge --> test["Deploy the changed bundles to test"]
  test --> needed{"Reference bundle changed?"}
  needed -->|"yes"| suite["Integration suite in test"]
  needed -->|"no"| approval
  suite --> approval{"prod approval"}
  approval --> prod["Deploy the changed bundles to prod"]
```

## Terraform: dev to the account-wide layer

```mermaid
flowchart LR
  prplan["Pull request: plan of the changed dev layers"] --> main["Merge to main"]
  main --> dev["dev: plan and apply"]
  dev --> testplan["test: plan"]
  testplan --> testok{"approval"}
  testok --> testapply["test: apply"]
  testapply --> prodplan["prod: plan"]
  prodplan --> prodok{"approval"}
  prodok --> prodapply["prod: apply"]
  prodapply --> global["global, layer 15: plan, approval, apply"]
```

## Stages

| Stage | Runs on | What it does |
|---|---|---|
| CI | every pull request to `main` and every commit on `main`, hosted runners | linters (`lint.sh`), unit, contract and data-quality tests, the Delta tests, `bundle validate --strict` of every bundle and target against a fake workspace, offline Terraform checks when Terraform changed |
| Docs | the same events, hosted runners | the strict build of this site (`docs.sh`); on GitHub, optionally published to Pages from `main` |
| Terraform pull request | pull requests that touch a dev layer, dev runner | plan of the changed dev layers as the dev Terraform SP, shown on the pull request (GitHub: a comment; Azure DevOps: the run summary) |
| Terraform | merge to `main`; dev runner for the dev apply, release runners for test, prod and global | the changed layers, environment by environment: dev, test, prod, then the account-wide layer 15, each apply after its approval (dev has none) |
| Test | merge to `main`, release runner | the changed bundles to test as the test deploy SP; the integration suite when `bundles/reference` or what it uses changed |
| Prod | after test, release runner | the same bundles to prod as the prod deploy SP, after the prod approval |
| Dev (optional) | manual run from any branch, dev runner | the bundles changed since `main` to shared dev, as the dev deploy SP |
| Bind (manual) | manual run from `main`, release runner | binds one bundle resource to an existing job or pipeline in test or prod (resource ID `unbind` releases it) as that environment's deploy SP, then prints the plan of the next deployment: how an existing object is adopted ([adopt an existing job](../how-to/adopt-existing-job.md)) |

Engineers deploy their own work to the dev target themselves
(`uv run just deploy <bundle> <profile>`); CI deploys test and prod from `main` only, and a
release is the promotion of a `main` commit through the prod approval (trunk-based branching,
[ci/README.md](../../ci/README.md#branching)).

## Change detection

A run deploys or plans only what its changes touch:

- **The bundle registry** [ci/bundle-paths.yml](../../ci/bundle-paths.yml) lists every bundle with
  the paths that trigger it (its folder, the shared files, the code it syncs or builds) and the
  environments CD deploys it to. A contract test fails when a bundle is missing or a path it uses
  is not among its triggers; a new product pastes the `ci-paths.snippet` the template generates.
  Changing a global path (tool versions, the deploy scripts, the conformance rules) selects every
  bundle.
- **Terraform layers** are selected by what changed
  ([changed_layers.py](../../ci/scripts/changed_layers.py)): a module selects every layer of every
  environment, a layer folder that layer everywhere, a layer's tfvars that layer in one
  environment, `common.tfvars` or `backend.hcl` the whole environment.
  A selected layer also re-plans the later layers of its environment that read its outputs (layer
  10 selects 20 and 30, layer 20 selects 30). Layer 00 is never planned: a platform administrator
  applies it.
- **The base of the diff** is the merge base with `main` on a pull request, and on `main` the
  commit of the pipeline's last successful run (`changes.sh --since-last-success`), so a failed
  run, a rejected approval or a replaced run loses nothing: the next successful run covers it.
- **A re-run of a run of `main`** deploys and applies nothing (`refuse_rerun_of_main` in
  `ci/scripts/lib.sh`): it would deploy older code over newer. Start a new run instead.

Details, including renames and the manual `all` selection, are in
[ci/README.md](../../ci/README.md#change-detection).

## Approvals

| Environment | Bundles | Terraform |
|---|---|---|
| dev | no approval; the manual shared-dev run takes any branch | applied on merge without approval; pull request plans use it |
| test | no approval, `main` only (design §8.4 deploys on merge) | approval before the apply, `main` only |
| prod | approval after test and the integration suite, `main` only | approval before the apply, `main` only; the account-wide layer runs after it as prod |

On GitHub the identity comes with the environment, so reviewers of `infra-test` and `infra-prod`
approve twice: the plan job, then the apply job, which runs only when the plan has changes. On
Azure DevOps plans need no approval (the service connection's branch control keeps test and prod
to `main`) and each apply waits for one. Self-approval is off on `prod`, `infra-test` and
`infra-prod`. A deployment that would delete or recreate resources fails instead of asking; an
operator re-runs CD with `allow_destructive` (GitHub) or `allowDestructive` (Azure DevOps) after
reading the list ([ci/README.md](../../ci/README.md#destructive-deployments)).

## Identities and runners

| Identity | Signs in through | Used for |
|---|---|---|
| deploy SP of each environment | GitHub environment `<env>` or the Azure DevOps service connection `sc-<prefix>-deploy-<env>` | bundle deployments and binds, the integration suite (test) |
| Terraform SP of each environment | GitHub environment `infra-<env>` or `sc-<prefix>-tf-<env>` | Terraform plans and applies (the prod one also runs layer 15) |
| run SP of each environment | nothing: no federated credential | runs the deployed jobs and pipelines in test and prod |

All CI sign-ins are workload identity federation with Microsoft Entra ID, created by layer 00: no
secret, token or personal access token is stored anywhere. Jobs that reach a workspace or the
Terraform state run on self-hosted runners in the VNet, because both are private, in two groups
that never share a runner: **dev** (pull request plans, the dev apply, the shared-dev run) and
**release** (test, prod, global and the bind, from `main` only), each runner ephemeral
([Networking](networking.md#ci-runners-and-where-terraform-can-run),
[ci/README.md](../../ci/README.md#runners)).

## Choosing GitHub or Azure DevOps

Both options are complete; keep the one of your Git platform and delete the other folder
([ci/README.md](../../ci/README.md#choose-one-option)). The GitHub option needs GitHub Enterprise
Cloud: required reviewers in private repositories are not available on the Free, Pro and Team
plans. Either option needs its repository or project settings applied by hand before the first
run: [GitHub Actions](../../ci/README.md#github-actions) and
[Azure DevOps](../../ci/README.md#azure-devops).

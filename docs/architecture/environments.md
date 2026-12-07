# Environments

Three environments, each a workspace of its own with its own Azure subscription, VNet, storage and
service principals: `dev` to build, `test` to integrate (and to run old and new side by side
during the migration), `prod` to serve. They share the region's Unity Catalog metastore. Catalog
names carry the environment and every catalog is bound to its environment's workspace, so a prod
catalog cannot be used from dev even by someone who holds a grant on it.

```mermaid
flowchart TB
  subgraph account["Databricks account, one region"]
    ms[("Unity Catalog metastore")]
  end
  dev["dev workspace: dev_* catalogs"] --> ms
  test["test workspace: test_* catalogs"] --> ms
  prod["prod workspace: prod_* catalogs"] --> ms
  eng["Engineers, OAuth"] -->|"dev target"| dev
  ci["CI, deploy SP of each environment"] -->|"merge to main"| test
  ci -->|"after the prod approval"| prod
```

## At a glance

| | dev | test | prod |
|---|---|---|---|
| Purpose | development, one copy per engineer | integration tests, UAT, migration parallel run | production |
| Terraform values | `infra/envs/dev/` | `infra/envs/test/` | `infra/envs/prod/` |
| Bundle target and mode | `dev`, development (the default target) | `test`, production | `prod`, production |
| Who deploys bundles | each engineer; optionally the manual shared-dev run (dev deploy SP) | CI from `main`, test deploy SP | CI from `main` after the approval, prod deploy SP |
| Jobs and pipelines run as | whoever deployed them | the test run SP | the prod run SP |
| Schedules, triggers, alerts | paused | paused: CI starts the runs | active |
| Engineers on their domain catalogs | write, including `CREATE SCHEMA` | read | read |
| Reference domain (`<env>_reference`) | yes | yes | no |
| Usage policies (`usage_policies.enabled`) | on | on | off |

`test` is also the UAT environment (design §3). The usage policies are a [PUBLIC PREVIEW]
feature, so they stay off in prod until they are generally available (design §11, decision 21;
`infra/envs/*/20-databricks-account.tfvars`).

## One metastore per region

- Azure creates one metastore per region with the first workspace. Layer 20 looks it up
  (`metastore.metastore_id = null`) and attaches each workspace; `manage_assignment = true` is
  only for accounts without automatic assignment. Layer 15 can create a metastore as code
  (`metastores`), in the global state, so destroying an environment can never destroy it.
- Environments are isolated by catalogs, not by metastores: `<env>_<domain>` names, catalogs in
  `ISOLATED` mode bound to their own workspace, and one storage credential per environment whose
  managed identity has roles on that environment's storage accounts only
  ([Unity Catalog](unity-catalog.md)).
- Metastore-wide objects, the system schemas and governed tags, are managed from prod only
  (`manage_shared_objects = true` in its layer 30 values), so several states never fight over
  them.
- A second region is a second set of environments with its own metastore (`location` in
  `common.tfvars`); sharing across regions would go through Delta Sharing, which the template does
  not build.

## Bundle targets

Every bundle includes the same targets from
[bundles/_shared/targets.yml](../../bundles/_shared/targets.yml); the hosts and service principal
IDs come from the layer 30 output `bundle_settings` of each environment.

| Target | Mode | Deployed to | Runs as | Presets and settings |
|---|---|---|---|---|
| `dev` (default) | development | the deployer's `~/.bundle/<bundle>/dev` | the deployer | names prefixed `[dev <user>]`, schedules and triggers paused, pipelines in development mode, a unique wheel version per deploy (`artifacts_dynamic_version`), alerts paused (`alert_pause_status`) |
| `test` | production | `/Workspace/Users/<deploy SP>/.bundle/<bundle>/test` | the run SP | `trigger_pause_status: PAUSED`, `sync_mode: overwrite` |
| `prod` | production | `/Workspace/Users/<deploy SP>/.bundle/<bundle>/prod` | the run SP | `trigger_pause_status: UNPAUSED`, `git.branch: main` (deploys from `main` only) |

All three set the mandatory tags (`presets.tags`: cost center, domain, product, owner,
environment, data classification), which the conformance check requires. Production mode checks
that `run_as` is set and the root path is not shared; `bundle validate --strict`, which CI runs,
turns its warnings into errors. [bundles/README.md](../../bundles/README.md#targets-and-identities)
has the permissions per target.

## Identities

Layer 00 creates three Microsoft Entra service principals per environment (or the identity team
does, with `create_identities = false`), named by the naming module, and the federated credentials
CI signs in with: no client secret exists anywhere.

| Identity | Name | Used by | Azure | Databricks |
|---|---|---|---|---|
| Terraform SP | `sp-<prefix>-tf-<env>` | Terraform layers 10, 20 and 30 of its environment; the prod one also layer 15 | Contributor and a constrained Role Based Access Control Administrator on the environment's subscription; Storage Blob Data Contributor on its own state container | account admin (a manual step, [infra/README.md](../../infra/README.md#isolation-trade-off-account-admin)), workspace admin (layer 20), member of `grp-dbx-uc-owners-<env>`, which owns the environment's Unity Catalog objects |
| deploy SP | `sp-<prefix>-deploy-<env>` | bundle deployments from CI; the integration suite in test | none | workspace user; may run jobs as the run SP; on the domain catalogs `USE_CATALOG`, `USE_SCHEMA`, `BROWSE` only (plus reads where `ci_reads` is set; in dev, the engineers' write privileges for the shared-dev run) |
| run SP | `sp-<prefix>-run-<env>` | `run_as` of every job and pipeline in test and prod | none | workspace user; reads and writes the domain catalogs; reads the secret scope; uses the SQL warehouses and job cluster policies. No federated credential: nothing in CI can sign in as it |
| engineers | Entra groups, synced by automatic identity management | dev deployments, reading test and prod | as granted | groups assigned to the workspace in layer 20 (`workspace_groups`), catalog grants in layer 30 |

CI gets the deploy and Terraform SPs only through its environments: GitHub environments `<env>`
and `infra-<env>`, or the Azure DevOps service connections `sc-<prefix>-deploy-<env>` and
`sc-<prefix>-tf-<env>` ([infra/README.md](../../infra/README.md#ci-identities),
[ci/README.md](../../ci/README.md#identities)). [Access model](../governance/access-model.md)
covers the groups and grants.

## Personal and shared dev

| | Personal dev (default) | Shared dev (optional) |
|---|---|---|
| How | `uv run just deploy <bundle> <profile>` from a laptop or devcontainer | a manual run of the CD pipeline with `environment: dev`, from any branch |
| Identity | the engineer (OAuth U2M) | the dev deploy SP, on the dev runners |
| What it deploys | the bundle you name | the bundles changed since `main` |
| Where it writes | personal schemas `dev_<user>_<product>_<layer>`, created by the deploy | the deploy SP's own personal schemas |
| Needs | membership of the domain's engineers group | layer 30 `deploy_access = "write"` (dev only: refused elsewhere) |

Both deploy in development mode, so teammates' copies never collide; colleagues get `CAN_VIEW`
only, because a dev job runs as the engineer who deployed it. The landing volumes are not
personal: everyone in dev reads the same landing data. The shared-dev run means anyone who can
push a branch can act as the dev identities, an accepted risk limited to dev data
([ci/README.md](../../ci/README.md#accepted-risks)).

## Adding an environment

A `uat` (or a second dev) is data, not code, on the Terraform side: a folder `infra/envs/<env>/`
with `common.tfvars`, `backend.hcl` and the three layer tfvars, an entry in layer 00's
`environments` (its subscription, state container and service principals), then layers 10, 20
and 30 in order, and a target in `bundles/_shared/targets.yml` with its permissions. CI knows dev,
test and prod by name (the jobs and stages of the pipelines, the deploy targets of
`ci/scripts/changed_bundles.py`), so an environment that CI deploys also needs its jobs and its CI
environments. [Add an environment](../how-to/add-environment.md) has the steps.

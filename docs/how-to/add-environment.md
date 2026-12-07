# Add an environment

Use this guide when the platform needs a fourth environment with its own workspace, data and
identities, for example a `uat` that business testers use without integration tests resetting
their data. The example throughout is `uat`.

Recommended first: keep `test` as the UAT environment (design §3, and
[environments](../architecture/environments.md)). A new environment is a workspace, a VNet, storage
accounts, three service principals and its own CI stages and approvals to run and pay for. Add one
when UAT must be isolated from the integration suite (`bundles/reference` deploys to test and its
reset job clears the reference data), or when an audit asks for a separate pre-production.

On the Terraform side an environment is data: a folder `infra/envs/<env>/` and the layer 00
entries. CI, the bundle tests and the change detection know `dev`, `test` and `prod` by name, so an
environment also needs the code changes of steps 9 to 11: CI refuses an environment folder it
does not know.

## Prerequisites

- An environment code: 2 to 6 lowercase letters and digits, starting with a letter
  (`^[a-z][a-z0-9]{1,5}$`). It becomes part of every name (`uat_sales`, `uat-etl`, `tfstate-uat`).
- An Azure subscription for the environment, not the state subscription (layer 00 refuses that).
- People with the one-time rights of [infra/README.md](../../infra/README.md#prerequisites):
  Owner on the subscriptions, Entra ID app registration rights, Databricks account admin.
- A network range that overlaps no other environment, peered to the hub, and a runner or jump host
  that reaches the new VNet ([network reachability](../../infra/README.md#network-reachability)).
- A pull request branch: every change below is a file in the repository, except the steps marked
  "by hand".

## Steps

1. **Identities and state (layer 00, by hand).** In `infra/envs/_global/bootstrap.tfvars` (your
   copy of [bootstrap.tfvars.example](../../infra/envs/_global/bootstrap.tfvars.example)), add the
   environment to `environments`:

    ```hcl
    environments = {
      dev  = { subscription_id = "<<FILL_ME>>" }
      test = { subscription_id = "<<FILL_ME>>" }
      uat  = { subscription_id = "<<FILL_ME>>" }
      prod = { subscription_id = "<<FILL_ME>>" }
    }
    ```

    A platform administrator applies layer 00 and reads the outputs:

    ```bash
    terraform -chdir=infra/layers/00-bootstrap init -backend-config=../../envs/_global/bootstrap.backend.hcl
    terraform -chdir=infra/layers/00-bootstrap apply -var-file=../../envs/_global/bootstrap.tfvars
    terraform -chdir=infra/layers/00-bootstrap output
    ```

    It creates the state container `tfstate-uat`, the Terraform, deploy and run service principals
    of `uat` and their federated credentials. GitHub: the subjects trust the GitHub environments
    `uat` (deploy) and `infra-uat` (Terraform). Azure DevOps: apply once, create the service
    connections `sc-<prefix>-tf-uat` and `sc-<prefix>-deploy-uat` as drafts, copy their issuer and
    subject into `ci.azure_devops.federated_credentials` under `"uat/terraform"` and
    `"uat/deploy"`, and apply again ([CI identities](../../infra/README.md#ci-identities)).

1. **Let the new Terraform service principal assign governed tags (a pull request of its own).**
   Layer 30 of `uat` tags its catalogs with the governed tags (`domain`, `data_classification`),
   and only the tags' assigners may set them
   ([governed tags](../governance/tagging-classification.md#governed-tags)). In
   [`infra/envs/prod/30-databricks-workspace.tfvars`](../../infra/envs/prod/30-databricks-workspace.tfvars),
   add the `uat` Terraform service principal to `governed_tag_assigners`, like dev's and test's,
   with its application ID from the layer 00 output
   `service_principal_application_ids.uat.terraform`:

    ```hcl
    governed_tag_assigners = [
      "servicePrincipals/<<FILL_ME>>", # dev Terraform SP application ID
      "servicePrincipals/<<FILL_ME>>", # test Terraform SP application ID
      "servicePrincipals/<<FILL_ME>>", # uat Terraform SP application ID
    ]
    ```

    Regenerate the configuration reference when the file gains a `<<FILL_ME>>` (step 12). Merge
    the change and let CI apply it through prod before step 7 applies layer 30 of `uat`.

1. **Rights outside Terraform (by hand).** Create the Entra ID group `grp-dbx-uc-owners-uat` with
   the `uat` Terraform service principal (and break-glass admins) as its only members. Make that
   service principal a Databricks account admin (account console, User management, Service
   principals, Roles).

1. **The environment folder.** Copy `infra/envs/test/` to `infra/envs/uat/` and change, in each
   file ([configuration reference](../reference/configuration.md) explains every variable):

    | File | Change |
    |---|---|
    | `common.tfvars` | `environment = "uat"`, `subscription_id`, `state_backend` from the layer 00 output `state_backend` (`container_name = "tfstate-uat"`) |
    | `backend.hcl` | the same storage account, `container_name = "tfstate-uat"` |
    | `10-azure-foundation.tfvars` | `network` (the new, non-overlapping ranges), `key_vault.secret_admin_object_ids`, `terraform_principal_object_id` (layer 00 output `service_principal_object_ids.uat.terraform`) |
    | `20-databricks-account.tfvars` | `service_principal_application_ids` (layer 00 output for `uat`), `workspace_groups` (`grp-dbx-uc-owners-uat` instead of the test group), `workspace.create_browser_authentication_endpoint = false` (one environment hosts it), `usage_policies` named `uat-<domain>` ([PUBLIC PREVIEW]) |
    | `30-databricks-workspace.tfvars` | `groups.uc_owner = "grp-dbx-uc-owners-uat"`, `domains` (the domains UAT serves; leave out `reference` unless the integration suite runs there), `sql_warehouses` renamed `uat-etl` and `uat-adhoc` (bundles look up `<env>-etl`), connection and foreign catalog keys with the `uat_` prefix, `manage_shared_objects = false` |

    Keep `engineer_access = "read"` and no `deploy_access`, as in test: in a shared environment the
    run service principal writes, people read. Then list what is left:
    `grep -rn "<<FILL_ME>>" infra/envs/uat`.

1. **Apply layers 10 and 20 (by hand, first time).** From the platform network, signed in with
   `az login` as a platform administrator, plan and apply layer by layer:

    ```bash
    uv run just tf-plan 10-azure-foundation uat
    bash ci/scripts/tf-apply.sh uat 10-azure-foundation
    uv run just tf-plan 20-databricks-account uat
    bash ci/scripts/tf-apply.sh uat 20-databricks-account
    ```

    The plans are also written to `.cache/terraform/uat/<layer>.txt`.

    !!! warning "tf-apply.sh does not ask"
        [tf-apply.sh](../../ci/scripts/tf-apply.sh) plans the layer again and applies that new
        plan at once, without a prompt: it is the script CI runs after an approval. Read the
        `tf-plan` output first and run the apply right after it, with nothing changed in between;
        the plan it applied replaces `.cache/terraform/uat/<layer>.txt`.

1. **Manual steps after layer 20.** Approve the serverless private endpoints
   (`terraform output ncc_pending_approvals` in layer 20), keep the egress policy in `DRY_RUN`
   until `system.access.outbound_network` shows no needed destination denied, and check the Key
   Vault-backed secret scope on the first layer 30 apply
   ([manual steps](../../infra/README.md#4-manual-steps-after-layer-20-cannot-be-automated-safely)).

1. **Apply layer 30.**

    ```bash
    uv run just tf-plan 30-databricks-workspace uat
    bash ci/scripts/tf-apply.sh uat 30-databricks-workspace
    terraform -chdir=infra/layers/30-databricks-workspace output bundle_settings
    ```

1. **The bundle target.** In [bundles/_shared/targets.yml](../../bundles/_shared/targets.yml) add a
   `uat` target, a copy of `test`: `mode: production`, the same `root_path`, `sync_mode`,
   `run_as` and `presets.trigger_pause_status: PAUSED` (or `UNPAUSED` if UAT runs on schedules),
   `workspace.host` and the `run_as_service_principal` and `deploy_service_principal` variables
   from `bundle_settings` ([values to fill in](../../bundles/README.md#values-to-fill-in)). In
   [bundles/_shared/permissions.yml](../../bundles/_shared/permissions.yml) add a `uat` block like
   test's (engineers `CAN_RUN`) or prod's (engineers `CAN_VIEW`).

1. **Bundle tests and conformance.** Add `uat` to `TARGETS` in
   [tests/bundles/bundle_support.py](../../tests/bundles/bundle_support.py) (so
   `uv run just validate <bundle> uat` exists), to the environment tuple of `WAREHOUSES` in
   [tests/bundles/fake_workspace.py](../../tests/bundles/fake_workspace.py) (the fake workspace
   then has `uat-etl` and `uat-adhoc`, which the bundles look up; without them every offline
   validation fails) and to `SHARED_TARGETS` in
   [check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py) (a run-as service
   principal is required there).

1. **Change detection.** So that CD can deploy bundles and apply Terraform in `uat`:

    - [changed_bundles.py](../../ci/scripts/changed_bundles.py): `DEPLOY_TARGETS` (its message
      "deploy may only name test and prod" and the rule that prod needs test follow it);
    - [changes.sh](../../ci/scripts/changes.sh): an output `uat` (`output uat bundles --target uat`);
    - [changed_layers.py](../../ci/scripts/changed_layers.py): `_KNOWN_ORDER = ("dev", "test", "uat", "prod")`,
      the promotion order. Until it lists `uat`, the change detection of every CI run stops at
      the folder with
      `error: infra/envs/uat: not a CI environment; add it to _KNOWN_ORDER in ci/scripts/changed_layers.py and to the workflows (docs/how-to/add-environment.md)`
      ([troubleshooting](../troubleshooting.md#change-detection-refuses-an-environment-folder));
    - [ci/bundle-paths.yml](../../ci/bundle-paths.yml): `deploy: [test, uat, prod]` for each
      bundle that UAT receives;
    - the tests that name the environments: `BUNDLE_ENVIRONMENTS`, `TERRAFORM_ENVIRONMENTS` and
      the order tests in [test_ci.py](../../tests/contract/test_ci.py), `test_deploy_environments`,
      and [test_changed_layers.py](../../tests/unit/test_changed_layers.py).

1. **CI stages and environments.** Use the option you kept ([CI/CD](../../ci/README.md)):

    | | GitHub Actions | Azure DevOps |
    |---|---|---|
    | Identities | environments `uat` and `infra-uat`, each with `AZURE_CLIENT_ID` (deploy SP, Terraform SP) and required reviewers; deployment branch `main` | service connections `sc-<prefix>-tf-uat` (scope: the subscription) and `sc-<prefix>-deploy-uat` (scope: a management group); environments `uat` and `infra-uat` with approvals |
    | Terraform | jobs `plan-uat` and `uat` in `.github/workflows/terraform.yml`, between `test` and `plan-prod` | stages in `.azuredevops/pipelines/terraform.yml`; `uat` in the `values` lists of `.azuredevops/templates/job-tf-plan.yml` and `job-tf-apply.yml` |
    | Bundles | a `deploy-uat` job in `.github/workflows/cd-bundles.yml` before `deploy-prod` | a stage in `.azuredevops/pipelines/cd-bundles.yml`; `uat` in the `values` of `.azuredevops/templates/job-bundle-deploy.yml` |

    Until these jobs exist, CI plans and applies nothing for `uat`: the change detection lists the
    environment, but no job runs it. To adopt existing jobs in `uat` ([adopt an existing
    job](adopt-existing-job.md)), also add `uat` to the `target` options and jobs of `bundle-bind`
    and to the targets [bundle-bind.sh](../../ci/scripts/bundle-bind.sh) accepts.

1. **Configuration reference.** The new folder `infra/envs/uat/`, its `<<FILL_ME>>` placeholders
   and the new bundle target are on the
   [configuration reference](../reference/configuration.md): regenerate it, then lint, before
   you open the pull request:

    ```bash
    uv run --frozen python ci/scripts/config_reference.py --write
    uv run just lint
    ```

## Verify

- Each `uv run just tf-plan <layer> uat` after its apply reports no changes.
- `terraform -chdir=infra/layers/30-databricks-workspace output bundle_settings` lists
  `uat-etl` in `warehouse_names` and the `uat_<domain>` catalogs.
- A bundle validates for the new target: `uv run just validate bundles/sales/orders uat`.
- The tests pass with the new names: `uv run just test`, then
  `uv run --frozen pytest tests/contract/test_ci.py tests/unit/test_changed_layers.py -q`.
- The change detection sees the environment:
  `uv run python ci/scripts/changed_layers.py --all --format lines` lists the `uat` layers
  between test and prod, and `uv run python ci/scripts/changed_bundles.py --all --target uat`
  lists the bundles registered for it.
- After the merge, the first CD run of `main` deploys to `uat` and stops at its approval.

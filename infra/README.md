# Infrastructure (Terraform)

Terraform builds the **platform**: Azure networking and storage, the Databricks workspace, identities,
Unity Catalog containers (catalogs, schemas, volumes, external locations), grants, compute guardrails
and security settings. **Data products** (jobs, pipelines, dashboards, tables) are deployed by
Declarative Automation Bundles in `bundles/`, not here.

```
infra/
├── modules/                 reusable building blocks (no provider config, no backend)
│   ├── naming/              resource names for every layer (CAF-style)
│   ├── azure/               network, private-dns, private-endpoint, storage-adls, key-vault,
│   │                        access-connector, log-analytics, databricks-workspace
│   ├── account/             identities, metastore, serverless-network, usage-policies
│   └── workspace/           uc-storage, uc-domain, uc-connections, cluster-policies, sql-warehouses,
│                            secret-scopes, workspace-settings, system-schemas, governed-tags
├── layers/                  root modules, applied in order, one state file each
│   ├── 00-bootstrap/        state storage + CI identities (once per company)
│   ├── 10-azure-foundation/ resource group, VNet, private DNS, ADLS, Key Vault, access connector, logs
│   ├── 15-account-global/   account-wide singletons (optional metastores)
│   ├── 20-databricks-account/ workspace, metastore attachment, SPs/groups, serverless network, usage policies
│   └── 30-databricks-workspace/ UC storage/catalogs/grants, connections, secrets, policies, warehouses, settings
└── envs/                    values only (no logic): _global/, dev/, test/, prod/
```

## Why layers

| Layer | Changes how often | Blast radius | Runs as |
|---|---|---|---|
| 00 | once | state + CI identities | platform admin (interactive) |
| 10 | rarely | network/storage of one env | env Terraform SP |
| 15 | rarely | whole account | prod Terraform SP (account admin) |
| 20 | rarely | workspace + account config of one env | env Terraform SP (account admin) |
| 30 | often (new domain, grant, warehouse) | UC objects of one env | env Terraform SP |

Separate states keep `plan` fast and make it impossible for a grant change (layer 30) to touch the
VNet (layer 10). Layers read the outputs of lower layers with `terraform_remote_state`.

## Prerequisites

| Tool | Version | Why |
|---|---|---|
| Terraform | `>= 1.11, < 2.0` | write-only arguments and ephemeral resources keep connection secrets out of state |
| Azure CLI | current | local authentication (`az login`) |
| TFLint + azurerm ruleset | see `.tflint.hcl` | linting (CI and pre-commit) |
| Checkov | current | security scanning (CI and pre-commit) |

Accounts and rights needed **once** (by people, not pipelines):

1. **Azure**: Owner on the state subscription and every environment subscription (layer 00 assigns roles).
   The state subscription must be separate from the environment subscriptions (enforced by a validation).
2. **Microsoft Entra ID**: Application Developer, to create the app registrations (layer 00), or ask the
   identity team to create them and set `create_identities = false`.
3. **Databricks account admin**: add each environment's Terraform SP as an **account admin**
   (account console → User management → Service principals → Roles). Layers 15/20 manage
   account-level objects; layer 30 sets `restrict_workspace_admins_setting`, which needs it.
   See "Isolation trade-off" below.
4. **Metastore admin** (only for the environment with `manage_shared_objects = true`, normally prod):
   Azure's auto-created metastores have no admin. Assign a group containing the prod Terraform SP as
   metastore admin (account console → Catalog → the metastore → Metastore admin), so it can grant
   access to system tables.
5. **Automatic identity management** enabled for the account, so Entra groups and SPs are usable by name.
6. **One UC owner group per environment** (`grp-dbx-uc-owners-<env>`) whose only members are that
   environment's Terraform SP and break-glass admins. Layer 30 hands ownership of the environment's UC
   objects to it and must keep managing them; a shared group would make the dev SP an owner of prod
   objects (layer 30 warns if the name does not contain the environment code).

### Network reachability

The template builds private endpoints for everything, so **Terraform must run from a network that
reaches them**:

| Layer | Must reach | Why |
|---|---|---|
| 00 | state storage account | firewall default Deny: add your IP / runner subnet to `state_storage.allowed_ip_ranges` / `allowed_subnet_ids` (also needed for the state migration) |
| 10, 20 | Azure Resource Manager, state storage | management plane is public; state storage is firewalled |
| 30 | the workspace (`public_network_access_enabled = false`) and the Key Vault data plane | layer 30 calls workspace APIs and reads connection secrets ephemerally |

Use **self-hosted runners / agents in a VNet peered to the environment VNets** (with the privatelink DNS
zones linked), or a jump host there for manual runs. Microsoft-hosted runners and laptops outside the
corporate network cannot run layer 30.

### Isolation trade-off: account admin

Every environment's Terraform SP is a Databricks **account admin**, because workspace assignment, NCC,
network policies and service principals are account-level APIs. An account admin can, in principle,
change any environment's account-level objects; Azure resources and state stay isolated per
environment (subscription RBAC, one state container each). Mitigations: protect the CI environments of
all three Terraform SPs with required reviewers, and review the account audit log
([PUBLIC PREVIEW] `system.access.audit`, `service_name = 'accounts'`). Stricter alternative: run layers 15/20 for all
environments under one account-admin identity with prod-grade approvals, and give the per-environment
SPs only workspace admin (move `restrict_workspace_admins` to that identity's runs).

## First-time setup

All commands run from the repository root. Replace `<env>` with `dev`, `test` or `prod`.

### 1. Bootstrap (layer 00, once)

```bash
cp infra/envs/_global/bootstrap.tfvars.example infra/envs/_global/bootstrap.tfvars   # then fill in
terraform -chdir=infra/layers/00-bootstrap init
terraform -chdir=infra/layers/00-bootstrap apply -var-file=../../envs/_global/bootstrap.tfvars
terraform -chdir=infra/layers/00-bootstrap output
```

Then move the bootstrap state into the storage account it created:

1. Fill `infra/envs/_global/bootstrap.backend.hcl` and every `infra/envs/*/backend.hcl` +
   `common.tfvars` `state_backend` from the `state_backend` output.
2. Uncomment `backend "azurerm" {}` in `infra/layers/00-bootstrap/versions.tf`.
3. Migrate:

```bash
terraform -chdir=infra/layers/00-bootstrap init -migrate-state -backend-config=../../envs/_global/bootstrap.backend.hcl
```

4. Copy `service_principal_application_ids` into each `20-databricks-account.tfvars` and the CI
   variables (Phase 6), and `service_principal_object_ids.<env>.terraform` into each
   `10-azure-foundation.tfvars` (`terraform_principal_object_id`). Add each Terraform SP to its
   `grp-dbx-uc-owners-<env>` group.

### CI identities

- **GitHub**: create the GitHub environments `<env>` (bundle deploys) and `infra-<env>` (Terraform) with
  required reviewers for test/prod. The federated credentials use GitHub's immutable subject
  (`repo:<org>@<owner_id>/<repo>@<repo_id>:environment:<env>`), the default for repositories created,
  renamed or transferred since 2026-07-15. Older repositories either opt in to immutable subjects in
  their OIDC settings (recommended) or use `subject_format = "name"`. Check the `federated_subjects`
  output against what your workflow presents.
- **Azure DevOps**: Azure DevOps generates the issuer (Microsoft Entra issuer; the old
  `vstoken.dev.azure.com` issuer retires on 2027-07-01) and the subject per service connection, so the
  bootstrap takes them as input:
  1. apply layer 00 with `federated_credentials = {}`;
  2. per environment create the service connections `sc-<prefix>-tf-<env>` and `sc-<prefix>-deploy-<env>`
     (Azure Resource Manager → App registration or Managed identity (manual) → Workload identity
     federation) with the app's client ID, and **Keep as draft**. Scope: `tf` connections the
     environment's subscription (the Terraform SP's roles are there); `deploy` connections a
     management group (for example the tenant root group), because the deploy SP has no Azure role
     and `AzureCLI@2` selects a subscription only when the connection names one;
  3. copy each connection's *Issuer* and *Subject identifier* into `ci.azure_devops.federated_credentials`
     (`"<env>/terraform"`, `"<env>/deploy"`) and apply again;
  4. finish and verify the service connections.

### 2. Fill in the environment values

Search for `<<FILL_ME>>` in `infra/envs/`. Every value is explained next to it and in
`docs/reference/configuration.md`.

```bash
grep -rn "<<FILL_ME>>" infra/envs
```

### 3. Apply the layers

```bash
# one environment, in order
ENV=dev
for LAYER in 10-azure-foundation 20-databricks-account 30-databricks-workspace; do
  terraform -chdir=infra/layers/$LAYER init -reconfigure \
    -backend-config=../../envs/$ENV/backend.hcl -backend-config="key=$ENV/$LAYER.tfstate"
  terraform -chdir=infra/layers/$LAYER plan -out=tfplan \
    -var-file=../../envs/$ENV/common.tfvars -var-file=../../envs/$ENV/$LAYER.tfvars
  terraform -chdir=infra/layers/$LAYER apply tfplan
done

# account-wide singletons: only metastores you declare (accounts without automatic enablement);
# with the default (none) it plans nothing. Declared metastores go before the first layer 20,
# which attaches them (layer 20 variable `metastore.metastore_id`).
terraform -chdir=infra/layers/15-account-global init -reconfigure \
  -backend-config=../../envs/_global/backend.hcl -backend-config="key=_global/15-account-global.tfstate"
terraform -chdir=infra/layers/15-account-global apply -var-file=../../envs/_global/15-account-global.tfvars
```

Order for a new company: (15, only with declared metastores) → dev 10/20/30 → test 10/20/30 → prod 10/20/30.
New workspaces start without legacy features (DBFS root and mounts, Hive metastore): the account
setting that controlled this is deprecated and locked on since 2026-10-08, and layer 30 closes them
per workspace (`disable_legacy_dbfs`, `disable_legacy_access`). Governed tags and
system-table grants appear once prod layer 30 is applied (`manage_shared_objects = true`); if your
account already has governed tags with the same keys (e.g. `data_classification`), import them first
with an `import` block (`to = module.governed_tags[0].databricks_tag_policy.this["<key>"]`, `id = "<key>"`).

Locally, authenticate with `az login` (and `az account set --subscription <id>`); both providers pick up
the Azure CLI session. In CI the pipelines use OIDC (`ARM_USE_OIDC=true`, no secrets), see Phase 6.

### 4. Manual steps after layer 20 (cannot be automated safely)

| Step | Why | How |
|---|---|---|
| Approve serverless private endpoints | Azure requires the storage owner to approve NCC endpoints | `terraform output ncc_pending_approvals` in layer 20, then approve in the portal (Storage account → Networking → Private endpoint connections) or with `az network private-endpoint-connection approve` |
| Confirm the egress policy | `serverless_network_policy` starts in `DRY_RUN` | query `system.access.outbound_network` ([PUBLIC PREVIEW]) for denied destinations, add them, then set `enforcement_mode = "ENFORCED"` |
| Check the browser-auth endpoint | one workspace per region and private DNS zone hosts the `browser_authentication` endpoint; deleting that workspace breaks SSO for the others | keep `create_browser_authentication_endpoint = true` in exactly one long-lived environment |
| Check the Key Vault-backed secret scope (first apply) | creating an `AZURE_KEYVAULT` scope needs an Entra token of an identity with Key Vault Contributor, Contributor or Owner on the vault; layer 00 gives the Terraform SP Contributor on the environment subscription, which covers it. Validate once in a sandbox: some tenants still reject service principals here | if layer 30 fails on `databricks_secret_scope`, a platform admin with Contributor on the vault creates the scope once (`databricks secrets create-scope --json @<scope-file> --profile <your-profile>`, the JSON as in [troubleshooting](../docs/troubleshooting.md): `scope` `keyvault`, `scope_backend_type` `AZURE_KEYVAULT`, `backend_azure_keyvault` with the vault's `resource_id` and `dns_name`) and you `import` it (`to = module.secret_scopes.databricks_secret_scope.this["keyvault"]`, `id = "keyvault"`) |

### 5. Values for the bundles

Layer 30 outputs everything `bundles/_shared/targets.yml` needs for its environment:

```bash
terraform -chdir=infra/layers/30-databricks-workspace output bundle_settings
```

`host` → `targets.<env>.workspace.host`, `run_as_service_principal` → `targets.<env>.variables.run_as_service_principal`,
`warehouse_names` must contain `<env>-etl` (bundles look the warehouse up by name), and `catalogs` lists the
`<env>_<domain>` catalogs products deploy into. Usage policy IDs for `budget_policy_id` come from layer 20
(`terraform output usage_policy_ids`).

## Day-2 changes

| I want to… | Change | Layer |
|---|---|---|
| add a domain / source system | `domains` map | 30 |
| give a group access to a catalog | `domains.<d>.extra_catalog_grants` (or `analysts_group`) | 30 |
| let the integration suite (deploy SP) read a dev/test catalog | `domains.<d>.ci_reads = true` (refused in prod) | 30 |
| add a federated source (SQL Server, Synapse…) | `connections` + secret in Key Vault | 30 |
| rotate a connection password | update Key Vault, then bump `secret_version` | 30 |
| add a SQL warehouse | `sql_warehouses` | 30 |
| allow serverless to reach a private source | `ncc_extra_private_endpoint_rules`, then approve | 20 |
| add a workspace group | `workspace_groups` | 20 |

## Tearing down an environment

The storage accounts, Key Vault, workspace and state storage carry `prevent_destroy = true`, so
`terraform destroy` stops before deleting data. To remove an environment deliberately (for example a
temporary test environment):

1. Export or move anything worth keeping. Key Vault keeps soft-deleted secrets for its retention
   period, and purge protection blocks re-creating the same vault name during that time.
2. Destroy layer 30. Catalogs, schemas and external locations use `force_destroy = false`, so this fails
   while they still contain tables or volumes: drop the data first (that is the point).
   `terraform -chdir=infra/layers/30-databricks-workspace destroy -var-file=... -var-file=...`.
3. Remove the `prevent_destroy` lines from the three modules in a short-lived branch (never on `main`),
   then destroy layers 20 and 10 in that order.
4. Delete the environment's state container only after every layer is gone.

## Design decisions (short)

- **One storage credential per environment**: the access connector's identity only has RBAC on that
  environment's storage, so dev cannot read prod data even with a wrong grant.
- **Catalogs are `ISOLATED` and bound to their workspace**: a prod catalog is unusable from the dev workspace.
- **Grants are authoritative (`databricks_grants`)**: ad-hoc `GRANT`s are reverted on the next apply.
  Product-level grants (tables, views) belong to bundles.
- **No secrets in state**: connection secrets are read from Key Vault with an `ephemeral` resource and sent
  through the write-only `options_wo` argument.
- **Metastore/account-wide objects** (system schemas, governed tags) are managed from one environment
  only (`manage_shared_objects = true`, prod) so several states never fight over them.
- **Serverless first**: cluster policies exist only for the classic compute serverless cannot replace
  (custom native libraries, GPUs, Lakeflow Connect gateways).

Alternatives (unified `provider_config` instead of provider per layer, Terraform Cloud/HCP instead of Azure
Storage state, Databricks-native workload identity federation instead of Entra federated credentials) are
described in `docs/decisions/`.

## Testing

```bash
terraform fmt -recursive -check infra
for d in infra/modules/naming infra/modules/*/* infra/layers/*; do
  terraform -chdir=$d init -backend=false -input=false >/dev/null && terraform -chdir=$d validate || exit 1
done
# unit tests (mocked providers, no cloud access)
for d in $(dirname $(dirname $(find infra -name '*.tftest.hcl' -path '*/tests/*')) | sort -u); do
  terraform -chdir=$d test || exit 1
done
tflint --init && tflint --recursive --config "$(pwd)/.tflint.hcl"
checkov -d infra --config-file .checkov.yaml
```

# Chapter 4: Infrastructure with Terraform

## What you'll learn

- Enough Terraform to read the repository: providers, modules, root modules, state, plan and apply.
- Why the infrastructure is split into five layers, each with its own state per environment, and
  in which order they are applied.
- How an environment is pure data (`infra/envs/<env>/`), and how one entry of the `domains` map
  becomes catalogs, schemas, volumes and grants.
- How Terraform hands its results to the bundles, and the security choices built into the layers.
- How to make day-2 changes, add an environment or a domain, and which checks guard every change.

[infra/README.md](../../infra/README.md) is the operator's manual: prerequisites, the first-time
setup commands and the manual steps. This chapter explains how the pieces fit and why; it links
there for the exact procedures.

## Terraform in one page

**Terraform** describes infrastructure as code: you declare the resources you want in HCL files,
and Terraform works out what to create, change or delete to get there.

| Concept | What it means here |
|---|---|
| Provider | a plugin that talks to one API: `azurerm` (Azure Resource Manager), `azuread` (Entra ID, layer 00 only), `databricks` (account and workspace APIs) |
| Resource | one object Terraform manages, such as `azurerm_storage_account` or `databricks_catalog` |
| Module | a reusable folder of resources with inputs (variables) and outputs; `infra/modules/` holds them, with no provider configuration and no backend |
| Root module | a folder you run Terraform in, with providers and a backend; in this repository, each **layer** |
| State | Terraform's record of what it created, mapping each resource in the code to a real object; stored remotely, locked during a run |
| Plan and apply | `plan` compares code, state and reality and shows the changes; `apply` makes them. CI's apply job plans each layer again after the approval and applies exactly that new plan |
| Variables, tfvars, outputs | inputs of a root module, the files that give them values per environment, and the values a layer publishes for others to read |

The rule that makes Terraform safe is that **the state is the source of truth for what Terraform
owns**. A resource created by hand is invisible to Terraform until it is *imported*; a resource
deleted from the code is deleted from the cloud at the next apply. Keep both in mind whenever you
change a layer.

## Five layers, one state each

The infrastructure is split into five root modules, the **layers**, applied in order. Layers 10,
20 and 30 have one state file per environment; layer 00 (the state storage itself) and layer 15
(account-wide singletons) each have a single state in `_global`.

```mermaid
flowchart TB
  l00["00-bootstrap<br/>state storage, CI service principals<br/>(once, by a platform admin)"]
  l10["10-azure-foundation<br/>resource group, VNet, private DNS,<br/>ADLS, Key Vault, access connector, logs"]
  l15["15-account-global<br/>optional metastores<br/>(_global state)"]
  l20["20-databricks-account<br/>workspace, metastore lookup,<br/>identities, serverless network, usage policies"]
  l30["30-databricks-workspace<br/>storage credential, catalogs, schemas, volumes,<br/>grants, connections, warehouses, policies, settings"]
  s10[("&lt;env&gt;/10-azure-foundation.tfstate")]
  s20[("&lt;env&gt;/20-databricks-account.tfstate")]
  s30[("&lt;env&gt;/30-databricks-workspace.tfstate")]
  l00 -->|"state containers, SPs"| l10
  l15 -.->|"metastore ID, if declared"| l20
  l10 --> s10
  l20 --> s20
  l30 --> s30
  s10 -->|"terraform_remote_state"| l20
  s10 -->|"terraform_remote_state"| l30
  s20 -->|"terraform_remote_state"| l30
```

| Layer | Changes | Blast radius | Runs as |
|---|---|---|---|
| `00-bootstrap` | once | the state storage and the CI identities | a platform admin, interactively |
| `10-azure-foundation` | rarely | the network and storage of one environment | the environment's Terraform SP |
| `15-account-global` | rarely | the whole account (metastores) | the prod Terraform SP |
| `20-databricks-account` | rarely | the workspace and account settings of one environment | the environment's Terraform SP (account admin) |
| `30-databricks-workspace` | often: a domain, a grant, a warehouse | the Unity Catalog objects of one environment | the environment's Terraform SP |

Why layers instead of one big root module?

- **Blast radius.** A grant change in layer 30 cannot touch the VNet in layer 10, because layer 30's
  state does not contain the VNet. A mistake can only damage what its layer owns.
- **Speed.** Layer 30 changes most often; with its own state, its `plan` reads only Unity Catalog
  objects, not every Azure resource.
- **Different rights.** Layer 00 needs a person with Owner rights, once. Layer 20 needs a Databricks
  account admin. Layer 30 needs workspace and metastore rights. Separate layers let each run with
  what it needs.
- **Clear contracts.** A later layer reads an earlier one's outputs through
  `terraform_remote_state`, read-only, so the dependencies are explicit.

The workspace itself is in layer 20, not layer 10, although it is an Azure resource: its lifecycle
is tied to account-level settings (metastore attachment, network connectivity, identities), and
keeping them together avoids dependencies between states in both directions.

Layer 15 is the newest: it holds account-wide singletons, today only metastores you choose to
declare (none by default, because Azure creates a region's metastore automatically). It lives in a
`_global` state so that destroying an environment can never destroy a metastore. The design spec
had four layers; the Phase 2 plan
(`docs/superpowers/plans/2026-12-05-phase-2-terraform.md`, "Spec deviations") records why there
are five: a global singleton must never live in an environment's state.

### The order of the first apply

For a new company: layer 00 once, then layer 15 only if you declare metastores, then dev 10, 20,
30, then test 10, 20, 30, then prod 10, 20, 30. Layer 00 has a chicken-and-egg problem: it creates
the storage account that holds state, so it starts with local state and migrates it into that
storage account afterwards (`terraform init -migrate-state`). The README's
[first-time setup](../../infra/README.md#first-time-setup) has every command.

## Where state lives

Each environment's state lives in its own container of a storage account that layer 00 created.
`infra/envs/dev/backend.hcl`:

```hcl
resource_group_name  = "<<FILL_ME>>" # e.g. rg-dp-shared-weu-001-tfstate
storage_account_name = "<<FILL_ME>>" # e.g. stdpsharedweu001tfst
container_name       = "tfstate-dev"
use_azuread_auth     = true
```

- One **container per environment** (`tfstate-dev`, `tfstate-test`, `tfstate-prod`, plus a global
  one), so each environment's Terraform SP has *Storage Blob Data Contributor* on its own container
  only. The dev identity cannot read the prod state.
- The **key** (the file name) is passed per layer at `init`:
  `-backend-config="key=dev/30-databricks-workspace.tfstate"`.
- `use_azuread_auth = true`: Terraform signs in to the storage account with Entra ID. The account
  has no access keys enabled, so there is no key to leak. Azure blob leases lock the state during a
  run, so two applies of the same layer cannot interleave.

The alternatives, HCP Terraform (formerly Terraform Cloud) or another backend, are described in the
[Terraform or bundles guide](../decisions/terraform-vs-bundles.md); Azure Storage was chosen because
it needs no other vendor and keeps the state inside the company's tenant.

## Environments are data

An environment is a folder of values with no logic:

```text
infra/envs/dev/
  common.tfvars                    subscription, prefix, region, tags: read by every layer
  10-azure-foundation.tfvars       network ranges, storage, Key Vault settings
  20-databricks-account.tfvars     workspace, identities, groups, usage policies
  30-databricks-workspace.tfvars   domains, warehouses, connections, policies, settings
  backend.hcl                      where the state lives
```

Layers 10, 20 and 30 are run with two value files, the common one and their own (layers 00 and 15
take a single file in `_global`):

```bash
terraform -chdir=infra/layers/30-databricks-workspace plan -out=tfplan \
  -var-file=../../envs/dev/common.tfvars -var-file=../../envs/dev/30-databricks-workspace.tfvars
```

`common.tfvars` carries the values that names are built from:

```hcl
prefix          = "dp"          # <<FILL_ME>> 2-5 lowercase chars, same in every environment
business_unit   = null          # optional, e.g. "bev" when several business units run their own platform
environment     = "dev"
location        = "westeurope" # <<FILL_ME>> Azure region (must offer Databricks serverless)
location_short  = "weu"        # <<FILL_ME>> short code used in resource names
instance        = "001"
```

The **naming module** (`infra/modules/naming`) turns these into every resource name, following the
Microsoft Cloud Adoption Framework style: `sp-dp-deploy-dev`, a storage account `stdpdevweu001lake`
and so on. No layer writes a name by hand, so names stay consistent and predictable across
environments. Its tests (`infra/modules/naming/tests/naming.tftest.hcl`) pin the formats.

Why one root module with values per environment, rather than a copy of the HCL per environment?
Copies drift: a fix applied to prod's copy is forgotten in test's. Here an environment differs from
another only in data, and a new environment is a new folder. Terragrunt would add generation and
dependency management on top; the design rejected it as one more tool to learn.

## Providers and identities

Layers 20 and 30 use the `databricks` provider twice over: at **account** level (workspaces,
identities, network policies, metastores) and at **workspace** level (catalogs, grants, warehouses).
Layer 30's workspace provider, from `infra/layers/30-databricks-workspace/providers.tf`:

```hcl
provider "databricks" {
  host                        = local.a.workspace_url
  azure_workspace_resource_id = local.a.workspace_resource_id
}
```

- `host` comes from layer 20's state (`local.a` is that layer's outputs), so the workspace URL is
  never typed in.
- `azure_workspace_resource_id` makes the provider sign in with Microsoft Entra ID tokens rather
  than a Databricks token; creating a Key Vault-backed secret scope requires that.
- There are no credentials in the file. Locally, the providers use your `az login` session. In
  CI, the `azurerm` provider signs in with OpenID Connect (`ARM_USE_OIDC=true`) and the federated
  credential of the environment's Terraform SP, and the Databricks provider uses the Azure CLI
  session the job opened with that same credential (`DATABRICKS_AUTH_TYPE: azure-cli`,
  [Chapter 13](13-cicd-testing.md)).

The repository uses one explicitly configured provider per level and layer, the pattern of the
Databricks Security Reference Architecture (SRA) Terraform. The newer unified `provider_config`
style is documented as the alternative; explicit providers are easier to read and debug.

!!! warning "Pitfall"
    Every environment's Terraform SP is a Databricks **account admin**, because workspace assignment,
    network connectivity and service principals are account-level APIs. In principle, the dev SP
    could change prod's account-level objects. The mitigations (required reviewers on every
    Terraform CI environment, the account audit log) and a stricter alternative are in the README's
    [isolation trade-off](../../infra/README.md#isolation-trade-off-account-admin).

## What each layer builds

- **Layer 00, bootstrap:** the state storage account with one container per environment, and three
  Entra service principals per environment (Terraform, deploy, run) with their federated
  credentials for GitHub or Azure DevOps. With `create_identities = false` the identity team creates
  the SPs instead.
- **Layer 10, Azure foundation:** the resource group, the VNet with the delegated host and container
  subnets and a private endpoint subnet, network security groups, private DNS zones (created or
  referenced in a hub), two ADLS Gen2 accounts (`lake` for landing files, `uc` for Unity Catalog
  managed storage), Key Vault, the access connector and Log Analytics.
- **Layer 15, account global:** optional metastores.
- **Layer 20, Databricks account:** the VNet-injected Premium workspace with secure cluster
  connectivity and Private Link, the lookup of the region's metastore (Azure attaches it
  automatically; layer 20 creates the assignment only with `manage_assignment = true`), the service
  principals and groups in the
  workspace, the serverless network connectivity configuration (NCC) and egress policy, and the
  serverless usage policies, a [PUBLIC PREVIEW] feature enabled in dev and test only.
- **Layer 30, Databricks workspace:** the storage credential and external locations, the domain
  catalogs with their schemas, landing volumes and grants, Unity Catalog connections and service
  credentials, the Key Vault-backed secret scope, cluster policies, SQL warehouses, workspace
  settings, and, from prod only, the system schemas and governed tags.

## From a domain entry to catalogs and grants

Layer 30 is where the platform grows. A business domain is one entry of the `domains` map in
`infra/envs/<env>/30-databricks-workspace.tfvars`. The prod example:

```hcl
sales = {
  comment         = "Sales and commercial data products."
  sources         = ["sap", "crm"]
  engineers_group = "grp-dbx-sales-engineers"
  analysts_group  = "grp-dbx-sales-analysts"
  tags            = { data_classification = "confidential" }
}
```

Layer 30 expands that entry into the full set of objects. The schemas, from
`infra/layers/30-databricks-workspace/main.tf`:

```hcl
schemas = merge(
  { for s in cfg.sources : "bronze_${s}" => { comment = "Raw data from ${s} (bronze).", grants = {} } },
  { for s in(length(cfg.sources) > 0 ? ["landing"] : []) : s => { comment = "External volumes where source files land.", grants = {} } },
  {
    silver = { comment = "Cleansed, conformed data (silver).", grants = {} }
    gold = {
      comment = "Business-level data products (gold)."
      # Schema-level grants are authoritative: declare only the extra reader here.
      grants = { for g in [cfg.analysts_group] : g => local.privileges.analyst_gold if g != null }
    }
  },
  ...
```

Each source in `sources` becomes a `bronze_<source>` schema and an external landing volume
`landing.<source>`; every domain gets `silver`, `gold` and `ops`; the analysts group gets `SELECT` on
gold only. The `uc_domain` module, called once per entry with `for_each = var.domains`, creates the
catalog `<env>_<domain>` with its managed storage, isolation mode, workspace binding, predictive
optimization and tags, then the schemas, volumes and grants.

```mermaid
flowchart LR
  entry["domains.sales<br/>sources = [sap, crm]<br/>engineers, analysts"] --> cat["catalog prod_sales<br/>ISOLATED, bound to prod,<br/>predictive optimization, tags"]
  cat --> b1["bronze_sap"]
  cat --> b2["bronze_crm"]
  cat --> sv["silver"]
  cat --> gd["gold<br/>analysts: SELECT"]
  cat --> op["ops"]
  cat --> ld["landing<br/>volumes sap, crm"]
  entry --> grants["catalog grants<br/>run SP: read and write<br/>deploy SP: browse (dev: write)<br/>engineers: write in dev, read in test/prod"]
```

The privileges come in named bundles at the top of the same file (`local.privileges`): the run SP
reads and writes, the deploy SP sees names only (`USE_CATALOG`, `USE_SCHEMA`, `BROWSE`) where
`deploy_access = "names"` (test and prod) and writes like an engineer where it is `"write"` (dev),
plus read rights in a domain that sets `ci_reads` (the reference domain in dev and test, for the
integration checks); the engineers write in dev and read elsewhere (`engineer_access`), analysts
browse the catalog and read gold. Grants are managed with `databricks_grants`, which is **authoritative**: anything not in the
code is revoked at the next apply.

!!! warning "Pitfall"
    Because grants are authoritative, a `GRANT` someone runs by hand in the SQL editor disappears at
    the next apply of layer 30. Add the grant to the code (`extra_catalog_grants`, `analysts_group`,
    or an extra schema's `grants`) instead. Grants on a product's own tables and views belong to the
    product's bundle, not here.

[Add a domain](../how-to/add-domain.md) has the steps, including the one that is easy to forget: the
new domain code must also be an allowed value of the governed `domain` tag in prod
(`tests/contract/test_consistency.py` checks it).

## The contract with the bundles

Bundles must know each environment's workspace URL, service principals and warehouse names. Layer
30 publishes them as one output, in `infra/layers/30-databricks-workspace/outputs.tf`:

```hcl
output "bundle_settings" {
  description = "Values for bundles/_shared/targets.yml and variables.yml of this environment's bundle target."
  value = {
    host                     = local.a.workspace_url
    run_as_service_principal = local.sp.run
    deploy_service_principal = local.sp.deploy
    warehouse_names          = sort(keys(var.sql_warehouses))
    catalogs                 = { for d, m in module.uc_domain : d => m.catalog_name }
  }
}
```

After applying layer 30, a platform engineer copies `host` and the two service principal IDs into
the environment's target in `bundles/_shared/targets.yml` ([Chapter 6](06-bundles.md)). Warehouses and catalogs are
not copied: bundles look warehouses up by name and derive catalog names from the target and the
domain. This is the only hand-over between the two tools, and it changes only when an environment is
created.

## Security choices built in

The layers follow the **Databricks Security Reference Architecture (SRA)** for Azure: VNet
injection with secure cluster connectivity (no public IPs on cluster nodes), front-end and back-end
Private Link with public network access off, storage and Key Vault behind firewalls with private
endpoints, Unity Catalog storage through a managed identity, private endpoints and egress control
for serverless compute, legacy features disabled, and audit logs. The deliberate deviations are
each a company decision: hub-and-spoke egress through a firewall is optional
(`egress_mode`), customer-managed keys are optional, and the Security Analysis Tool is documented
but not deployed. The [networking page](../architecture/networking.md) explains every control and
deviation.

A few more choices run through all layers:

- **One storage credential per environment.** The access connector of an environment has roles on
  that environment's storage only, so even a wrong grant cannot let dev read prod storage.
- **No secrets in state.** Connection passwords are read from Key Vault with an `ephemeral` resource
  and passed through a write-only argument (`options_wo`), so they never reach the state file. This
  is why Terraform 1.11 or newer is required.
- **Nothing that holds data is destroyed by accident.** Storage accounts, Key Vault, the workspace
  and the state storage carry `prevent_destroy = true`; catalogs and schemas use
  `force_destroy = false`, so destroying layer 30 fails while they still hold tables.
- **Metastore-wide objects have one owner.** System schemas and governed tags apply to the whole
  metastore, so only the environment with `manage_shared_objects = true` (prod) manages them;
  otherwise three states would fight over the same objects.

## Things Terraform cannot do for you

A few steps after layer 20 need a person, because Azure or Databricks requires an owner's consent:
approving the private endpoints that serverless compute requests on the storage accounts, switching
the serverless egress policy from dry run to enforced once the denied destinations in the
[PUBLIC PREVIEW] `system.access.outbound_network` table have been reviewed, and checking the
Key Vault-backed secret scope on the first apply. The README's
[manual steps](../../infra/README.md#4-manual-steps-after-layer-20-cannot-be-automated-safely)
table has each one with its command.

!!! warning "Pitfall"
    Layer 30 talks to the workspace and the Key Vault data plane, which have no public network
    access. It must run from a network that reaches their private endpoints: self-hosted CI runners
    in a peered VNet, or a jump host. From a laptop outside the corporate network, layer 30 fails
    with connection errors that look like authentication problems
    ([network reachability](../../infra/README.md#network-reachability)).

## Day-2 changes

Most changes after the first setup are a value in layer 30:

| You want to | Change | Layer |
|---|---|---|
| add a domain or a source system | the `domains` map | 30 |
| give a group access to a catalog | `domains.<d>.extra_catalog_grants` or `analysts_group` | 30 |
| add a federated source (SQL Server, Synapse) | `connections` and a secret in Key Vault | 30 |
| add a SQL warehouse | `sql_warehouses` | 30 |
| let serverless reach a private source | `ncc_extra_private_endpoint_rules`, then approve the endpoint | 20 |
| add a workspace group | `workspace_groups` | 20 |

The [day-2 table](../../infra/README.md#day-2-changes) has the full list. Adding a whole environment
(a `uat`, a second dev) is a new folder under `infra/envs/`, an entry in layer 00's `environments`,
layers 10, 20 and 30 in order, and a target in `bundles/_shared/targets.yml`; CI knows `dev`, `test`
and `prod` by name, so an environment CI deploys also needs its CI jobs
([add an environment](../how-to/add-environment.md)).

When an object already exists (a governed tag someone created by hand, a secret scope a platform
admin created), bring it under Terraform with an `import` block rather than deleting it: the README
shows the blocks for the two cases that occur in practice.

## How changes are checked

Every change to `infra/` is checked before it is planned, by `ci/scripts/tf-check.sh` on the pull
request and by the pre-commit hooks on your laptop:

- `terraform fmt -check` and `terraform validate` for every module and layer;
- `terraform test` with **mocked providers**, for the modules and layers that carry tests
  (`*.tftest.hcl`): naming, identities, cluster policies, SQL warehouses, `uc-domain`, `uc-storage`,
  and layers 00 and 30. They need no cloud access;
- **TFLint** with the azurerm ruleset (`.tflint.hcl`);
- **Checkov** security scanning (`.checkov.yaml`). Every rule the repository skips is explained,
  with the stronger option, on the [security exceptions page](../reference/security-exceptions.md),
  and a test keeps that page and the skips in step.

Then CI plans the changed layers (`ci/scripts/tf-plan.sh`) and shows the plan on the pull request
for dev. After the merge, `ci/scripts/tf-apply.sh` runs environment by environment with approvals:
it plans each layer again and applies that plan, so the applied plan can differ from the one the
reviewers read if something drifted in between ([Chapter 13](13-cicd-testing.md)). Locally, `uv run just tf-plan <layer> <env>` plans one
layer for one environment with your own Azure CLI session.

## Key takeaways

- Terraform builds everything shared or security-relevant, in five layers with one state per layer
  and environment; later layers read earlier ones through `terraform_remote_state`.
- Environments are folders of values under `infra/envs/`; the naming module builds every name; a new
  environment is a new folder.
- State sits in a storage account without keys, one container per environment, locked during runs.
- A domain is one map entry in layer 30: it becomes a catalog `<env>_<domain>` with bronze, silver,
  gold, ops and landing, bound to its workspace, with authoritative grants.
- `bundle_settings` is the single hand-over to the bundles.
- The layers follow the SRA with documented deviations; secrets never reach state; data-holding
  resources cannot be destroyed by accident; layer 30 must run from inside the network.
- Next, [Chapter 5](05-python-and-uv.md) sets up the Python side of the repository with uv.

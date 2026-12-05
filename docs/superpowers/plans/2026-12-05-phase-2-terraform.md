# Phase 2 — Terraform Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `infra/`: reusable Terraform modules, five root layers with separate state, and dev/test/prod environment compositions, all passing `fmt`, `validate`, `terraform test`, `tflint` and `checkov`.

**Architecture:** Root modules per layer (`infra/layers/NN-name`), configured per environment only via `infra/envs/<env>/<layer>.tfvars` + `backend.hcl`. Layers read each other through `terraform_remote_state` outputs. Modules hold all logic; roots wire modules.

**Tech Stack:** Terraform ≥ 1.10, azurerm ~> 5.16, databricks ~> 1.146, azapi ~> 2.0, azuread ~> 3.0, tflint (azurerm ruleset), checkov.

> **Note on plan form:** the skill asks for full code in every step. For ~100 HCL files that would duplicate the whole codebase, so this plan fixes the **contracts** (file map, module inputs/outputs, cross-layer outputs) and **verification**. The code is written directly into the files and checked against the real provider schemas (`terraform providers schema -json`).

## Global Constraints

- No hard-coded subscription IDs, tenant IDs, IPs, names or secrets; every company value is a variable marked `<<FILL_ME>>` in tfvars.
- No deprecated resources (see spec §4.1): no mounts, no DBFS files, no `databricks_catalog_workspace_binding`, no `databricks_sql_dashboard*`, no `default_catalog_name`.
- No storage account keys: `shared_access_key_enabled = false`, provider `storage_use_azuread = true`, containers created through the management plane (`storage_account_id`).
- Mandatory tags on every Azure resource: `cost_center`, `owner`, `environment`, `domain`, `data_classification` (validated).
- Names come from the `naming` module only.
- Root modules pin providers with `~>`; child modules declare `>=` minimums only.
- Every variable has `description` and `type`; enums and formats have `validation`.

## File map

```text
infra/
  README.md
  modules/
    naming/                      # pure locals: names for every resource type (terraform test, no provider)
    azure/network/               # vnet, 3 subnets (host/container delegated, PE), NSGs, NAT GW | route table
    azure/private-dns/           # create zones + vnet links, or pass through existing zone IDs
    azure/private-endpoint/      # generic PE + DNS zone group
    azure/storage-adls/          # ADLS Gen2, containers (mgmt plane), firewall, PEs, diagnostics
    azure/key-vault/             # vault (access-policy or RBAC), PE, diagnostics, access policies
    azure/access-connector/      # access connector + roles (blob/queue/account contributor, eventgrid on RG)
    azure/log-analytics/         # LA workspace
    azure/databricks-workspace/  # VNet-injected workspace, PL (ui_api, browser_auth), DBFS PEs, diagnostics, CMK passthrough
    account/identities/          # SPs (Entra app IDs), group lookups, workspace permission assignments
    account/metastore/           # metastore lookup by region + optional assignment
    account/serverless-network/  # NCC, PE rules (+ optional auto-approval via azapi), binding, network policy
    account/usage-policies/      # serverless usage policies + account budget [PREVIEW, flagged]
    workspace/uc-storage/        # storage credential, external locations (file events), bindings, grants
    workspace/uc-domain/         # catalog, schemas, volumes, binding, grants (one domain)
    workspace/uc-connections/    # UC connections + service credentials
    workspace/cluster-policies/  # classic fallback policies + permissions
    workspace/sql-warehouses/    # serverless warehouses + permissions
    workspace/secret-scopes/     # Key Vault-backed scopes + ACLs
    workspace/workspace-settings/# legacy-off settings, restrict admins, default namespace, workspace_conf, IP ACLs
    workspace/system-schemas/    # enable system schemas (one env only)
  layers/
    00-bootstrap/                # state RG/SA/container + optional CI identities (Entra apps + federated creds)
    10-azure-foundation/
    15-account-global/           # account-wide singletons: metastore per region (only if none exists)
    20-databricks-account/
    30-databricks-workspace/
  envs/
    _global/15-account-global.tfvars, backend.hcl
    dev|test|prod/ backend.hcl, 10-*.tfvars, 20-*.tfvars, 30-*.tfvars
    bootstrap.tfvars.example
.tflint.hcl, .checkov.yaml, .gitignore (root)
```

**Spec deviations (simplifications):** `uc-volumes` and `grants` modules folded into `uc-domain` (volumes and grants are per-domain and change with it); `_global` uses its own tiny root `15-account-global` instead of feature flags inside layer 20 (a global singleton must never live in an env state).

## Cross-layer contracts (outputs)

| Layer | Output | Consumed by |
|---|---|---|
| 10 | `resource_group_name`, `location`, `vnet_id`, `subnet_names` {host, container}, `subnet_ids` {host, container, private_endpoints}, `nsg_association_ids` {host, container}, `private_dns_zone_ids` map, `storage_accounts` map {id, name, dfs_endpoint}, `key_vault` {id, uri, name}, `access_connector` {id, principal_id}, `log_analytics_workspace_id` | 20, 30 |
| 15 | `metastore_ids` map(region → id) | 20 (optional) |
| 20 | `workspace_id`, `workspace_url`, `workspace_resource_id`, `metastore_id`, `service_principal_application_ids` map, `ncc_id` | 30, bundles (Phase 3), CI (Phase 6) |
| 30 | `catalogs` map, `sql_warehouse_ids` map, `secret_scopes` list, `external_locations` map | bundles (Phase 3), docs |

## Tasks

### Task 1: Repo scaffolding + naming module (TDD with `terraform test`)
- [ ] Root `.gitignore`, `.tflint.hcl`, `.checkov.yaml`; `infra/README.md`.
- [ ] Write `modules/naming/tests/naming.tftest.hcl` asserting: storage names ≤ 24 lowercase alnum, key vault ≤ 24, RG = `rg-<prefix>-<env>-<loc>-<instance>`, invalid env fails validation.
- [ ] Run `terraform -chdir=infra/modules/naming init && terraform test` → FAIL (module missing).
- [ ] Implement `variables.tf`, `main.tf`, `outputs.tf`; rerun → PASS. Commit.

### Task 2: Azure modules + layer 10
- [ ] Modules network, private-dns, private-endpoint, storage-adls, key-vault, access-connector, log-analytics.
- [ ] `layers/10-azure-foundation` wiring + `envs/*/10-azure-foundation.tfvars`.
- [ ] `terraform init -backend=false && terraform validate` for each module and the layer → PASS. Commit.

### Task 3: Workspace module + account modules + layers 15/20
- [ ] `azure/databricks-workspace`, `account/*`.
- [ ] `layers/15-account-global`, `layers/20-databricks-account` + tfvars.
- [ ] `terraform test` for `account/identities` with `mock_provider` (assignments flatten correctly) → PASS; validate layers → PASS. Commit.

### Task 4: Workspace-level modules + layer 30
- [ ] `workspace/*` modules, `layers/30-databricks-workspace` + tfvars.
- [ ] `terraform test` for `workspace/uc-domain` with `mock_provider` (catalog name `<env>_<domain>`, schema/volume/grant maps) → PASS; validate → PASS. Commit.

### Task 5: Bootstrap layer
- [ ] `layers/00-bootstrap` (state storage + optional CI identities with GitHub/ADO federated credentials, role assignments).
- [ ] validate → PASS. Commit.

### Task 6: Quality gates
- [ ] `terraform fmt -recursive -check infra` → no diff.
- [ ] `terraform test` in all modules with tests → PASS.
- [ ] `checkov -d infra --config-file .checkov.yaml` → no failures except documented skips.
- [ ] `tflint --recursive` (CI/pre-commit; local if installed).
- [ ] Commit; Phase 2 summary.

## Verification commands

```bash
terraform fmt -recursive -check infra
for d in infra/modules/*/* infra/modules/naming infra/layers/*; do terraform -chdir=$d init -backend=false -input=false >/dev/null && terraform -chdir=$d validate; done
terraform -chdir=infra/modules/naming test
uvx checkov -d infra --config-file .checkov.yaml
```

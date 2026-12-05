# Phase 2 — Terraform Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `infra/`: reusable Terraform modules, five root layers with separate state, and dev/test/prod environment compositions, all passing `fmt`, `validate`, `terraform test`, `tflint` and `checkov`.

**Architecture:** Root modules per layer (`infra/layers/NN-name`), configured per environment only via `infra/envs/<env>/<layer>.tfvars` + `backend.hcl`. Layers read each other through `terraform_remote_state` outputs. Modules hold all logic; roots wire modules.

**Tech Stack:** Terraform ≥ 1.11 (ephemeral resources + write-only arguments), azurerm ~> 5.16, databricks ~> 1.146, azapi ~> 2.0, azuread ~> 3.0, tflint (azurerm ruleset), checkov.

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
    workspace/system-schemas/    # enable system schemas + reader grants (one env only)
    workspace/governed-tags/     # governed tag policies + assigner/manager rule sets (one env only)
  layers/
    00-bootstrap/                # state RG/SA/container + optional CI identities (Entra apps + federated creds)
    10-azure-foundation/
    15-account-global/           # account-wide singletons: metastore per region (only if none exists)
    20-databricks-account/
    30-databricks-workspace/
  envs/
    _global/ backend.hcl, 15-account-global.tfvars, bootstrap.backend.hcl, bootstrap.tfvars.example
    dev|test|prod/ backend.hcl, common.tfvars, 10-*.tfvars, 20-*.tfvars, 30-*.tfvars
.tflint.hcl, .checkov.yaml, .gitignore (root)
```

**Spec deviations (simplifications):** `uc-volumes` and `grants` modules folded into `uc-domain` (volumes and grants are per-domain and change with it); `_global` uses its own tiny root `15-account-global` instead of feature flags inside layer 20 (a global singleton must never live in an env state).

**Implementation notes (decisions taken while building, Phase 2):**
- One state **container per environment** (`tfstate-<env>`, `tfstate-global`) instead of one shared container, so each environment's Terraform SP can only touch its own state.
- Layer 30 has an extra module `workspace/governed-tags` (tag policies + assigner/manager rule sets). Governed tags and system schemas are account/metastore-wide, so they are managed from one environment only (`manage_shared_objects = true`, prod).
- UC object ownership goes to a `uc_owner` group; each Terraform SP must be a member (documented in `infra/README.md`).
- CI identities: separate federated subjects for Terraform (`infra-<env>` GitHub environment / `sc-<prefix>-tf-<env>` ADO service connection) and bundle deploys (`<env>` / `sc-<prefix>-deploy-<env>`); the run SP has no federated credential.
- `count`/`for_each` never depend on apply-time IDs: diagnostics use a static `diagnostics_enabled` switch, Event Grid scopes are a static-keyed map (found by planning every layer against every environment's tfvars with mocked providers).
- Data-bearing resources (ADLS, Key Vault, workspace, state storage) carry `prevent_destroy`; teardown procedure in `infra/README.md`.
- Checkov skips are inline next to each resource with the reason (none global); Checkov runs offline (`skip-download`).
- One UC owner group **per environment** (`grp-dbx-uc-owners-<env>`), so the dev Terraform SP never owns prod objects; layer 30 warns (check block) if the name does not contain the environment code.
- Deviation from strict per-environment isolation: every environment's Terraform SP is a Databricks **account admin** (layers 20/30 call account APIs and `restrict_workspace_admins_setting`). The stricter alternative (one account-admin identity for layers 15/20) is documented in `infra/README.md`.
- System-table grants use non-authoritative `databricks_grant` (the `system` catalog has grants Terraform must not remove) and need the prod Terraform SP to be **metastore admin**.
- CI federation follows current formats: GitHub immutable subjects (`repo:<org>@<owner_id>/<repo>@<repo_id>:environment:<env>`, legacy name format optional); Azure DevOps issuer and subject are inputs copied from each service connection (Entra issuer; `vstoken.dev.azure.com` retires 2027-07-01).
- The Terraform SP's "Role Based Access Control Administrator" assignment carries an ABAC condition limiting it to the four roles layer 10 assigns (Storage Blob/Queue Data Contributor, Storage Account Contributor, EventGrid EventSubscription Contributor).
- External-location and credential workspace bindings are always READ_WRITE (READ_ONLY is supported for catalogs only); read-only access is expressed with grants.
- Provider lock files are committed for linux_amd64, windows_amd64 and darwin_arm64.


## Cross-layer contracts (outputs)

| Layer | Output | Consumed by |
|---|---|---|
| 10 | `resource_group_name`, `resource_group_id`, `location`, `names`, `service_principal_names`, `network` (VNet, subnets, NSG associations), `private_dns_zone_ids` map, `storage_accounts` map {id, name, dfs_endpoint}, `key_vault` {id, name, vault_uri}, `access_connector` {id, principal_id}, `log_analytics_workspace_id`, `subscription_id`, `tenant_id` | 20, 30 |
| 15 | `metastore_ids` map(region → id) | 20 (optional) |
| 20 | `workspace_id`, `workspace_url`, `workspace_resource_id`, `metastore_id`, `service_principal_application_ids` map, `ncc_id`, `ncc_pending_approvals`, `usage_policy_ids` | 30, bundles (Phase 3), CI (Phase 6) |
| 30 | `workspace_url`, `catalogs`, `schemas`, `volume_paths`, `external_location_urls`, `connection_names`, `secret_scope`, `cluster_policy_ids`, `sql_warehouse_ids`, `sql_warehouse_http_paths`, `service_principal_application_ids` | bundles (Phase 3), docs |

## Tasks

### Task 1: Repo scaffolding + naming module (TDD with `terraform test`)
- [x] Root `.gitignore`, `.tflint.hcl`, `.checkov.yaml`; `infra/README.md`.
- [x] Write `modules/naming/tests/naming.tftest.hcl` asserting: storage names ≤ 24 lowercase alnum, key vault ≤ 24, RG = `rg-<prefix>-<env>-<loc>-<instance>`, invalid env fails validation.
- [x] Run `terraform -chdir=infra/modules/naming init && terraform test` → FAIL (module missing).
- [x] Implement `variables.tf`, `main.tf`, `outputs.tf`; rerun → PASS. Commit (4532046).

### Task 2: Azure modules + layer 10
- [x] Modules network, private-dns, private-endpoint, storage-adls, key-vault, access-connector, log-analytics.
- [x] `layers/10-azure-foundation` wiring + `envs/*/10-azure-foundation.tfvars`.
- [x] `terraform init -backend=false && terraform validate` for each module and the layer → PASS. Commit (4532046).

### Task 3: Workspace module + account modules + layers 15/20
- [x] `azure/databricks-workspace`, `account/*`.
- [x] `layers/15-account-global`, `layers/20-databricks-account` + tfvars.
- [x] `terraform test` for `account/identities` with `mock_provider` (assignments flatten correctly) → PASS; validate layers → PASS. Commit (803262c).

### Task 4: Workspace-level modules + layer 30
- [x] `workspace/*` modules, `layers/30-databricks-workspace` + tfvars.
- [x] `terraform test` for `workspace/uc-domain` with `mock_provider` (catalog name `<env>_<domain>`, schema/volume/grant maps) → PASS; validate → PASS. Commit.

### Task 5: Bootstrap layer
- [x] `layers/00-bootstrap` (state storage + optional CI identities with GitHub/ADO federated credentials, role assignments).
- [x] validate → PASS. Commit.

### Task 6: Quality gates
- [x] `terraform fmt -recursive -check infra` → no diff.
- [x] `terraform test` in all modules with tests → PASS.
- [x] `checkov -d infra --config-file .checkov.yaml` → no failures except documented skips.
- [x] `tflint --recursive` (CI/pre-commit; local if installed).
- [x] Commit; Phase 2 summary.

## Verification commands

```bash
terraform fmt -recursive -check infra
for d in infra/modules/*/* infra/modules/naming infra/layers/*; do terraform -chdir=$d init -backend=false -input=false >/dev/null && terraform -chdir=$d validate; done
for d in $(find infra -name '*.tftest.hcl' -path '*/tests/*' -exec dirname {} \; | xargs -n1 dirname | sort -u); do terraform -chdir=$d test; done
tflint --init && tflint --recursive --config "$PWD/.tflint.hcl"
uvx --from checkov checkov -d infra --config-file .checkov.yaml
```

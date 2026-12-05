# Phase 1 — Design: Azure Databricks Lakehouse Template Repository

| | |
|---|---|
| Status | **DRAFT — awaiting Data Architect approval** |
| Date | 2026-12-05 |
| Scope | Repository layout, key design decisions, conventions, phase plan |
| Next | Phase 2 (Terraform) starts only after this document is approved |

Notation used in this document:

- **[GA] / [PREVIEW] / [BETA]** — feature status as verified against official docs on 2026-12-05. Every preview feature is behind a variable or an optional file so it can be switched off.
- `<<FILL_ME>>` — a value the company must supply. All of them are collected in §11 and later in `docs/reference/configuration.md`.

---

## 1. Goals and non-goals

**Goals**

1. One repository that every data team clones or scaffolds from to build data products on Azure Databricks with Unity Catalog.
2. Cover the full lifecycle: platform infrastructure (Terraform), workload deployment (Declarative Automation Bundles), ETL/ELT patterns, migration from ADF and Synapse, governance, observability, CI/CD, testing and documentation.
3. Make the *recommended* option the default everywhere, and document the alternative with a clear "use when / avoid when".
4. Make adding an environment, a business unit/domain, a data product or a source a documented, mostly-configuration change.

**Non-goals**

- No company-specific names, IDs, URLs or IPs. Everything is a variable.
- No implementation of two equally valid options. One is built; the other is documented.
- No ML/AI workloads (model serving, vector search, agents). The layout leaves room for them, but they are out of scope.
- No Power BI artefacts (`.pbix`/`.pbip`). We document how Power BI connects; report development stays in the BI teams' own repos.

---

## 2. Repository layout (proposed full tree)

Monorepo, separated by **owner** and **lifecycle**: platform-owned infrastructure (`infra/`), deployable workload units (`bundles/`), shared and reference code (`src/`), migration toolkit (`migration/`), CI/CD (`.github/` or `.azuredevops/` + `ci/`), documentation (`docs/`).

```text
.
├── README.md                          # 15-minute quickstart (mirrors docs/index.md)
├── CONTRIBUTING.md
├── LICENSE                            # placeholder: <<FILL_ME>> internal licence text
├── justfile                           # common commands (cross-platform: bash + PowerShell)
├── pyproject.toml                     # uv workspace root, ruff/pytest/sqlfluff/coverage config
├── uv.lock
├── mkdocs.yml                         # MkDocs Material site for docs/
├── .editorconfig
├── .gitignore
├── .gitattributes                     # LF line endings, *.lvdash.json as text
├── .pre-commit-config.yaml            # ruff, sqlfluff, yamllint, terraform fmt/tflint, checkov, gitleaks
├── .sqlfluff                          # dialect = databricks
├── .yamllint.yaml
├── .tflint.hcl                        # azurerm ruleset
├── .checkov.yaml
├── .devcontainer/
│   ├── devcontainer.json              # Python, uv, Java (local Spark), Terraform, tflint, Databricks CLI, just
│   └── post-create.sh
├── .vscode/
│   ├── extensions.json                # Databricks, Python, Ruff, HashiCorp Terraform, YAML, sqlfluff
│   └── settings.json
│
├── infra/                             # ===== A. Terraform (platform team) =====
│   ├── README.md
│   ├── modules/                       # reusable, versioned-by-path modules (inputs/outputs/validations)
│   │   ├── azure/
│   │   │   ├── network/               # VNet, host/container subnets (delegated), PE subnet, NSGs, route tables (optional)
│   │   │   ├── private-dns/           # privatelink zones (create or reuse hub zones)
│   │   │   ├── private-endpoint/      # generic PE + DNS zone group
│   │   │   ├── storage-adls/          # ADLS Gen2 (HNS), containers, firewall, PEs (dfs/blob), diagnostics
│   │   │   ├── key-vault/             # RBAC-mode Key Vault, PE, diagnostics
│   │   │   ├── access-connector/      # Access Connector for Azure Databricks + role assignments on storage
│   │   │   ├── log-analytics/         # workspace + diagnostic settings helper
│   │   │   └── databricks-workspace/  # azurerm_databricks_workspace (VNet injection, SCC, PL front/back-end, CMK optional)
│   │   ├── account/
│   │   │   ├── identities/            # env service principals, group lookups (Entra AIM), workspace assignment
│   │   │   ├── metastore-assignment/  # data-source lookup of the regional metastore; create only if absent
│   │   │   ├── serverless-network/    # NCC, NCC private endpoint rules, binding, serverless egress network policy
│   │   │   └── usage-policies/        # serverless usage (budget) policies + account budgets [PREVIEW]
│   │   └── workspace/
│   │       ├── uc-storage/            # storage credentials + external locations (file events on)
│   │       ├── uc-connections/        # UC connections (Federation, Lakeflow Connect) + service credentials (Event Hubs)
│   │       ├── uc-domain/             # catalog(s) + schemas + workspace bindings + grants for one domain
│   │       ├── uc-volumes/            # landing/external volumes
│   │       ├── grants/                # grants-as-code from a YAML/HCL access matrix
│   │       ├── cluster-policies/      # classic-compute fallback policies (job, shared, single-user, GPU)
│   │       ├── sql-warehouses/        # serverless SQL warehouses per persona
│   │       ├── secret-scopes/         # Key Vault-backed scopes
│   │       ├── workspace-settings/    # disable legacy DBFS/legacy access, restrict admins, default namespace, IP ACLs
│   │       └── system-schemas/        # enable system table schemas (once per metastore)
│   ├── layers/                        # root modules = one state each per environment
│   │   ├── 00-bootstrap/              # tfstate storage account + container (run once, local state then migrated)
│   │   ├── 10-azure-foundation/       # RG, network, DNS, ADLS, Key Vault, Access Connector, Log Analytics
│   │   ├── 20-databricks-account/     # workspace, metastore assignment, SPs, groups→workspace, NCC, network policy, budgets
│   │   └── 30-databricks-workspace/   # UC objects, grants, policies, warehouses, scopes, settings, system schemas
│   └── envs/                          # environment compositions = tfvars + backend config only (no HCL logic)
│       ├── _global/                   # account-wide singletons (e.g. account budgets, metastore if not auto-created)
│       │   └── 20-databricks-account.tfvars
│       ├── dev/
│       │   ├── backend.hcl
│       │   ├── 10-azure-foundation.tfvars
│       │   ├── 20-databricks-account.tfvars
│       │   └── 30-databricks-workspace.tfvars
│       ├── test/  (same files)
│       └── prod/  (same files)
│
├── bundles/                           # ===== B. Declarative Automation Bundles (workload teams) =====
│   ├── README.md
│   ├── _shared/                       # shared bundle config fragments (see §5.3)
│   │   ├── variables.yml              # common + complex variables (catalogs, warehouse, tags, notification groups)
│   │   ├── targets.yml                # dev/test/prod target definitions, presets, run_as, permissions
│   │   ├── permissions.yml
│   │   └── resource-library/          # copy-ready, commented resource snippets (job DAG, triggers, pipelines, dbt, dashboards, alerts)
│   ├── reference/                     # bundle: deploys every reference implementation in src/ (also the integration-test target)
│   │   ├── databricks.yml
│   │   └── resources/                 # *.job.yml, *.pipeline.yml, *.dashboard.yml, *.alert.yml, *.schema.yml, *.volume.yml
│   ├── platform-observability/        # bundle: system-table views, AI/BI dashboard, alerts, DQ collector job (platform team)
│   │   ├── databricks.yml
│   │   ├── resources/
│   │   └── src/ (sql/, dashboards/*.lvdash.json)
│   └── <domain>/<data-product>/       # one bundle per data product, scaffolded from templates/data-product
│       └── (created by `just new-product` / `databricks bundle init`)
│
├── templates/
│   └── data-product/                  # custom `databricks bundle init` template
│       ├── databricks_template_schema.json
│       ├── library/                   # shared template helpers
│       └── template/{{.domain}}/{{.product_name}}/...   # databricks.yml, resources, src, tests, README, CODEOWNERS snippet
│
├── src/                               # ===== C. Shared library + reference implementations =====
│   ├── dataplatform/                  # Python package -> wheel (built with uv, deployed via bundle artifacts)
│   │   ├── pyproject.toml
│   │   └── src/dataplatform/
│   │       ├── common/                # config loader, env resolution, logging, audit columns, naming, secrets, DQ helpers
│   │       ├── quality/               # expectation rule-set loader (YAML → dp.expect_all*), quarantine helpers
│   │       ├── ingestion/
│   │       │   ├── metadata_driven/   # source-definition model + SDP table generator (scenario 8)
│   │       │   ├── jdbc/              # watermark-based incremental JDBC extractor (scenario 2c)
│   │       │   └── rest/              # paginated, rate-limited REST framework (Python Data Source API) (scenario 3)
│   │       ├── cdc/                   # imperative idempotent MERGE helper (scenario 5b)
│   │       ├── backfill/              # date-range planner, full-refresh selection helpers (scenario 9)
│   │       └── reconcile/             # row-count / aggregate / column-hash reconciliation (used by migration/)
│   ├── pipelines/                     # Lakeflow SDP source code for reference scenarios (no packaging; deployed as files)
│   │   ├── s01_files_autoloader/      # CSV, JSON, Parquet, Excel, XML → bronze streaming tables
│   │   ├── s02_relational/            # Lakeflow Connect gateway+ingestion def, Federation examples, JDBC bronze
│   │   ├── s03_saas_api/              # REST source via Python Data Source API → bronze
│   │   ├── s04_streaming/             # Event Hubs (Kafka endpoint) → bronze streaming table
│   │   ├── s05_cdc_scd/               # AUTO CDC SCD1/SCD2 (feed + snapshot)
│   │   ├── s06_silver/                # cleansing, typing, dedup, conformance, expectations, quarantine
│   │   ├── s07_gold/                  # star schema, SCD2 dims, late-arriving dims, MVs, metric views
│   │   └── s08_metadata_driven/       # generic pipeline entry point + sources/*.yml
│   ├── jobs/                          # imperative tasks (Python/SQL) where they are the better fit
│   │   ├── jdbc_incremental_extract.py
│   │   ├── merge_upsert.py
│   │   ├── backfill_driver.py
│   │   ├── sql/                       # SQL-task files (e.g. metric view DDL, maintenance, grants checks)
│   │   └── notebooks/                 # only where interactivity matters (e.g. migration reconciliation report)
│   ├── config/
│   │   ├── sources/                   # source definitions for the metadata-driven framework (YAML, JSON-schema validated)
│   │   ├── quality/                   # reusable expectation rule sets (YAML)
│   │   └── schemas/                   # JSON schemas for the YAML above (validated in CI)
│   └── dbt/                           # OPTIONAL dbt project example (delete if unused)
│
├── tests/
│   ├── unit/                          # pytest + local Spark: pure transformation functions, framework logic
│   ├── contract/                      # schema/contract tests on table definitions and YAML configs
│   ├── data_quality/                  # rule-set tests (expectations evaluate as intended)
│   ├── integration/                   # run against the test workspace/catalog via Databricks Connect + bundle run
│   └── conftest.py
│
├── migration/                         # ===== D. ADF + Synapse migration toolkit =====
│   ├── README.md
│   ├── adf/
│   │   ├── mapping-guide.md           # (source of truth lives in docs/, this links to it)
│   │   ├── examples/                  # ADF pipeline JSON → equivalent job YAML / code, side by side
│   │   └── scripts/                   # ADF ARM/JSON inventory extractor → inventory CSV
│   ├── synapse/
│   │   ├── examples/                  # T-SQL before / Databricks SQL after, one file per pattern
│   │   └── scripts/                   # Synapse object inventory queries (sys.* catalog views)
│   ├── lakebridge/                    # Lakebridge analyzer/transpile/reconcile config templates
│   ├── reconciliation/                # bundle: reconciliation job + report notebook (uses dataplatform.reconcile)
│   ├── inventory/                     # CSV templates: adf_pipelines, synapse_objects, sources, powerbi_datasets, waves
│   └── cutover/                       # cutover checklist + runbook template
│
├── ci/                                # CI-tool-agnostic scripts called by both GitHub Actions and Azure DevOps
│   ├── scripts/                       # lint.sh, test.sh, bundle-validate.sh, bundle-deploy.sh, tf-plan.sh, tf-apply.sh, changed-bundles.py
│   └── README.md
├── .github/                           # ===== F. GitHub option (delete if ADO is chosen) =====
│   ├── workflows/
│   │   ├── ci.yml                     # PR: lint, unit, contract, bundle validate, TF plan
│   │   ├── cd-bundles.yml             # main: deploy test → integration tests → approval → prod
│   │   ├── terraform.yml              # plan on PR, apply on merge with environment approvals
│   │   └── docs.yml                   # build MkDocs (publish optional)
│   ├── pull_request_template.md
│   ├── CODEOWNERS
│   └── dependabot.yml
├── .azuredevops/                      # ===== F. Azure DevOps option (delete if GitHub is chosen) =====
│   ├── pipelines/                     # ci.yml, cd-bundles.yml, terraform.yml
│   ├── templates/                     # reusable stage/job/step templates
│   └── pull_request_template.md
│
└── docs/                              # ===== Documentation (MkDocs) =====
    ├── index.md                       # quickstart
    ├── architecture/                  # overview, environments, networking, unity-catalog, medallion, cicd (Mermaid)
    ├── decisions/                     # decision guides (trees + tables) — see §9
    ├── how-to/                        # step-by-step guides — see §9
    ├── patterns/                      # one page per reference scenario (use when / avoid when)
    ├── migration/                     # ADF guide, Synapse guide, phased approach, reconciliation, cutover
    ├── governance/                    # naming, access model, tagging/classification, lineage
    ├── operations/                    # observability, cost controls, runbooks
    ├── standards/                     # coding, naming, DQ, docs, PR review, production readiness
    ├── reference/                     # configuration reference, glossary, feature-status register
    ├── troubleshooting.md
    ├── faq.md
    └── superpowers/specs/             # design specs (this file); excluded from the published nav
```

### 2.1 Why this layout

| Decision | Rationale | Alternative considered |
|---|---|---|
| `infra/` separate from `bundles/` | Different owners (platform vs. domain teams), different change rates, different blast radius, different approvers. Matches the Terraform-vs-bundles rule (§6). | Terraform inside each bundle — rejected: duplicates shared infra, mixes approvers. |
| Terraform **layers × envs** (root module per layer, tfvars per env) | DRY: one root module per layer, environments differ only by data. Adding an env = add a folder with 3 tfvars + `backend.hcl`. Separate state per layer limits blast radius and lets the account layer be run by a different identity. | Per-env copies of HCL (simple but drifts); Terragrunt (powerful, extra tool to learn). Documented, not built. |
| One bundle **per data product** under `bundles/<domain>/<product>` | Each team deploys independently; CI deploys only changed bundles; CODEOWNERS per folder. | One bundle for the whole repo — rejected: everyone deploys everything, one team's broken YAML blocks all. |
| Shared code as a **wheel** (`src/dataplatform`) | Versioned, unit-testable, importable from jobs and pipelines; no `%run` chains or `sys.path` hacks. | Workspace files imported via `sys.path` — documented as fine for product-local helpers only. |
| Reference implementations in `src/pipelines` + `src/jobs`, deployed by `bundles/reference` | Matches the requested `src/` layout, keeps one runnable, testable copy of every pattern; the reference bundle doubles as the integration-test suite. Data products keep their own code inside their bundle folder. | Reference code inside its bundle folder — equivalent; rejected only to keep the requested `src/` layout. |
| CI logic in `ci/scripts/` | Both CI systems call the same scripts, so deleting one CI folder loses nothing. | Logic inline in YAML — rejected: duplicated across two tools. |
| `justfile` over `Makefile` | Runs natively on Windows (PowerShell) and Linux/macOS; installable with `uv tool install rust-just`. | `Makefile` — needs WSL/Git Bash on Windows. |

---

## 3. Environments and workspaces

| Env | Workspace | Purpose | Deploy identity | Bundle mode |
|---|---|---|---|---|
| `dev` | 1 per BU or shared | Development, per-user deployments | Developer (OAuth U2M); CI SP for shared dev | `development` (prefix `[dev <user>]`, schedules paused) |
| `test` | 1 | Integration tests, UAT, parallel-run during migration | `sp-<prefix>-deploy-test` | `production`-like, run as test SP |
| `prod` | 1 | Production | `sp-<prefix>-deploy-prod` (deploy) / `sp-<prefix>-run-prod` (run_as) | `production` |

- One Unity Catalog **metastore per Azure region** (Databricks limit and recommendation). All env workspaces in a region attach to it; isolation is via **catalog-workspace bindings** plus grants, not separate metastores.
- Multi-region (e.g. EU + APAC): one metastore per region, cross-region sharing via Delta Sharing (Databricks-to-Databricks). Documented; the Terraform layers take `region` as an input so a second region is a new env folder.
- `test` == `uat` by default. A separate `uat` env is a new folder under `infra/envs/` and a new target in `bundles/_shared/targets.yml`.

### 3.1 Workspace type: classic VNet-injected (recommended) vs. serverless workspace

Azure now offers **serverless workspaces** (no VNet injection, default storage, serverless-only compute; created via `azapi` because `azurerm` has no `computeMode` argument). They are attractive for a serverless-first platform, but we recommend a **VNet-injected Premium workspace with serverless as the default compute** because:

1. The **Lakeflow Connect ingestion gateway runs on classic compute** and must reach on-premises SQL Server/Oracle over ExpressRoute/VPN — that needs a VNet we control.
2. JDBC fallback extraction, SAP/legacy drivers and init scripts (the documented classic fallback) need classic compute in our network.
3. It keeps one network model across all envs and matches the SRA "spoke workspace".

Serverless workspaces are documented as an option for analytics-only business units (SQL warehouses, dashboards, Genie) with no on-prem reach. Not implemented.

---

## 4. Terraform design (Phase 2)

### 4.1 Layers and state

| Layer | Contents | Provider(s) | Run by | State key |
|---|---|---|---|---|
| `00-bootstrap` | State storage account (+ versioning, soft delete, private endpoint optional) | azurerm | Platform admin, once | local → migrated |
| `10-azure-foundation` | RG(s), VNet + delegated host/container subnets, PE subnet, NSGs, Private DNS (create or reference hub), ADLS Gen2 (landing + UC managed storage), Key Vault (RBAC), Access Connector (managed identity) + role assignments, Log Analytics | azurerm | `sp-<prefix>-tf-<env>` | `<env>/10-azure-foundation.tfstate` |
| `20-databricks-account` | Workspace (VNet injection, secure cluster connectivity, `public_network_access_enabled = false` + `databricks_ui_api` and `browser_authentication` private endpoints, `enhanced_security_compliance` block, diagnostic settings), metastore assignment, env service principals, Entra groups → workspace permission assignments, NCC + private endpoint rules + binding, serverless egress network policy (`RESTRICTED_ACCESS`, dry-run first), usage policies | azurerm + databricks (account) | `sp-<prefix>-tf-<env>` (account admin) | `<env>/20-databricks-account.tfstate` |
| `30-databricks-workspace` | Storage credentials, external locations, catalogs, platform schemas, landing volumes, grants, cluster policies, SQL warehouses, Key Vault-backed secret scopes, workspace settings, system schemas | databricks (workspace) | `sp-<prefix>-tf-<env>` (workspace admin + metastore privileges) | `<env>/30-databricks-workspace.tfstate` |

- **Backend:** `azurerm` with Entra ID auth (`use_azuread_auth = true`, `use_oidc = true` in CI); native blob locking. No storage keys or SAS. CI identity needs *Storage Blob Data Contributor* on the state container only.
- **Version pinning:** Terraform `~> 1.11`, `azurerm ~> 5.16` (5.x no longer auto-registers resource providers — we set `resource_providers_to_register` explicitly), `databricks ~> 1.146`, `azapi ~> 2.0` (only where azurerm lacks an argument), `.terraform.lock.hcl` committed.
- **Databricks provider wiring:** one account-level provider alias plus one workspace-host provider alias per layer (the SRA pattern). The newer unified `provider_config { workspace_id }` style is documented as the alternative; explicit aliases are easier to read and debug.
- **No deprecated resources:** no `databricks_mount`, `databricks_dbfs_file`, `databricks_catalog_workspace_binding` (→ `databricks_workspace_binding`), `databricks_sql_dashboard/visualization/widget`, `databricks_table` (→ `databricks_sql_table`), `default_catalog_name` on metastore assignment, `data_source_id` on warehouses, or `databricks_connection.secrets` (removed in 1.146; use `{{secrets/...}}` references). Grants use `databricks_grants` (authoritative per securable) for platform objects.
- **Key Vault-backed secret scopes:** the vault backing a Databricks secret scope must use the **access-policy** permission model (not Azure RBAC), so the `key-vault` module supports both models and the foundation layer creates a dedicated "databricks-secrets" vault in access-policy mode. Creation requires Azure-native auth (no PAT); whether a service principal can create the scope end to end is **UNCONFIRMED** in the docs — Phase 2 provides an SP path and a documented one-time "platform admin runs this module" fallback. Unity Catalog secrets (`databricks_secret_uc`, GA; Key Vault backing is BETA) are documented as the future direction.
- **Workspace in layer 20** (not 10): on Azure the workspace is an `azurerm` resource, but its lifecycle is tied to account-level config (metastore assignment, NCC binding, identities). Keeping them together avoids a cross-state dependency in both directions.
- **Account-wide singletons** (account budgets [PREVIEW], metastore if the region has no auto-created one) live in `envs/_global/` and use the same `20-databricks-account` root module with feature flags — no extra root module.
- **Business units / domains** are a map variable (`domains = { sales = {...}, supply_chain = {...} }`) in `30-databricks-workspace.tfvars`; each entry creates catalog(s), schemas, bindings and grants via the `uc-domain` module. Adding a domain = adding a map entry.
- **Cross-layer data** passes via `terraform_remote_state` outputs (read-only) — documented contract per layer.
- **Quality gates:** `terraform fmt -check`, `terraform validate`, `tflint` (azurerm ruleset), `checkov` (with a documented, justified skip list), `terraform-docs` generated README per module.

### 4.2 SRA alignment

Aligned with the Databricks Security Reference Architecture for Azure on: VNet injection, secure cluster connectivity (no public IP), front-end + back-end Private Link, storage firewalls + private endpoints, Access Connector managed identity, NCC private endpoints for serverless → storage, serverless egress control, disabled legacy features, system tables + diagnostic logs. Planned deviations (documented in `docs/architecture/networking.md`):

1. Hub-spoke firewall/UDR egress is **optional** (variable `egress_mode = "nat_gateway" | "hub_firewall"`), because many companies already own a hub. We reference an existing hub rather than create one.
2. Customer-managed keys are **optional** (variable `enable_cmk`) — operational overhead vs. compliance requirement is a company decision.
3. Security Analysis Tool (SAT) is documented, not deployed.

### 4.3 Terraform vs. bundles ownership (rule of thumb)

> Slow-changing, platform-owned, shared or security-relevant → **Terraform**.
> Workload-owned, changes with the code, deployed with the code → **Bundles**.

| Resource | Owner | Tool | Note |
|---|---|---|---|
| Azure RG, network, storage, Key Vault, Access Connector | Platform | Terraform | |
| Workspace, metastore assignment, NCC, network policy | Platform | Terraform | |
| Groups, service principals, workspace assignment | Platform | Terraform (groups synced from Entra) | |
| Storage credentials, external locations | Platform | Terraform | Security boundary |
| Catalogs | Platform | Terraform | One per env × domain |
| Schemas | Platform for layer schemas; product team for product-specific | Terraform **or** bundle | Rule: shared/governed schemas in TF; product scratch/ops schemas may be bundle-managed |
| Landing volumes (external) | Platform | Terraform | Tied to external locations |
| Product volumes (managed) | Product team | Bundle | |
| Grants on catalogs/schemas | Platform | Terraform | Access matrix as code |
| Grants on product tables/views | Product team | Bundle (`grants:` on schema/volume) or SQL task | |
| Cluster policies, instance pools | Platform | Terraform | |
| SQL warehouses | Platform | Terraform | Shared per persona |
| Secret scopes | Platform | Terraform | Secrets themselves live in Key Vault |
| Usage (budget) policies, workspace settings, system schemas | Platform | Terraform | |
| Jobs, pipelines, dashboards, alerts, their permissions | Product team | Bundle | |
| Lakeflow Connect gateway/ingestion pipelines | Product team | Bundle | UC connection object in Terraform |
| UC connections (Federation / Connect), service credentials | Platform | Terraform | Credentials in Key Vault |

Bundles *can* now manage catalogs, external locations, secret scopes and cluster policies (direct engine). We deliberately keep these in Terraform because they are security boundaries shared across products; a CI conformance check rejects them in product bundles.

---

## 5. Bundle design (Phase 3)

### 5.1 Root `databricks.yml` pattern (per bundle)

- `bundle.name`, `databricks_cli_version: ">=1.30.0, <2.0.0"`, `bundle.engine: direct` (set explicitly for readability).
- **Engine note:** the direct engine has been GA since CLI 1.3.0, and the **Terraform engine was removed in CLI 1.20.0** (2026-10-07). The only "fallback" left is pinning CLI ≤ 1.19, which we document but do not recommend. Migration of old Terraform-engine state is automatic on `bundle deploy` (CLI ≥ 1.14). `databricks bundle deployment migrate` + `bundle plan` are documented for a controlled migration of adopted legacy bundles.
- `include:` `resources/*.yml` (resource files named `<name>.<type>.yml`) plus `../../_shared/*.yml`.
- Variables: `catalog`, `schema_*`, `warehouse_id` (`lookup: warehouse`), `notification_*`, complex `tags`, `serverless_environment_version`, `usage_policy_id`.
- `targets`: `dev` (`mode: development`, default, per-user prefix, schedules paused), `test`, `prod` (`mode: production`, `run_as.service_principal_name`, `git.branch: main`, explicit `permissions`). Prod `root_path` is the deploying SP's home `.bundle/...` (default) — **never `/Workspace/Shared`**, per current docs.
- `workspace.sync_mode` instead of the deprecated `presets.source_linked_deployment`.
- `presets` for `name_prefix`, `tags`, `trigger_pause_status`, `jobs_max_concurrent_runs`, `pipelines_development`, `artifacts_dynamic_version`.
- Serverless by default: jobs use `environments[].spec.environment_version` (not the deprecated `client`) and `performance_target: STANDARD` for scheduled batch (cost) with `PERFORMANCE_OPTIMIZED` opt-in for latency-sensitive jobs; pipelines use `serverless: true`, `catalog` + `schema` (not the legacy `target`), `libraries: - glob: include:`. Classic job clusters are an override documented with the fallback rules.
- YAML is the bundle language. Python bundle definitions (`databricks-bundles`, GA) are documented for teams that need generated resources — the metadata-driven framework does **not** need them because it generates tables inside one pipeline.

### 5.2 Reusable resource library (`bundles/_shared/resource-library/`)

Commented, copy-ready snippets for: multi-task DAG with retries/timeouts/health rules/notifications/job parameters/queueing/concurrency; `for_each_task`; `condition_task`; `run_job_task`; file-arrival trigger; table-update trigger; cron schedule; `pipeline_task` with full refresh; SQL file/query/dashboard/alert task; optional `dbt_task`; triggered vs. continuous pipelines; Lakeflow Connect ingestion pipeline; AI/BI dashboard; SQL alert; bundle-managed schema/volume with grants; permissions blocks.

### 5.3 Multiple products without duplicated config

There is no `target_includes`; `include` is top-level only. The documented monorepo pattern is used:

1. **Shared fragments**: each product bundle has `include: [resources/*.yml, ../../_shared/*.yml]` and `sync.paths: [../../_shared, ../../../src, .]` (only what it needs). `_shared/targets.yml` defines dev/test/prod once; `_shared/variables.yml` declares the common variables. Per-product values are variable overrides in the product's `databricks.yml`. Each bundle has a unique `bundle.name`, so deployments never collide. *(Outside-root `include` globs were seen in the official sharing example; Phase 3 validates it with the CLI first. If it fails, fallback 2 alone is used.)*
2. **Template-stamped config**: `templates/data-product` generates the product's `databricks.yml`, so every product starts identical even if it later diverges.
3. **Complex variables** for structured settings (tags, notification lists, classic cluster specs).
4. **CI conformance check**: `ci/scripts/check_bundle_conformance.py` runs `bundle validate --output json` per target and fails a PR if a product breaks the standard (prod not `run_as` SP, missing mandatory tags, no `usage_policy_id`, classic compute without a justification tag).

### 5.4 Custom template

`templates/data-product/databricks_template_schema.json` prompts: `domain`, `product_name`, `owner_group`, `layers` (bronze/silver/gold), `ingestion_pattern` (autoloader | lakeflow-connect | jdbc | rest | metadata-driven | none), `include_dbt` (y/n), `include_dashboard` (y/n). Generates: `databricks.yml`, resources, starter pipeline + tests, README, CODEOWNERS snippet, CI path filter. `just new-product` wraps `databricks bundle init ./templates/data-product`.

### 5.5 Adopting existing jobs/pipelines

How-to + script: `databricks bundle generate job --existing-job-id <id> --bind` (also `pipeline --existing-pipeline-id`, `dashboard --existing-id`) to emit YAML + source and bind in one step; or `databricks bundle deployment bind <key> <id>` for hand-written YAML (UC objects bind by full name, e.g. `catalog.schema`). Note: `generate job` only exports notebook tasks; other task types are hand-written then bound. `bundle plan` must show "update", not "create", before the first deploy.

---

## 6. ETL/ELT design (Phase 4)

### 6.1 Principles applied in code

- **SDP first** with the current `from pyspark import pipelines as dp` API (`@dp.table` for streaming tables, `@dp.materialized_view` for batch, `dp.create_auto_cdc_flow`, `dp.create_auto_cdc_from_snapshot_flow`) and SQL `CREATE OR REFRESH STREAMING TABLE / MATERIALIZED VIEW`, `CREATE FLOW … AS AUTO CDC INTO`, `AUTO CDC INTO … FROM SNAPSHOT`. No `import dlt`, no `APPLY CHANGES`, no `LIVE.` schema. Pipeline folders follow the editor layout (`transformations/`, `utilities/`, `explorations/`). Imperative jobs only for: JDBC watermark extraction, idempotent `MERGE` outside pipelines, backfill orchestration, reconciliation, external API side effects.
- **MV refresh**: incremental refresh needs serverless (classic always recomputes fully); `REFRESH POLICY AUTO` default, `INCREMENTAL STRICT` on MVs where a silent full recompute would be a cost incident.
- **Testability split**: every transformation is a pure `DataFrame -> DataFrame` function in a module with no decorators; the pipeline file only wires functions to `@dp.table` etc. Unit tests import the pure functions and run on local Spark.
- **Configuration**: the pipeline/job receives `catalog`, `schema`, `env`, source paths through pipeline `configuration` / job parameters; the shared `common.config` resolves them. No literals.
- **Tables**: managed UC tables, `CLUSTER BY AUTO` (or explicit `CLUSTER BY` where access paths are known), predictive optimization inherited from catalog, no partitioning/Z-ORDER on new tables, deletion vectors default.
- **Audit columns** (`_ingested_at`, `_source_file`/`_source_system`, `_pipeline_update_id`, `_record_hash`) added by one shared helper.

### 6.2 Reference scenarios (each a folder + a `docs/patterns/` page with "use when / avoid when")

| # | Scenario | Primary implementation | Fallback documented |
|---|---|---|---|
| 1 | Files (CSV/JSON/Parquet/Excel/XML) | Auto Loader → bronze streaming tables, schema hints, evolution modes, `_rescued_data`, managed file events (default on new external locations); file-arrival trigger option. Excel needs `schemaEvolutionMode = none` when streaming | `COPY INTO` for one-off bulk loads |
| 2 | Relational | (a) **Lakeflow Connect**: SQL Server CDC/CT [GA] (gateway on classic + serverless ingestion pipeline), query-based connectors [GA] for Oracle/PostgreSQL/MySQL/Teradata; Oracle LogMiner CDC [BETA], PostgreSQL CDC [PREVIEW] flagged; (b) **Lakehouse Federation** read-through (SQL Server, Oracle, PostgreSQL, **Azure Synapse**); (c) JDBC watermark + partitioned reads | (d) ADF copy / SHIR during transition. **SAP**: no Lakeflow Connect SAP connector and no HANA federation — use SAP Business Data Cloud connector if licensed, else keep ADF SAP (ODP/Table) via SHIR landing files → Auto Loader, or a partner tool |
| 3 | SaaS/API | Lakeflow Connect where available (Salesforce, Dynamics 365, ServiceNow, Workday, SharePoint, NetSuite, Google Analytics …); else REST framework on the Python Data Source API with pagination, rate limiting, retries, checkpointing, secrets | Plain job with `requests` for one-off |
| 4 | Streaming | Event Hubs Kafka endpoint with a **UC service credential** (`databricks.serviceCredential`, no SASL secrets) → streaming table, watermarks, late data, exactly-once notes | Kafka direct; Zerobus Ingest for push-based producers (documented) |
| 5 | CDC/SCD | `AUTO CDC` SCD1/SCD2 from feed and `AUTO CDC FROM SNAPSHOT`; imperative idempotent `MERGE` | — |
| 6 | Silver | Cleansing, typing, dedup, conformance; expectations warn/drop/fail; quarantine; YAML rule sets | — |
| 7 | Gold | Star schema, surrogate keys (deterministic hash keys by default; `IDENTITY` documented with its caveats: BIGINT only, non-contiguous, blocks concurrent writes), SCD2 dims, late-arriving dims (inferred members), MVs, metric views (spec 1.1), Power BI guidance (metric views reach Power BI via DirectQuery native `MEASURE()` queries or wrapper views; "publish to Power BI" is [BETA]) | — |
| 8 | Metadata-driven | One generic SDP pipeline generating bronze/silver from `config/sources/*.yml` | Per-source code |
| 9 | Backfill/reprocessing | Parameterized date-range backfill job, selective full refresh, recovery runbook | — |
| 10 | Shared library | `dataplatform` wheel built with **uv**, deployed as bundle artifact | Poetry (documented) |

---

## 7. Migration toolkit (Phase 5)

- **Mapping guides** ADF → Databricks and Synapse → Databricks (tables of construct → equivalent → notes → example file).
- **Phased approach:** assess (Lakebridge Analyzer — supports Synapse, SQL Server, ADF, SSIS — plus inventory scripts) → convert (Lakebridge transpile with `--source-dialect synapse`; BladeBridge/Morpheus output Databricks SQL; the LLM-based Switch converter is experimental and opt-in) → land data (Connect/Auto Loader/hybrid ADF) → Lakehouse Federation read-through of Synapse → parallel run → reconcile → switch Power BI → decommission.
- **Reconciliation:** Lakebridge Reconcile does not list Synapse as a source, so the template ships its own `dataplatform.reconcile` job (row counts, aggregates, column-level hashes, per-wave report) that reads Synapse through Lakehouse Federation. Lakebridge Reconcile config is provided for SQL Server/Oracle sources.
- **T-SQL conversion targets:** SQL scripting [GA] for procedural logic, `CREATE PROCEDURE` (DBR 17+, status to be re-verified in Phase 5), `CREATE TEMPORARY TABLE` (DBR 18.1+/DBSQL, status to be re-verified) or CTEs/temp views, `EXECUTE IMMEDIATE` for dynamic SQL, liquid clustering in place of `DISTRIBUTION`/index hints.
- **Hybrid phase:** ADF calls Databricks jobs via the Databricks Job activity (run-job by ID, managed identity auth); retirement criteria documented.
- **Inventory/wave templates:** CSVs for ADF pipelines, Synapse objects, sources, Power BI datasets, waves; a Markdown wave-plan template; cutover checklist and runbook template.

---

## 8. Governance, operations and CI/CD (Phases 2, 3, 6)

### 8.1 Catalog/schema strategy (recommendation)

| Option | Catalog | Schemas | Use when |
|---|---|---|---|
| **A (recommended)** | `<env>_<domain>` e.g. `prod_sales`, `prod_supply_chain` | `bronze_<source>`, `silver`, `gold` (+ `landing` volumes, `ops`) | Many domain teams, federated ownership, domain-level access & cost attribution |
| B | `<env>_<layer>` e.g. `prod_bronze` | `<domain>_<source>` / `<domain>` | Small central team, layer-based access |
| C | `<domain>` (no env in name), env isolation by workspace binding only | as A | Teams want identical SQL across envs; requires strict bindings |

Plus `<env>_platform` (control tables, audit, observability views, DQ results) and optional `<env>_sandbox`. Country-level access via **row filters** on a `country_code` column driven by a mapping table, not by per-country catalogs.

### 8.2 Other governance items

Groups-as-code: Entra groups arrive through **automatic identity management** (recommended over SCIM; don't mix both) and are referenced by name; Terraform only assigns them to workspaces and grants. Access matrix YAML → Terraform `databricks_grants`. Row filters/column masks: **ABAC policies on governed tags** (`databricks_tag_policy`, `databricks_policy_info`, GA) as the recommended pattern, with table-level SQL UDF filters/masks shown for single-table cases. Data classification (`databricks_data_classification_catalog_config`, GA; auto-tagging [PREVIEW]). Lineage via UC system tables (`system.access.table_lineage`, `column_lineage`).

### 8.3 Observability and cost

`platform-observability` bundle: views over `system.billing.usage` × `system.billing.list_prices` (by tag/job/user), `system.lakeflow.jobs / job_run_timeline / job_task_run_timeline / pipelines / pipeline_update_timeline`, `system.compute.warehouses / warehouse_events`, `system.query.history`, `system.access.audit` [PREVIEW], `system.data_quality_monitoring.table_results`; DQ results from pipeline event logs (published to UC); AI/BI dashboard; SQL alerts → email/Teams/webhook notification destinations (ITSM via webhook). Cost controls: serverless usage policies [PREVIEW] (formerly "budget policies"; `usage_policy_id` on jobs/pipelines), account budgets [PREVIEW], mandatory tags enforced by usage policies + CI conformance check, cluster policies for classic, warehouse auto-stop.

### 8.4 CI/CD

| Stage | Trigger | Steps |
|---|---|---|
| PR | pull request | ruff, sqlfluff, yamllint, JSON-schema check of configs, pytest unit + contract, `bundle validate --strict` for changed bundles (all targets), `terraform plan` for changed layers (comment on PR) |
| Dev | PR (optional) / manual | `bundle deploy -t dev` for changed bundles (CI SP, shared dev) |
| Test | merge to `main` | deploy changed bundles to `test`, run integration tests (`bundle run` + pytest against test catalog) |
| Prod | approval gate | deploy changed bundles to `prod` |
| Terraform | PR: plan; merge: apply `dev` → `test` → approval → `prod` | per layer, per env, environment approvals |

- **Auth (recommended): Entra ID–managed service principals with federated credentials.** One trust per env SP covers Azure and Databricks. GitHub: `azure/login` (OIDC) → Terraform `use_oidc`, Databricks CLI/provider `azure-cli` auth. Azure DevOps: ARM service connection with workload identity federation → `AzureCLI@2` (`useGlobalConfig: true`) → same `azure-cli` auth (the documented ADO route). **Alternative (documented):** Databricks OAuth token federation policies on the SP (`DATABRICKS_AUTH_TYPE=github-oidc` / `azure-devops-oidc`, `databricks_service_principal_federation_policy`) — useful when Databricks is deployed without any Azure permissions. No PATs, no client secrets.
- GitHub note: repos created/renamed after 2026-07-15 use the immutable `sub` claim format; the federated-credential subjects in Terraform are built from variables to handle both.
- **Branching:** trunk-based; short-lived feature branches; `main` protected; releases = promotion of a `main` commit; hotfix = branch from `main` + same pipeline.
- Developer experience: pre-commit, devcontainer, VS Code Databricks extension + Databricks Connect, `justfile` commands (`just setup`, `just lint`, `just test`, `just validate <bundle>`, `just deploy <bundle> dev`, `just new-product`, `just tf-plan <layer> <env>`).

### 8.5 Testing strategy

| Level | Tool | Runs where | What |
|---|---|---|---|
| Unit | pytest + local PySpark | laptop/CI | Pure transformation functions, framework logic, config parsing |
| Contract | pytest + JSON schema | laptop/CI | Source YAML, rule sets, expected table schemas vs. definitions |
| Data quality | pytest + local Spark | laptop/CI | Rule sets classify sample rows as expected |
| Integration | pytest + Databricks Connect + `bundle run` | test workspace | End-to-end reference pipelines against a test catalog with seeded data |

---

## 9. Documentation plan (Phase 7)

- Quickstart (15 min), architecture with Mermaid (environments, networking, UC layout, medallion flow, CI/CD flow).
- **Decision guides** (trees + tables): pipeline vs. job vs. dbt; ST vs. MV vs. view vs. temp view vs. Delta table; Connect vs. Federation vs. Auto Loader vs. JDBC vs. ADF; AUTO CDC vs. MERGE, SCD1 vs. SCD2, feed vs. snapshot; serverless vs. classic vs. all-purpose, warehouse type/size; triggered vs. continuous, schedule vs. file-arrival vs. table-update; liquid clustering vs. partitioning, managed vs. external; Terraform vs. bundles; metadata-driven vs. per-source; catalog/schema strategy.
- How-tos: add source, add table, add environment, add domain/team, onboard user/group, run backfill, migrate one ADF pipeline, migrate one Synapse stored procedure, adopt an existing job.
- Standards, production-readiness checklist, troubleshooting, FAQ, configuration reference, **feature-status register** (every GA/preview claim with date and doc link, so it can be re-verified).

---

## 10. Current-feature verification register

> From official documentation checks (docs.databricks.com, learn.microsoft.com, Terraform registry/GitHub, Lakebridge docs) on 2026-12-05. This becomes `docs/reference/feature-status.md` in Phase 7, with links. "GA (no banner)" = docs page carries no preview label but no explicit GA note was found.

| Area | Item | Status | Template consequence |
|---|---|---|---|
| Bundles | Name "Declarative Automation Bundles" (renamed 2026-03-16); CLI commands unchanged | GA | Use the new name in docs; `databricks bundle …` commands unchanged |
| Bundles | Direct deployment engine; Terraform engine removed in CLI 1.20 | GA | `engine: direct`, CLI ≥ 1.30 pinned |
| Bundles | `workspace.sync_mode` (replaces `presets.source_linked_deployment`) | GA (CLI 1.23); `immutable` mode private preview | Use `sync_mode: overwrite` default |
| Bundles | Python bundle definitions (`databricks-bundles`) | GA | Documented, not used |
| Bundles | `triggers:` list form | BETA | Use classic `trigger:` / `schedule:` |
| Jobs | `environments[].spec.environment_version` (`client` deprecated) | GA | Env version is a variable |
| Jobs | `performance_target` STANDARD / PERFORMANCE_OPTIMIZED | GA | STANDARD for scheduled batch |
| Jobs | `alert_task` (alerts v2), `power_bi_task` | GA / PREVIEW | Alert task used; Power BI task optional, flagged |
| Jobs | `dbt_task` (dbt Core); `dbt_platform_task` replaces `dbt_cloud_task` | GA / PREVIEW | `dbt_task` in optional dbt example |
| Cost | Serverless usage policies (formerly budget policies), `usage_policy_id`; account budgets | PREVIEW | Behind `enable_usage_policies` flag |
| SDP | `pyspark.pipelines` API; `dlt` still works but replaced | GA | `dp` only |
| SDP | `AUTO CDC` (SQL + Python), `AUTO CDC … FROM SNAPSHOT` (SQL + Python) | GA | Used in scenario 5 |
| SDP | `catalog` + `schema` (legacy `target`), default publishing mode, `glob` libraries | GA | Used everywhere |
| SDP | Pipeline `environment` (`environment_version`, `dependencies`) | PREVIEW/BETA (docs inconsistent) | Wheel installed via `environment.dependencies`; flagged |
| SDP | Incremental MV refresh, `REFRESH POLICY` | GA (no banner), serverless only | Serverless pipelines/warehouses for MVs |
| Ingestion | Auto Loader managed file events | GA (no banner) | On by default |
| Ingestion | `addNewColumnsWithTypeWidening` | PREVIEW | Documented, not default |
| Ingestion | Excel format | GA (no banner), DBR 17.1+ | Example with caveat |
| Ingestion | Lakeflow Connect SQL Server, Salesforce, Dynamics 365, ServiceNow, Workday, SharePoint, NetSuite, GA4; query-based DB connectors | GA | Reference config for SQL Server |
| Ingestion | Oracle CDC; PostgreSQL CDC; MySQL CDC | BETA / PREVIEW / PREVIEW | Documented, flagged |
| Ingestion | SAP: no Lakeflow Connect connector; SAP BDC connector (zero-copy) | GA (BDC) | SAP path = BDC or ADF/SHIR files |
| Ingestion | Python Data Source API | GA unconfirmed (no banner; last label PREVIEW) | Used for REST framework, flagged |
| Ingestion | Event Hubs Kafka endpoint + UC service credential | GA | Used in scenario 4 |
| Federation | SQL Server, Azure Synapse, Oracle, PostgreSQL, MySQL; no SAP HANA | GA | Synapse read-through in migration |
| Tables | `CLUSTER BY AUTO`, predictive optimization default for UC managed | GA | Default for new tables |
| Tables | Deletion vectors default varies by workspace setting | — | Set table property explicitly in DDL helpers |
| Semantics | Metric views (spec 1.1); joins between metric views BETA; publish to Power BI BETA | GA (no banner) | Used in gold; Power BI via DirectQuery |
| SQL | SQL scripting | GA (DBR 18 / DBSQL 2025.40) | Primary SP-conversion target |
| SQL | `CREATE PROCEDURE`, `CREATE TEMPORARY TABLE` | UNCONFIRMED status | Shown as options with a status note |
| Terraform | databricks provider 1.146, azurerm 5.16, azapi 2.x | Current | Pins in `versions.tf` |
| Terraform | NCC + PE rules + binding; account network policy + workspace network option | GA | Serverless egress `RESTRICTED_ACCESS` (dry-run first) |
| Terraform | Federation policies, ABAC `databricks_policy_info`, `databricks_tag_policy`, data classification config | GA | Used |
| Terraform | Key Vault-backed secret scope by SP | UNCONFIRMED | SP path + admin fallback |
| Terraform | `databricks_secret_uc` (UC secrets); Key Vault backing | GA / BETA | Documented as future option |
| Identity | Automatic identity management (Entra) | GA, default for new accounts | Recommended; no SCIM |
| Azure | Serverless workspaces (via azapi) | GA (no banner) | Documented option (§3.1) |
| System tables | `system.access.audit` | PREVIEW | Dashboard tile marked |
| Migration | Lakebridge Analyzer/Transpile support Synapse; Reconcile does not list Synapse; Switch converter experimental | — | Own reconcile job for Synapse |

---

## 11. Values and decisions to confirm with the company

| # | Item | Default in template |
|---|---|---|
| 1 | CI tool: GitHub Actions or Azure DevOps | Both built; delete one |
| 2 | Git provider (GitHub / Azure Repos) | — |
| 3 | Azure region(s) and whether multi-region is needed now | `<<FILL_ME>>` single region |
| 4 | Network model: existing hub (firewall) or self-contained spoke with NAT gateway | Self-contained, hub optional |
| 5 | Public access to workspace UI: fully private (front-end PL) or IP access lists | Front-end PL + public disabled in prod |
| 6 | Catalog strategy (§8.1) | Option A |
| 7 | Environments (dev/test/prod? separate uat? per-BU dev workspaces?) | dev/test/prod |
| 8 | Domains/business units for the first waves | `sales`, `supply_chain` examples |
| 9 | Source systems and versions (SAP ECC/S4, SQL Server, Oracle, …) and on-prem connectivity (ExpressRoute/VPN) | — |
| 10 | Identity: Entra ID automatic identity management enabled at account level? Group names? | Automatic identity management |
| 11 | Service principal model: Entra ID–managed vs. Databricks-managed SPs | Entra ID–managed |
| 12 | Customer-managed keys required? | Off |
| 13 | Naming prefix / abbreviations (company or BU code) | `dp` |
| 14 | Mandatory tags (cost center, owner, domain, env, data classification) | 5 tags listed |
| 15 | Alert destinations (Teams webhook, email DLs, ITSM tool) | email + webhook placeholders |
| 16 | Power BI model: Import vs. DirectQuery default; Fabric/Power BI capacity region | Import + DirectQuery for large facts |
| 17 | dbt in scope? | Optional folder |
| 18 | Terraform state subscription and who runs `00-bootstrap` | Platform subscription |
| 19 | Workspace type: VNet-injected (recommended) vs. serverless workspaces for analytics-only BUs (§3.1) | VNet-injected |
| 20 | SAP strategy: SAP Business Data Cloud licensed? Otherwise ADF/SHIR or partner tool during transition | ADF/SHIR files → Auto Loader |
| 21 | Preview features allowed in prod? (usage policies, PostgreSQL/Oracle CDC, Power BI task, …) | Off in prod, on in dev/test |
| 22 | Who can create Key Vault-backed secret scopes (SP vs. platform admin one-off) | SP, admin fallback |
| 23 | Databricks CLI upgrade policy (pin range, who bumps it) | `>=1.30.0, <2.0.0`, Dependabot/Renovate |

---

## 12. Phase plan

| Phase | Output | Exit criteria |
|---|---|---|
| 1 Design | This document | Approved by Data Architect |
| 2 Terraform | `infra/` modules, layers, env compositions, linters | `fmt`, `validate`, `tflint`, `checkov` pass for all layers/envs |
| 3 Bundles + template | `bundles/`, `templates/` | `bundle validate --strict` passes for all targets (with placeholder variables) |
| 4 ETL/ELT + library | `src/`, unit/contract tests | `ruff`, `sqlfluff`, `pytest` (unit, contract, DQ) green |
| 5 Migration | `migration/` | Examples convert; reconciliation unit-tested |
| 6 CI/CD + tests | `.github/`, `.azuredevops/`, `ci/`, integration tests | Pipelines lint (actionlint / ADO schema); scripts tested locally |
| 7 Docs | `docs/`, `mkdocs.yml` | `mkdocs build --strict` passes; all decision guides present |
| 8 Review | Consistency pass | Cross-references valid; config reference covers every variable |

Each phase ends with a summary of what was done and what comes next.

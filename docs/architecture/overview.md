# Architecture overview

The repository builds and runs a lakehouse platform in four parts, separated by owner and by how
often they change, plus the CI/CD that ships all of them. The platform team owns what is shared or
security-relevant; data product teams own what changes with their code. One monorepo keeps the
parts in step, and folder ownership (`.github/CODEOWNERS`) keeps each team's approvals separate.

```mermaid
flowchart LR
  subgraph repo["Repository"]
    infra["infra/ Terraform"]
    src["src/ library and reference code"]
    bundles["bundles/ one bundle per product"]
    migration["migration/ toolkit"]
    ci["ci/ with .github/ or .azuredevops/"]
  end
  subgraph env["Each environment: dev, test, prod"]
    azure["VNet, storage, Key Vault"]
    ws["Workspace and Unity Catalog objects"]
    runs["Jobs, pipelines, dashboards, alerts"]
  end
  infra --> azure
  infra --> ws
  src -->|"wheel and source files"| bundles
  bundles --> runs
  migration -->|"reconciliation bundle"| runs
  ci -->|"plan and apply"| infra
  ci -->|"validate and deploy"| bundles
```

## The four parts

| Part | Folder | What it builds | Owner | Changes | Details |
|---|---|---|---|---|---|
| Infrastructure | `infra/` | Azure network, storage, Key Vault, access connector and logs; the workspace, identities and serverless network; catalogs, schemas, volumes, external locations, grants, compute policies, SQL warehouses, workspace settings | platform team | rarely; layer 30 more often (a domain, a grant) | [infra/README.md](../../infra/README.md) |
| Bundles | `bundles/`, `templates/data-product/` | jobs, pipelines, dashboards and alerts: one bundle per data product, generated from the template | product teams; the shared targets, variables and permissions (`bundles/_shared/`): platform team | with the code | [bundles/README.md](../../bundles/README.md) |
| Library and reference pipelines | `src/` | the `dataplatform` wheel; the reference scenarios, deployed by `bundles/reference` and `bundles/reference-sources` | data platform team | with the patterns | [src/dataplatform/README.md](../../src/dataplatform/README.md), [patterns](../patterns/index.md) |
| Migration toolkit | `migration/` | ADF and Synapse inventories and examples, Lakebridge templates, the reconciliation bundle, the cutover checklist | data platform team, used by the migration team | per wave, for the length of the migration | [migration/README.md](../../migration/README.md) |
| CI/CD | `ci/`, `.github/`, `.azuredevops/` | the scripts every stage runs, and two CI options that call them | platform team | rarely | [ci/README.md](../../ci/README.md) |

Why this split (design §2.1):

- **Infrastructure apart from bundles.** Different owners, change rates, blast radius and
  approvers. Terraform inside each bundle would duplicate shared infrastructure and mix approvers.
- **One bundle per data product** (`bundles/<domain>/<product>`): each team deploys on its own, CI
  deploys only the bundles a change touches, and a broken bundle blocks nobody else.
- **Shared code as a wheel** (`src/dataplatform`): versioned, unit-tested and installed where the
  code runs. Products never copy library code; product-local helpers stay in the product's folder.
- **CI logic in scripts** (`ci/scripts/`): GitHub Actions and Azure DevOps run the same scripts, so
  deleting one CI option loses nothing, and the `justfile` runs them on a laptop.

## Infrastructure layers

Terraform is split into root modules ("layers"), each with its own state per environment. The
values of an environment live in `infra/envs/<env>/` (tfvars and `backend.hcl`, no logic); a new
environment is a new folder. Later layers read the outputs of earlier ones through
`terraform_remote_state`.

| Layer | Builds | Runs as | State |
|---|---|---|---|
| `00-bootstrap` | state storage (one container per environment and one global), three service principals per environment and their federated credentials | a platform administrator, once | local, then migrated |
| `10-azure-foundation` | resource group, VNet and subnets, private DNS, the lake and Unity Catalog storage accounts, Key Vault, access connector, Log Analytics | the environment's Terraform SP | `<env>/10-azure-foundation.tfstate` |
| `15-account-global` | account-wide singletons: metastores you declare (none by default) | the prod Terraform SP | `_global/15-account-global.tfstate` |
| `20-databricks-account` | the workspace, its metastore attachment, service principals and groups in the workspace, the serverless network (NCC, egress policy), usage policies | the environment's Terraform SP (account admin) | `<env>/20-databricks-account.tfstate` |
| `30-databricks-workspace` | storage credential, external locations, catalogs, schemas, landing volumes, grants, connections, the secret scope, cluster policies, SQL warehouses, workspace settings; system schemas and governed tags from prod | the environment's Terraform SP | `<env>/30-databricks-workspace.tfstate` |

The pages on [environments](environments.md), [networking](networking.md) and
[Unity Catalog](unity-catalog.md) describe what the layers build.

## Terraform or bundles

> Slow-changing, platform-owned, shared or security-relevant: Terraform. Workload-owned, changes
> with the code, deployed with the code: bundles. (Design §4.3)

| Terraform (platform team) | Bundles (product teams) |
|---|---|
| Azure resources, the workspace, metastore attachment, NCC and network policy | jobs, pipelines, dashboards and alerts, with their permissions |
| service principals, groups assigned to workspaces | Lakeflow Connect gateway and ingestion pipelines (their Unity Catalog connection: Terraform) |
| storage credentials, external locations, catalogs, the governed schemas, landing volumes | product volumes; personal schemas in dev |
| grants on catalogs, schemas and volumes | `grants:` on bundle volumes and schemas; grants on a product's tables and views through its own SQL task |
| cluster policies, SQL warehouses, secret scopes, usage policies, workspace settings, system schemas | |

Bundles could manage catalogs, external locations, secret scopes and cluster policies, but these
are security boundaries shared by many products, so the conformance check
([check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py)) rejects every
Terraform-owned resource type in a bundle and accepts schemas only in the dev target. The decision
guide [Terraform or bundles](../decisions/terraform-vs-bundles.md) has the full comparison.

## How a change reaches production

```mermaid
flowchart LR
  branch["Branch: your dev copy"] --> pr["Pull request"]
  pr --> checks["CI checks and the dev Terraform plan"]
  checks --> review["Review by code owners"]
  review --> main["Merge to main"]
  main --> test["test: changed bundles, integration suite"]
  test --> approval{"prod approval"}
  approval --> prod["prod: changed bundles"]
  main --> tf["Terraform: dev, test, prod, then global, with approvals"]
```

1. **On a branch** an engineer deploys their own copy to the dev target
   (`uv run just deploy <bundle> <profile>`) and runs the tests locally (`uv run just test`).
2. **The pull request** runs the linters, the unit, contract and data-quality tests, an offline
   `bundle validate --strict` of every bundle and target, and the offline Terraform checks; a
   change to a dev layer is planned and the plan shown on the pull request. The code owners of each
   touched folder review it; `main` accepts nothing else.
3. **The merge to `main`** deploys the changed bundles to test as the test deploy SP and, when the
   reference bundle (or what it uses) changed, runs the integration suite. After the prod approval
   the same bundles deploy to prod. Changed Terraform layers are applied to dev, then planned,
   approved and applied for test, prod and the account-wide layer, in that order.
4. **A hotfix** is a branch from `main` and a pull request like any other.

[CI/CD](cicd.md) explains change detection, approvals and identities; the data inside a product
moves through the [medallion layers](medallion.md).

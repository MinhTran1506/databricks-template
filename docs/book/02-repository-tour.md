# Chapter 2: A tour of the repository

## What you'll learn

- What each top-level folder and root file is for, and which chapter explains it in depth.
- The six bundle roots of the repository, and what each one deploys where.
- Who reviews which folder, and how `.github/CODEOWNERS` enforces it.
- Why the layout looks the way it does, and the alternatives it was chosen over.
- Where every kind of configuration value lives, so you know which file to open.

## The root of the repository

Open the repository and you see eight folders and a handful of files. The files at the root fall
into three groups: what you read, what sets up your environment, and what configures the checks.

| File | Group | What it is for |
|---|---|---|
| `README.md` | read | the overview, the quickstart, the layout table and where to start |
| `CONTRIBUTING.md` | read | the one-page contribution flow: branch, local checks, pull request, what never to commit |
| `PROGRESS.md` | read | the build record: phase status, decisions that override the design spec, first-run checks |
| `pyproject.toml`, `uv.lock` | environment | the uv workspace: every Python tool and its exact version ([Chapter 5](05-python-and-uv.md)) |
| `justfile` | environment | the recipes you run day to day (`uv run just --list`), each calling a script in `ci/scripts/` |
| `.devcontainer/` | environment | a container with Python, Java, the Azure CLI, uv, the Databricks CLI, Terraform and tflint at the CI versions |
| `.pre-commit-config.yaml` | checks | git hooks that run the linters on the files of each commit, and gitleaks against secrets |
| `.editorconfig`, `.gitattributes` | checks | line endings (`* text=auto eol=lf`), indentation, final newlines |
| `.sqlfluff`, `.yamllint.yml`, `.tflint.hcl`, `.checkov.yaml`, `.shellcheckrc` | checks | settings of the SQL, YAML and shell linters that `ci/scripts/lint.sh` runs, and of the Terraform and security linters (TFLint, Checkov) that `ci/scripts/tf-check.sh` runs |
| `mkdocs.yml` | read | the documentation site you are reading |

Two habits follow from this. First, **run every command from the repository root**: the recipes,
the scripts and uv all expect it. Second, when a check fails, its settings are in one of the root
files above, usually with a comment that explains a rule's purpose.

## The folders

```mermaid
flowchart TB
  subgraph platform["Platform team (platform admins)"]
    infra["infra/<br/>Terraform layers and modules"]
    shared["bundles/_shared/<br/>targets, variables, permissions,<br/>resource library"]
    ci["ci/, .github/, .azuredevops/<br/>scripts and pipelines"]
  end
  subgraph dataplat["Data platform team"]
    src["src/<br/>library, reference pipelines and jobs"]
    ref["bundles/reference, reference-sources,<br/>platform-observability"]
    tmpl["templates/data-product/"]
    mig["migration/"]
    tests["tests/, docs/"]
  end
  subgraph product["Product teams"]
    prod["bundles/&lt;domain&gt;/&lt;product&gt;/"]
  end
  infra -->|"terraform apply"| ws["Workspaces dev, test, prod"]
  shared -->|"included by"| prod
  shared -->|"included by"| ref
  src -->|"wheel, synced code"| ref
  tmpl -->|"databricks bundle init"| prod
  prod -->|"bundle deploy"| ws
  ref -->|"bundle deploy"| ws
  mig -->|"reconciliation bundle"| ws
  ci -->|"runs"| infra
  ci -->|"runs"| prod
```

### `infra/`: the platform, as Terraform

```text
infra/
  layers/        00-bootstrap, 10-azure-foundation, 15-account-global,
                 20-databricks-account, 30-databricks-workspace   (root modules)
  modules/       azure/*, account/*, workspace/*, naming          (reusable building blocks)
  envs/          dev/, test/, prod/, _global/                      (values only: tfvars, backend.hcl)
```

Each **layer** is a Terraform root module with its own state, applied in order. Each environment is
a folder of values under `infra/envs/`, with no logic, so adding an environment means adding a
folder. Layer 30 holds the map of business **domains**; each entry becomes a set of catalogs,
schemas, volumes and grants. [Chapter 4](04-infrastructure.md) covers all of it; [infra/README.md](../../infra/README.md)
has the first-time setup.

### `bundles/`: every workload, as Declarative Automation Bundles

```text
bundles/
  _shared/                 targets.yml, variables.yml, permissions.yml, resource-library/
  sales/orders/            the example data product
  reference/               reference scenarios that need no source system; the integration suite
  reference-sources/       reference scenarios that read real sources (JDBC, REST, Event Hubs, Federation)
  platform-observability/  system-table views, data quality collector, dashboard, alerts
```

A **bundle** is a folder with a `databricks.yml` file that declares jobs, pipelines and other
workspace resources as YAML; the Databricks CLI validates and deploys it. Every bundle includes the
three shared files from `_shared/`, so the targets, the common variables and the permissions are
written once. Data products live at `bundles/<domain>/<product>/`, one bundle each. [Chapter 6](06-bundles.md)
explains bundles; [bundles/README.md](../../bundles/README.md) is the reference.

### `src/`: the shared library and the reference code

```text
src/
  dataplatform/            the shared Python library, built as a wheel (Chapter 7)
  pipelines/s01..s08/      reference pipelines, one folder per scenario, each with a README
  jobs/                    Python and SQL jobs: MERGE, JDBC extract, backfill, DQ collector,
                           metric views, seed and reset of the reference data
  config/                  sources/*.yml, quality/*.yml rule sets and their JSON schemas
  dbt/                     the optional dbt project of the reference bundle
```

The scenario folders are the runnable reference implementation of every pattern the platform
supports: files, relational sources, APIs, streaming, change data, silver, gold, metadata-driven
ingestion (Chapters 8 to 10). Their READMEs are the [pattern pages](../patterns/index.md) of this
site. The `reference` and `reference-sources` bundles deploy this code.

!!! warning "Pitfall"
    `src/` belongs to the data platform team. A data product keeps its own code inside its bundle
    folder (`bundles/sales/orders/src/`), and imports shared logic from the `dataplatform` wheel. Do
    not add a product's pipeline under `src/pipelines/`: that folder is for reference patterns,
    deployed to dev and test only.

### `templates/data-product/`: new products start here

A template for `databricks bundle init`. It asks for the domain and product name, the owning groups,
the cost center and data classification, the ingestion pattern and its details, and whether to add
a dashboard or a dbt project, then writes a complete bundle with the standard layout:
`databricks.yml`, resources, a starter pipeline and tests, a README, a CODEOWNERS line and the CI
path entry. `bundles/sales/orders` was generated from it
(`templates/data-product/examples/sales_orders.json` holds its answers). [Chapter 6](06-bundles.md) shows how the
template works and [Chapter 15](15-walkthroughs.md) uses it.

### `migration/`: the toolkit for ADF and Synapse

Inventory templates (CSV) and scripts, an example ADF factory with one pipeline per pattern and its
Databricks equivalent, T-SQL to Databricks SQL examples, Lakebridge configuration, the
reconciliation bundle and the cutover checklist. [Chapter 11](11-migration.md) walks through it;
[migration/README.md](../../migration/README.md) maps the folders to the migration phases.

### `ci/`, `.github/` and `.azuredevops/`: CI/CD

```text
ci/
  scripts/            every check and deployment step, in bash and Python
  bundle-paths.yml    which files trigger which bundle, and where CD deploys it
  versions.env        the pinned versions of the CLI, Terraform, uv, Python, Java and the linters
  tool-checksums.txt  checksums of the downloaded tools
.github/workflows/    ci, cd-bundles, terraform, docs, bundle-bind
.azuredevops/         the same stages as four Azure DevOps pipelines (docs is a job of ci), with templates
```

The CI logic lives in `ci/scripts/`; the GitHub workflows and Azure DevOps pipelines only call
those scripts with the right identity. A company keeps one of the two CI folders and deletes the
other, losing nothing. [Chapter 13](13-cicd-testing.md) covers CI/CD; [ci/README.md](../../ci/README.md) has the setup.

### `tests/`: every kind of test

```text
tests/
  unit/           pure functions, CI scripts, the docs hook (local Spark where needed)
  contract/       configuration files against schemas; cross-file consistency; the docs site
  data_quality/   rule sets classify sample rows as expected
  bundles/        every bundle and target validated against an in-process fake workspace
  integration/    the deployed reference bundle checked end to end (test workspace)
```

`ci/scripts/test.sh` runs them; [Chapter 13](13-cicd-testing.md) explains the testing strategy. Terraform modules carry
their own tests (`*.tftest.hcl`) next to the code, and each data product carries its own tests in
its bundle folder.

### `docs/`: the documentation site

The architecture pages, decision guides, how-to guides, patterns, governance, operations,
standards, the reference and this book. `docs/superpowers/` holds the design spec and the
implementation plans of each phase: the history of decisions, not published on the site. The
READMEs next to the code are rendered as site pages by a hook (`docs/hooks/repository.py`), so each
text has one copy, kept where its code lives.

## The six bundle roots

There is no single `databricks.yml` at the root of the repository. Each bundle has its own, and
`ci/bundle-paths.yml` registers each one with the files that trigger it and the environments CD
deploys it to.

| Bundle (`bundle.name`) | Folder | CD deploys to | Owner | What it holds |
|---|---|---|---|---|
| `sales_orders` | `bundles/sales/orders` | test, prod | sales team | the example data product: file ingestion, bronze to gold, a dashboard |
| `reference` | `bundles/reference` | test (integration suite) | data platform team | scenarios s01, s05 to s09, the dbt job, the Synapse SQL examples, the end-to-end job |
| `reference-sources` | `bundles/reference-sources` | test | data platform team | scenarios s02 to s04, which need a real database, API or Event Hubs namespace |
| `platform-observability` | `bundles/platform-observability` | test, prod | data platform team | views over system tables, the DQ collector, the dashboard and alerts |
| `reconciliation` | `migration/reconciliation` | test, prod | data platform team, used by the migration team | one job per migration wave that compares Synapse with the migrated tables |
| `resource-library` | `bundles/_shared/resource-library` | nowhere | platform team | copy-ready snippets; a bundle only so that CI validates them |

Every bundle is validated for every target on every pull request that touches it. Dev is never
deployed by CD: each engineer deploys a personal dev copy ([Chapter 6](06-bundles.md)).

!!! warning "Pitfall"
    A new bundle that is not in `ci/bundle-paths.yml` is never deployed. The bundle tests still
    validate it, and the registry contract test (`tests/contract/test_ci.py`) fails the pull
    request until it is registered.
    The template writes a `ci-paths.snippet` file into each new product: paste it into
    `ci/bundle-paths.yml`, as the comment at the top of that file says.

## Who reviews what

`.github/CODEOWNERS` names the team that must approve a pull request touching each path. Branch
protection on `main` requires their review.

```text
*                       @<<FILL_ME>>/data-platform
/.github/               @<<FILL_ME>>/platform-admins
/.azuredevops/          @<<FILL_ME>>/platform-admins
/ci/                    @<<FILL_ME>>/platform-admins
/infra/                 @<<FILL_ME>>/platform-admins
/bundles/_shared/       @<<FILL_ME>>/platform-admins
/src/dataplatform/      @<<FILL_ME>>/data-platform
/bundles/sales/orders/  @<<FILL_ME>>/grp-dbx-sales-owners
```

- **The last matching line wins.** A file in `bundles/sales/orders/` matches `*` and its own line;
  only the sales owners review it. Order the file from general to specific.
- **Platform admins own everything that can act as a cloud identity**: CI definitions, CI scripts,
  Terraform and the shared bundle settings. A change there could deploy as a service principal, so
  it needs the team accountable for those identities.
- **Each product adds one line** from the `CODEOWNERS.snippet` the template generates. On Azure
  DevOps, which has no CODEOWNERS file, the same rule is a required-reviewer branch policy per path
  ([ci/README.md](../../ci/README.md)).

## Why the layout looks like this

Every structural choice had an alternative. The design spec (§2.1) records them, and they explain
most of what you see:

| Choice | Why | Alternative, and when it would be right |
|---|---|---|
| `infra/` separate from `bundles/` | different owners, change rates, blast radius and approvers | Terraform inside each bundle: duplicates shared infrastructure and mixes approvers; reasonable only for a single team with one product |
| Terraform as layers × environments | one root module per layer, environments differ by data only; separate state per layer limits what a mistake can destroy | a copy of the HCL per environment (simple, drifts), or Terragrunt (powerful, one more tool to learn) |
| One bundle per data product | teams deploy independently, CI deploys only what changed, one broken bundle blocks nobody else | one bundle for the whole repository: everyone deploys everything |
| Shared code as a wheel | versioned, unit-tested, installed where the code runs; no `%run` chains or `sys.path` tricks | workspace files imported through `sys.path`: acceptable for helpers local to one product |
| Reference code in `src/`, deployed by `bundles/reference` | one runnable, tested copy of every pattern; the same bundle is the integration suite | reference code inside its bundle folder: equivalent, rejected only to keep the requested `src/` layout |
| CI logic in `ci/scripts/` | both CI systems run the same scripts; a laptop runs them too | logic written inline in the pipeline YAML: duplicated across two tools |
| `justfile` rather than a `Makefile` | runs natively on Windows (PowerShell) and on Linux and macOS, installed by uv | `make`: needs WSL or Git Bash on Windows |

The thread through all of them is **ownership**. A folder belongs to one team, changes at one pace
and is deployed by one tool, so a team can work in its folder without stepping on anyone else.

## Where values live

Because nothing in the repository names a company, a first-time adopter fills in values, and an
engineer extending the platform needs to know which file holds which kind of value. This table is
the map; the [configuration reference](../reference/configuration.md) lists every single value and
is generated from the files themselves.

| Kind of value | Where | Read by |
|---|---|---|
| Azure subscription, region, naming prefix of an environment | `infra/envs/<env>/common.tfvars` | every Terraform layer |
| Network, storage, Key Vault settings | `infra/envs/<env>/10-azure-foundation.tfvars` | layer 10 |
| Workspace, identities, usage policies [PUBLIC PREVIEW] | `infra/envs/<env>/20-databricks-account.tfvars` | layer 20 |
| Domains, catalogs, grants, warehouses, connections | `infra/envs/<env>/30-databricks-workspace.tfvars` | layer 30 |
| Where Terraform keeps its state | `infra/envs/<env>/backend.hcl` | `terraform init` |
| Workspace hosts, service principals of each target | `bundles/_shared/targets.yml` (values from layer 30's `bundle_settings` output) | every bundle |
| Common bundle variables and their defaults | `bundles/_shared/variables.yml` | every bundle |
| A product's own values (domain, product, cost center, groups) | the product's `databricks.yml` | that bundle |
| Source definitions and data quality rule sets | `src/config/sources/*.yml`, `src/config/quality/*.yml` | the metadata-driven pipeline, the silver rules |
| Tool versions | `ci/versions.env` | CI, the devcontainer, the recipes |
| Which bundle deploys where | `ci/bundle-paths.yml` | change detection in CI |

To find every value still to fill in:

```bash
grep -rn "<<FILL_ME>>" infra/envs bundles migration src .github .azuredevops
```

!!! warning "Pitfall"
    The configuration reference is generated: never edit `docs/reference/configuration.md` by
    hand. After changing a variable, a tfvars file or a schema, regenerate it with
    `uv run python ci/scripts/config_reference.py --write`; `ci/scripts/lint.sh` fails while it is
    stale.

## Key takeaways

- Eight folders, each with one owner: `infra/` (platform), `bundles/` (shared part: platform;
  products: their teams), `src/`, `templates/`, `migration/`, `tests/` and `docs/` (data platform),
  `ci/` with one CI folder (platform).
- There are six bundle roots, each with its own `databricks.yml`, registered in
  `ci/bundle-paths.yml`; the resource library is validated but never deployed.
- `.github/CODEOWNERS` routes reviews; the last matching line wins, and every product adds its own
  line.
- The layout follows ownership, change rate and blast radius; the design spec (§2.1) records the
  alternatives.
- Values live in tfvars per environment, the shared bundle files, the product's `databricks.yml`,
  `src/config/` and `ci/versions.env`; the configuration reference lists every one.
- Next, [Chapter 3](03-foundations.md) explains the Databricks concepts that the rest of the book
  builds on.

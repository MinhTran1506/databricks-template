# Lakehouse platform

An Azure Databricks lakehouse template on Unity Catalog: the infrastructure as Terraform, every
workload as Declarative Automation Bundles, a shared library and the reference implementations of
the ETL/ELT scenarios, the toolkit for migrating Azure Data Factory and Synapse, and the CI/CD that
deploys them. The recommended option is the default everywhere; each alternative is documented
with when it is the right one.

## Quickstart

From a new laptop to your own copy of the example data product in the dev workspace, in about 15
minutes. Run every command from the repository root.

### 1. Install the prerequisites

| Tool | Version | Needed for |
|---|---|---|
| Git | current | the clone, change detection, the git hooks |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | current | Python 3.12 and every Python tool of `uv.lock`, `just` included |
| bash | 4.4 or newer, on PATH | the recipes call `ci/scripts` (Windows: Git Bash; macOS ships 3.2: `brew install bash`) |
| Java | 17 or 21 | local Spark of the unit tests |
| [Databricks CLI](https://learn.microsoft.com/en-us/azure/databricks/dev-tools/cli/install) | 1.30.0 or newer, below 2.0 | validating and deploying bundles |
| [Terraform](https://developer.hashicorp.com/terraform/install) | 1.11 or newer, below 2.0 | infrastructure work only (`infra/`) |

Or open the repository in its devcontainer (`.devcontainer/`): it brings Python 3.12, Java 21 and
the Azure CLI, installs uv, the Databricks CLI, Terraform and tflint at the versions of
`ci/versions.env`, and runs step 2. The container holds no credentials: sign in after it starts
(step 4).

### 2. Create the environment

```bash
uv sync                 # .venv from uv.lock: the shared library, local Spark, the linters and just
uv run just setup       # the same, frozen, plus the git hooks of .pre-commit-config.yaml
uv run just --list      # the recipes and their arguments
```

### 3. Run what CI runs

```bash
uv run just lint                              # every linter of ci/scripts/lint.sh
uv run just test                              # unit, contract and data-quality tests on local Spark
uv run just validate bundles/sales/orders     # bundle validate --strict of the dev target, offline
```

- `lint` runs every check and lists the failed ones at the end. Its first run downloads the pinned
  Azure Pipelines schema into `.cache/`, so it needs network access once.
- `test` starts a local Spark session (Java 17 or 21). On Windows without `HADOOP_HOME`, the tests
  that write files through Spark (Delta tables, stream checkpoints) are skipped; CI runs them on
  Linux.
- `validate` runs the bundle test of one bundle and target (`tests/bundles/test_bundles.py`)
  against an in-process fake workspace: no profile, no workspace, no sign-in. It uses the CLI that
  `DATABRICKS_CLI` names (a path to the binary), else `databricks` on PATH, and skips when that CLI
  is missing or older than 1.30, so read the result: `1 passed`, not `1 skipped`. A second
  argument picks another target: `uv run just validate bundles/sales/orders prod`.

### 4. Deploy the example product to your dev target

`bundles/sales/orders` reads JSON files from a CRM landing folder into bronze, silver and a daily
gold aggregate. Your copy needs what the platform team sets up once: the dev workspace (the
Terraform layers applied with the values of `infra/envs/dev`), the domain `sales` with source
`crm` in layer 30, the dev workspace URL in `bundles/_shared/targets.yml`
(`targets.dev.workspace.host`, from layer 30's `bundle_settings` output), and your membership of
the domain's engineers group (`grp-dbx-sales-engineers` in the example), which can create schemas
in `dev_sales`. The workspace has no public network access: work from the corporate network or its
VPN.

```bash
databricks auth login --host <workspace-url> --profile <your-profile>
uv run just deploy bundles/sales/orders <your-profile>
```

- `auth login` signs you in with OAuth in the browser and saves the profile under the name you
  choose; `<workspace-url>` is the dev host of `targets.yml`. No personal access tokens.
- `deploy` exports the profile as `DATABRICKS_CONFIG_PROFILE`, validates the bundle (`--strict`
  and the conformance check) and deploys its `dev` target, the only one it can deploy: CI deploys
  test and prod from `main`. It runs `databricks` from PATH, which must be 1.30 or newer.
- Development mode prefixes the job and pipeline names with `[dev <your user name>]`, pauses the
  schedules and writes to personal schemas (`dev_<user>_orders_silver` and so on) that the deploy
  creates.
- From `bundles/sales/orders`, `databricks bundle summary --profile <your-profile>` lists what you
  deployed and `databricks bundle destroy --profile <your-profile>` removes it, personal schemas
  included.

### 5. Read next

- The architecture overview (`docs/architecture/overview.md`): the four parts and who owns what.
- A data product of your own: the template (`templates/data-product/README.md`,
  `uv run just new-product <domain> <your-profile>`) and the patterns (`docs/patterns/index.md`).
- Platform setup from scratch: `infra/README.md` (bootstrap, layer order, manual steps).
- A migration from ADF or Synapse: `docs/migration/index.md`.
- CI/CD and the settings it needs: `ci/README.md`.

## What is where

| Section | What you find there |
|---|---|
| [Architecture](architecture/overview.md) | how the parts fit: [environments](architecture/environments.md), [networking](architecture/networking.md), [Unity Catalog](architecture/unity-catalog.md), [medallion layers](architecture/medallion.md), [CI/CD](architecture/cicd.md) |
| [Decisions](decisions/index.md) | one guide per choice (pipeline or job, ingestion, compute, catalogs, ...): a decision tree, the options compared, what the template does |
| [How-to](how-to/index.md) | step-by-step changes: add a source, table, environment or domain, onboard users, run a backfill, migrate one ADF pipeline or Synapse procedure, adopt a job |
| [Patterns](patterns/index.md) | the ten reference scenarios (s01–s10), each with when to use it and when not |
| [Migration](migration/index.md) | moving ADF and Synapse wave by wave: [ADF to Databricks](migration/adf-mapping.md), [Synapse to Databricks](migration/synapse-mapping.md), [phased approach](migration/phased-approach.md), [reconciliation](migration/reconciliation.md), and the toolkit's own pages |
| [Governance](governance/index.md) | naming, the access model, tagging and classification, lineage |
| [Operations](operations/index.md) | observability, cost controls, runbooks |
| [Standards](standards/index.md) | coding, data quality, documentation, pull requests, production readiness |
| Repository | the READMEs next to the code, rendered as pages: [infrastructure](../infra/README.md), [bundles](../bundles/README.md), [resource library](../bundles/_shared/resource-library/README.md), [data product template](../templates/data-product/README.md), [example product](../bundles/sales/orders/README.md), [platform observability](../bundles/platform-observability/README.md), [shared library](../src/dataplatform/README.md), [CI/CD](../ci/README.md) |
| Reference | [configuration](reference/configuration.md) (every setting and placeholder, generated), [feature status](reference/feature-status.md), [glossary](reference/glossary.md), [troubleshooting](troubleshooting.md), [FAQ](faq.md) |

## About this site

The pages live in `docs/`; the READMEs stay next to their code and the site renders them, so each
text has one copy. Links to repository files work in the repository and on the site, and the build
fails on a link or anchor to nothing (`mkdocs.yml`, `docs/hooks/repository.py`).

```bash
uv run just docs          # mkdocs build --strict, as CI builds it (ci/scripts/docs.sh)
uv run just docs-serve    # preview with live reload on http://127.0.0.1:8000
```

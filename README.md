# Lakehouse platform template

A template monorepo for an Azure Databricks lakehouse on Unity Catalog. It holds the platform
infrastructure as Terraform (`infra/`), every workload as Declarative Automation Bundles
(`bundles/`), a shared Python library and the reference implementations of the ETL/ELT scenarios
(`src/`), a toolkit for migrating Azure Data Factory and Synapse (`migration/`), and CI/CD for
GitHub Actions or Azure DevOps on top of one set of scripts (`ci/`). The recommended option is the
default everywhere and the alternatives are documented. Nothing names a company, workspace or ID:
company values are placeholders (`<<FILL_ME>>`).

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

## Repository layout

| Folder | Owner (`.github/CODEOWNERS`) | What | README |
|---|---|---|---|
| `infra/` | platform admins | Terraform modules and layers 00–30, environment values in `infra/envs/` | [infra/README.md](infra/README.md) |
| `bundles/_shared/` | platform admins | targets, variables and permissions every bundle includes; the resource library | [bundles/README.md](bundles/README.md) |
| `bundles/<domain>/<product>/` | the product's team | one bundle per data product (`bundles/sales/orders` is the example) | [bundles/sales/orders/README.md](bundles/sales/orders/README.md) |
| `bundles/platform-observability/` | data platform team | system-table views, data quality collector, dashboard, alerts | [bundles/platform-observability/README.md](bundles/platform-observability/README.md) |
| `bundles/reference/`, `bundles/reference-sources/` | data platform team | the reference scenarios as deployable bundles; `reference` is also the integration suite | [docs/patterns/index.md](docs/patterns/index.md) |
| `templates/data-product/` | data platform team | the `databricks bundle init` template for new products | [templates/data-product/README.md](templates/data-product/README.md) |
| `src/dataplatform/` | data platform team | the shared library, built as a wheel by every bundle that uses it | [src/dataplatform/README.md](src/dataplatform/README.md) |
| `src/pipelines/`, `src/jobs/`, `src/config/` | data platform team | reference pipelines s01–s08, jobs (MERGE, backfill, extracts), source definitions and rule sets | [src/pipelines/s06_silver/README.md](src/pipelines/s06_silver/README.md) and the other scenario READMEs |
| `migration/` | data platform team | ADF and Synapse inventories, examples, Lakebridge templates, the reconciliation bundle, cutover | [migration/README.md](migration/README.md) |
| `ci/`, `.github/`, `.azuredevops/` | platform admins | the CI scripts and the two CI options that call them | [ci/README.md](ci/README.md) |
| `tests/` | data platform team | unit, contract, data quality, bundle and integration tests (run by `ci/scripts/test.sh`) | none |
| `docs/` | data platform team | the documentation site | [docs/index.md](docs/index.md) |

The owners are the team placeholders of `.github/CODEOWNERS`; the last matching line wins, so every
folder not listed there belongs to the default owner.

## Documentation

The documentation site starts at [docs/index.md](docs/index.md): architecture, decision guides,
how-tos, patterns, migration, governance, operations, standards and the reference. The READMEs
next to the code are pages of the site too (one copy of each text), and every link is checked when
the site builds.

```bash
uv run just docs          # mkdocs build --strict, as CI builds it (ci/scripts/docs.sh)
uv run just docs-serve    # preview with live reload on http://127.0.0.1:8000
```

## Where to start

| You are | Start with | Then |
|---|---|---|
| Platform engineer | [infra/README.md](infra/README.md): bootstrap, the layers in order, the manual steps | [ci/README.md](ci/README.md) (identities, runners, CI settings), [docs/architecture/networking.md](docs/architecture/networking.md) |
| Data engineer | [templates/data-product/README.md](templates/data-product/README.md): a new product | [docs/patterns/index.md](docs/patterns/index.md), [docs/decisions/index.md](docs/decisions/index.md), [bundles/README.md](bundles/README.md) |
| Migration team | [docs/migration/index.md](docs/migration/index.md): phases and guides | [migration/README.md](migration/README.md) (the toolkit) |

## Status

[PROGRESS.md](PROGRESS.md) is the resume point of the build: the status of each phase, the
decisions taken while building (they override the design where the two differ), the follow-ups,
and how to verify the repository locally. The CI workflows and pipelines and the integration suite
have not run yet: they run for the first time when the repository is connected to a CI system and
a workspace ("First CD run" in PROGRESS.md).

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) is the one-page version: branch, local checks, pull request,
reviewers, and what never to commit. The template ships without a `LICENSE` file: the company that
adopts it chooses one.

## Values to fill in

Every company value is a `<<FILL_ME>>` placeholder next to an explanation: workspace URLs,
subscription and application IDs, group names, cost centers, addresses. Replace each one before the
first deployment.

```bash
grep -rn "<<FILL_ME>>" infra/envs bundles migration src .github .azuredevops
```

[docs/reference/configuration.md](docs/reference/configuration.md) lists every file that holds
placeholders and every setting of the template (Terraform variables, bundle variables, the
template's prompts, tool versions, CI variables), generated from the files that define them.

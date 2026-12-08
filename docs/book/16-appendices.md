# Appendices

## What you'll learn

The appendices are for looking things up once you have read the chapters. They collect:

- The commands you run day to day, in one place, with where each is explained.
- The default answer of each design decision, with its decision guide.
- Which file to edit for a given change, including the CI settings.
- The terms this book uses that the [glossary](../reference/glossary.md) does not list.
- The questions newcomers ask most, and the problems they hit most, each with a link to the full answer.
- The gaps and inconsistencies in the repository found while writing this book.

Nothing here is new: every row points to the chapter or page that explains it in full.

## Appendix A: Command cheat sheet

Run every command from the **repository root** unless a row says otherwise. Recipes go through
`uv run` so that they use the locked environment ([Chapter 5](05-python-and-uv.md)).

### The recipes

`uv run just --list` prints them with their arguments. None of them chooses a Databricks profile
for you: the recipes that reach a workspace take the profile as an argument.

| Command | What it does | Explained in |
|---|---|---|
| `uv run just setup` | creates `.venv` from `uv.lock` (`uv sync --frozen`) and installs the git hooks | [Chapter 5](05-python-and-uv.md) |
| `uv run just lint` | every linter CI runs (`ci/scripts/lint.sh`), reporting all failures at the end | [Chapter 13](13-cicd-testing.md) |
| `uv run just test` | unit, contract and data-quality tests on local Spark, then each product's own tests; extra arguments go to pytest (`uv run just test -k jdbc`) | [Chapter 13](13-cicd-testing.md) |
| `uv run just validate <bundle> [target]` | validates one bundle for one target offline, against the fake workspace, with the conformance check; the target defaults to `dev` | [Chapter 6](06-bundles.md) |
| `uv run just deploy <bundle> <your-profile>` | deploys one bundle to **your dev target** (`ci/scripts/bundle-deploy.sh`); there is no target argument | [Chapter 6](06-bundles.md) |
| `uv run just new-product <domain> <your-profile>` | creates a data product from `templates/data-product` in `bundles/<domain>/` | [Chapter 15](15-walkthroughs.md) |
| `uv run just tf-plan <layer> <env>` | plans one Terraform layer of one environment with your Azure CLI login, from inside the VNet | [Chapter 4](04-infrastructure.md) |
| `uv run just integration <stage> <your-profile> <schema prefix>` | one stage (`reset`, `e2e-1`, `e2e-2`, `sql-examples`) of the integration suite on your dev deployment of `bundles/reference`; the prefix is `dev_<user>_reference_` | [Chapter 13](13-cicd-testing.md) |
| `uv run just docs` | the strict build of this site (`ci/scripts/docs.sh`) | [Chapter 13](13-cicd-testing.md) |
| `uv run just docs-serve` | the site with live reload on `http://127.0.0.1:8000` | [Chapter 13](13-cicd-testing.md) |

Before you open a pull request, run what the pull request checks run:

```bash
uv run just lint
uv run just test
uv run just validate bundles/sales/orders test     # and prod, for each bundle you changed
uv run just docs                                   # when you changed docs/ or a README
```

!!! warning "Pitfall"
    Do not run `uv run` inside a bundle folder. A product's `pyproject.toml` is not a member of
    the uv workspace, so uv would create a second, unpinned `.venv` and a `uv.lock` in that folder.
    `uv run just test` already runs every product's tests from the root environment
    ([Chapter 5](05-python-and-uv.md)).

### Scripts you call directly

The recipes cover most of `ci/scripts/`. The full list, with what each script does, is in
[Chapter 13](13-cicd-testing.md#one-set-of-scripts-two-ci-systems). A few you call yourself:

| Command | When |
|---|---|
| `bash ci/scripts/tf-check.sh` | before a Terraform pull request: the offline checks (format, validate, mocked-provider tests, tflint, Checkov) |
| `bash ci/scripts/install-tools.sh --update-checksums` | after you change a version in `ci/versions.env`; commit the new `ci/tool-checksums.txt` and review it like code |
| `uv run python ci/scripts/config_reference.py --write` | after you change a Terraform variable, a bundle variable, a template prompt or a configuration schema; lint fails while the reference is stale |
| `bash ci/scripts/test.sh delta` | the `MERGE` and write tests on local Delta Lake (Linux or the devcontainer; skipped on Windows without `HADOOP_HOME`) |

`ci/scripts/bundle-bind.sh` is the exception: run it through the bundle-bind workflow, which signs
in as the deploy service principal of the target. Run with a personal profile, the binding lands in
your own folder, and the next CI deployment creates a second job ([Chapter 6](06-bundles.md)).

### The Databricks CLI

Sign in once per workspace, then name the profile on every command:

```bash
databricks auth login --host <workspace-url> --profile <your-profile>
databricks auth profiles                                            # the profiles you have
```

These bundle commands run **inside the bundle folder** (they are the CLI, not `uv run`):

```bash
cd bundles/sales/orders
databricks bundle validate --strict --profile <your-profile>        # dev; add -t test / -t prod
databricks bundle plan --profile <your-profile>                     # what deploy would change
databricks bundle deploy --profile <your-profile>                   # dev only, from a laptop
databricks bundle run orders_job --profile <your-profile>           # start a run and wait for it
databricks bundle summary -t dev --profile <your-profile>           # deployed resources and their IDs
databricks bundle destroy --profile <your-profile>                  # remove your dev copy
```

| Command | What it does | Explained in |
|---|---|---|
| `databricks bundle run <job key> -t dev --profile <your-profile> --params name=value` | runs a job with job parameters, such as the s09 `load_date` | [Chapter 15](15-walkthroughs.md) |
| `databricks bundle run <pipeline key> --full-refresh <table> -t dev --profile <your-profile>` | rebuilds one table of a pipeline from its sources | [Chapter 14](14-operations.md) |
| `databricks jobs repair-run <run-id> --rerun-all-failed-tasks --profile <your-profile>` | re-runs only the failed tasks of a job run | [Chapter 14](14-operations.md) |
| `databricks fs cp <file> dbfs:/Volumes/<catalog>/landing/<source>/<folder>/ --profile <your-profile>` | copies a file into a landing volume (the CLI needs the `dbfs:` prefix) | [Chapter 15](15-walkthroughs.md) |
| `databricks pipelines start-update <pipeline-id> --profile <your-profile>` | starts a pipeline, such as a Lakeflow Connect gateway | [Chapter 15](15-walkthroughs.md) |
| `databricks labs lakebridge analyze` and `transpile` | the Lakebridge assessment and SQL conversion | [Chapter 11](11-migration.md) |

!!! warning "Pitfall"
    A full refresh of a streaming table starts it again from what its source still holds. For a
    source that keeps no history (Event Hubs, an API, a change feed), the rows it no longer has are
    lost for good. Read the [runbooks](../operations/runbooks.md) before you run one in test or
    prod ([Chapter 14](14-operations.md)).

## Appendix B: Decision summary

Each design question has a decision guide with the alternatives, a decision tree and when to choose
differently. This table gives the default answer of each one.

| Question | Default in this template | Guide | Chapter |
|---|---|---|---|
| Where does the logic of a data flow live? | serverless Lakeflow Spark Declarative Pipelines, started by a Lakeflow Job; imperative job tasks only for what a pipeline cannot express; dbt optional for the reporting layer | [Pipeline, job or dbt](../decisions/orchestration.md) | [3](03-foundations.md), [9](09-transformation.md) |
| Which kind of dataset? | streaming tables for bronze and the AUTO CDC targets of silver, materialized views for gold, temporary views in between; Unity Catalog views and metric views for read-time logic | [Dataset types](../decisions/dataset-types.md) | [3](03-foundations.md) |
| How does source data reach bronze? | Lakeflow Connect where a connector exists, Auto Loader for files, Lakehouse Federation to read in place, a JDBC watermark job as the last resort, ADF only during the transition | [Ingestion](../decisions/ingestion.md) | [8](08-ingestion.md) |
| How are changes applied to silver? | AUTO CDC in a pipeline, SCD type 1 by default and type 2 where consumers need history; the idempotent `MERGE` of `dataplatform.cdc` for tables no pipeline owns | [Change data and SCD](../decisions/change-data.md) | [9](09-transformation.md) |
| Which compute? | serverless by default, performance mode `STANDARD` for scheduled batch and `PERFORMANCE_OPTIMIZED` where freshness needs it; classic only for what serverless cannot run, under a cluster policy with a `classic_compute_reason` tag | [Compute](../decisions/compute.md) | [3](03-foundations.md) |
| What starts a job? | triggered pipelines started by a job: file arrival for landing folders, table update for downstream products, a schedule for polled sources | [Triggers](../decisions/triggers.md) | [3](03-foundations.md), [9](09-transformation.md) |
| How is a table laid out? | Unity Catalog managed tables with `CLUSTER BY AUTO` and predictive optimization; no partitioning or Z-ORDER | [Table layout](../decisions/table-layout.md) | [3](03-foundations.md) |
| Terraform or a bundle? | slow-changing, shared or security-relevant resources in Terraform; resources that change with the code in bundles | [Terraform or bundles](../decisions/terraform-vs-bundles.md) | [1](01-big-picture.md), [4](04-infrastructure.md) |
| Generic or per-source pipeline code? | the metadata-driven pipeline for sources that follow one pattern; per-source code for anything bespoke | [Metadata-driven or per source](../decisions/metadata-driven.md) | [8](08-ingestion.md) |
| How are catalogs cut? | one catalog per environment and domain (`<env>_<domain>`) with `bronze_<source>`, `silver`, `gold`, `ops` and `landing`; `<env>_platform` for operations | [Catalogs and schemas](../decisions/catalog-strategy.md) | [1](01-big-picture.md) |

## Appendix C: Where values live

[Chapter 2](02-repository-tour.md#where-values-live) maps each kind of value to its file, and the
[configuration reference](../reference/configuration.md) lists every setting with its type and
default. This table starts from the change you want to make.

| To change | Edit | Then |
|---|---|---|
| an environment's subscription, region, naming prefix or company tags | `infra/envs/<env>/common.tfvars` | plan every layer of that environment |
| network, storage or Key Vault settings | `infra/envs/<env>/10-azure-foundation.tfvars` | layer 10 |
| workspace groups, extra service principals (such as the ADF managed identity), serverless egress, usage policies [PUBLIC PREVIEW] | `infra/envs/<env>/20-databricks-account.tfvars` (`workspace_groups`, `additional_service_principals`, `serverless_network_policy`, `usage_policies`) | layer 20 |
| a domain, its sources, its engineer and analyst groups | `domains` in `infra/envs/<env>/30-databricks-workspace.tfvars` | layer 30, then a bundle ([add a domain](../how-to/add-domain.md)) |
| connections, foreign catalogs, external locations, SQL warehouses, cluster policies, the secret scope | `connections`, `foreign_catalogs`, `additional_external_locations`, `sql_warehouses`, `cluster_policies`, `secret_scope` in the layer 30 tfvars | layer 30 |
| a metastore for a new region | `metastores` in `infra/envs/_global/15-account-global.tfvars` | layer 15 |
| the workspace host or the service principals of a bundle target | `bundles/_shared/targets.yml` (values from layer 30's `bundle_settings` output) | every bundle redeploys |
| who may view, run or manage bundle resources | `bundles/_shared/permissions.yml` | every bundle redeploys |
| a shared bundle default (performance mode, serverless environment version, alert pause status) | `bundles/_shared/variables.yml`, or the product's `databricks.yml` per target | the bundles that use it |
| a product's domain, cost center or groups | the product's `databricks.yml` | that bundle |
| which paths redeploy a bundle | `ci/bundle-paths.yml` | change detection |
| who reviews a folder | `.github/CODEOWNERS` (a new product adds its `CODEOWNERS.snippet`) | |
| a data quality rule set or a metadata-driven source | `src/config/quality/*.yml`, `src/config/sources/*.yml` (checked against `src/config/schemas`) | the pipelines that read them |
| a reconciliation wave | `migration/reconciliation/config/waves/*.yml` | the reconciliation bundle |
| the alert recipients and cost thresholds | `notification_emails`, `alert_destination_id`, `daily_cost_threshold`, `untagged_cost_threshold` in `bundles/platform-observability/databricks.yml` | the observability bundle |
| a tool version | `ci/versions.env`, then the checksums | every bundle redeploys (a global path) |
| a status flag | `docs/reference/feature-status.md` and the files of its "Used in" column | |

The CI systems need a few values of their own, none of them secrets:

| CI option | Where | Values |
|---|---|---|
| GitHub Actions | repository and environment variables | `AZURE_CLIENT_ID` (per environment), `AZURE_TENANT_ID`, `DEV_RUNNER_LABELS`, `RELEASE_RUNNER_LABELS`, optional `DOCS_PUBLISH` |
| Azure DevOps | `.azuredevops/templates/variables.yml` | `DEV_POOL`, `RELEASE_POOL`, `SERVICE_CONNECTION_PREFIX` (service connections `sc-<prefix>-tf-<env>` and `sc-<prefix>-deploy-<env>`) |

To find the values still to fill in before a first deployment:

```bash
grep -rn "<<FILL_ME>>" infra/envs bundles migration src .github .azuredevops
```

## Appendix D: Terms the glossary does not list

The [glossary](../reference/glossary.md) defines the terms of this repository, from *bundle* and
*target* to *wave* and *conformance check*. The book also uses these general Databricks and tooling
terms, explained in the chapter named.

| Term | Meaning | Chapter |
|---|---|---|
| Metastore | the top-level container of Unity Catalog; one per region, shared by the workspaces of that region | [1](01-big-picture.md) |
| Managed table | a Unity Catalog table whose files Unity Catalog stores and manages; dropping it removes its data, and predictive optimization maintains it | [3](03-foundations.md) |
| Liquid clustering, `CLUSTER BY AUTO` | the data layout that replaces partitioning and Z-ORDER; with `AUTO`, Databricks chooses the clustering keys from the queries it sees | [3](03-foundations.md) |
| Predictive optimization | Databricks runs maintenance (such as `OPTIMIZE` and `VACUUM`) on managed tables by itself; Terraform enables it on every domain catalog | [3](03-foundations.md) |
| Auto Loader | the `cloudFiles` source that picks up new files in a folder or volume incrementally, remembering which files it has read | [8](08-ingestion.md) |
| Lakehouse Federation | querying an external database in place, through a connection and a foreign catalog, without copying it | [8](08-ingestion.md) |
| Lakeflow Connect | managed ingestion connectors; for a database, an ingestion gateway on classic compute reads the changes and an ingestion pipeline writes them to streaming tables | [8](08-ingestion.md) |
| Serverless compute | compute that Databricks runs and scales for you, for jobs, pipelines and SQL warehouses | [3](03-foundations.md) |
| Performance mode | the `performance_target` of a serverless job: `STANDARD` (lower cost, slower start) or `PERFORMANCE_OPTIMIZED` | [3](03-foundations.md), [14](14-operations.md) |
| Serverless environment version | `environment_version` in a job's `environments`: the Python version and libraries its serverless tasks get | [3](03-foundations.md) |
| SQL warehouse | the compute for SQL statements, dashboards, alerts and Power BI; layer 30 creates serverless warehouses per persona | [3](03-foundations.md) |
| System tables | read-only tables in the `system` catalog, such as billing usage and job and pipeline runs, which the observability views read | [14](14-operations.md) |
| Incremental refresh | a materialized view refresh that processes only what changed; the `planning_information` event of the event log says which technique the refresh used | [14](14-operations.md) |
| Governed tags | account-level tag policies that fix the allowed keys and values of a tag; layer 30 creates them in prod | [12](12-governance-security.md) |
| Row filter, column mask, ABAC | Unity Catalog functions that hide rows or mask column values, and the attribute-based policies that apply them by tag; **documented only** in this repository | [12](12-governance-security.md) |
| Security Reference Architecture (SRA) | Databricks' published baseline for a secure deployment, which the Terraform layers follow with recorded deviations | [4](04-infrastructure.md) |
| uv workspace | the root `pyproject.toml` and its member `src/dataplatform`, sharing one `uv.lock` and one `.venv` | [5](05-python-and-uv.md) |
| `uv.lock`, `--frozen` | the lockfile of exact versions and hashes; `--frozen` installs from it as it is, without checking the project files | [5](05-python-and-uv.md) |
| Dependency group | a named list of development tools in `[dependency-groups]` (such as `dev`, which includes `ci` and `docs`), never installed on Databricks | [5](05-python-and-uv.md) |
| Wheel | the built package of the shared library, which a bundle uploads and installs on serverless compute | [5](05-python-and-uv.md), [7](07-shared-library.md) |
| Presets | settings that a bundle target applies to all its resources, such as a name prefix, tags or paused triggers | [6](06-bundles.md) |
| Direct deployment engine | `bundle.engine: direct`: the CLI deploys a bundle by calling the Databricks APIs itself, without Terraform | [6](06-bundles.md) |
| Workload identity federation (OIDC) | CI signs in with a short-lived token from its own identity provider, exchanged for an Entra token, so no client secret exists | [13](13-cicd-testing.md) |

## Appendix E: Frequently asked questions

The [FAQ](../faq.md) answers each question in full. The short answers:

| Question | Short answer |
|---|---|
| [Why a VNet-injected workspace rather than a serverless workspace?](../faq.md#why-a-vnet-injected-workspace-rather-than-a-serverless-workspace) | The Lakeflow Connect gateway and the classic fallbacks need classic compute in a network you control, and every environment keeps the SRA spoke model. |
| [Why serverless compute by default?](../faq.md#why-serverless-compute-by-default) | No clusters to size or patch, and cost is still attributed per product through the tags of each job and pipeline. |
| [Why Terraform and bundles, not one tool?](../faq.md#why-terraform-and-bundles-not-one-tool) | They own different things: the platform and its security boundaries, and the workloads that change with the code. |
| [Can we add a second region?](../faq.md#can-we-add-a-second-region) | Yes, as a second set of environments, with that region's metastore. |
| [What replaces the Hive metastore and DBFS mounts?](../faq.md#what-replaces-the-hive-metastore-and-dbfs-mounts) | Unity Catalog catalogs and volumes; layer 30 turns legacy DBFS and legacy access off. |
| [Where do secrets live?](../faq.md#where-do-secrets-live) | In each environment's Key Vault, read through the `keyvault` secret scope; CI holds no secrets. |
| [Why is dbt not the default?](../faq.md#why-is-dbt-not-the-default) | Pipelines give streaming tables, AUTO CDC and expectations; dbt stays optional for existing reporting models. |
| [Why do my dev deployments write to personal schemas?](../faq.md#why-do-my-dev-deployments-write-to-personal-schemas) | So that two engineers never overwrite each other's tables. |
| [Can I deploy to test or prod from my laptop?](../faq.md#can-i-deploy-to-test-or-prod-from-my-laptop) | No: CI deploys them from `main`, as the deploy service principal, prod after an approval. |
| [Why does CD deploy what changed since the last successful run?](../faq.md#why-does-cd-deploy-what-changed-since-the-last-successful-run) | So that a failed or rejected run leaves its changes in the next diff. |
| [Why our own reconciliation for Synapse?](../faq.md#why-our-own-reconciliation-for-synapse-rather-than-lakebridge-reconcile) | Synapse is not a supported Lakebridge Reconcile source. |
| [Does the migration switch everything at once?](../faq.md#does-the-migration-switch-everything-at-once) | No, one wave at a time, with ADF calling migrated jobs during the hybrid phase. |

## Appendix F: Troubleshooting highlights

The [troubleshooting page](../troubleshooting.md) has the exact error messages and full fixes.
The problems newcomers hit most:

| Symptom | Usual cause | Fix |
|---|---|---|
| [A script stops with "bash 4.4 or newer required"](../troubleshooting.md#a-script-stops-with-bash-44-or-newer-required) | macOS `/bin/bash` is 3.2 | install bash 4.4 or newer (Homebrew on macOS, Git Bash on Windows) first on `PATH`, or use the devcontainer |
| [Tests skip on Windows without HADOOP_HOME](../troubleshooting.md#unit-tests-are-skipped-on-windows-because-hadoop_home-is-not-set) | local Spark writes files through Hadoop | expected on Windows; CI runs them on Linux, or use the devcontainer |
| [The unit tests fail before the first test](../troubleshooting.md#the-unit-tests-fail-before-the-first-test-because-spark-does-not-start) | no Java 17 or 21 for local Spark | install a JDK 17 or 21 and set `JAVA_HOME` |
| [The bundle tests skip or report an old CLI](../troubleshooting.md#the-bundle-tests-skip-or-report-a-databricks-cli-older-than-1300) | no Databricks CLI, or one older than 1.30.0 | install the version of `ci/versions.env`, or set `DATABRICKS_CLI` |
| [The integration suite skips every test](../troubleshooting.md#the-integration-suite-skips-every-test) | no target and no identity given | deploy `bundles/reference` to dev, then run the stages in order with the recipe, your profile and your schema prefix; the suite never picks a profile |
| [The conformance check fails](../troubleshooting.md#bundle-validate-or-a-deployment-fails-the-conformance-check) | a missing tag, permission or setting of the bundle standard | fix the line it names (`<bundle> [<target>]: <violation>`) |
| [`validate --strict` fails for test or prod](../troubleshooting.md#bundle-validate---strict-fails-for-test-or-prod) | usually a `<<FILL_ME>>` left in `targets.yml` | fill in the target's values |
| [A deployment would delete or recreate resources](../troubleshooting.md#a-deployment-is-refused-because-it-would-delete-or-recreate-resources) | a removed or renamed resource key | not intended: restore the key, or bind the existing object; intended: start CD again with `allow_destructive` (a removed pipeline takes its tables) |
| [A second product's dev deployment fails on a schema](../troubleshooting.md#a-second-products-dev-deployment-fails-on-a-schema) | two bundles declare the same personal schema | keep the product in the schema name, as the template does |
| [Terraform cannot reach the state or the workspace](../troubleshooting.md#terraform-cannot-reach-the-state-storage-or-the-workspace) | the state storage and the workspaces are private | run from the VNet (a self-hosted runner or a machine inside it) |
| [Serverless cannot reach the storage](../troubleshooting.md#serverless-compute-cannot-reach-the-environments-storage) | NCC private endpoints still awaiting approval, or the egress policy denies the destination | approve the endpoints (layer 20 output `ncc_pending_approvals`); add denied destinations to the policy |
| [A re-run of a run of main is refused](../troubleshooting.md#a-re-run-of-a-run-of-main-is-refused) | a re-run would deploy an older commit | start a new run of `main` |
| [Lint says the configuration reference is stale](../troubleshooting.md#lint-fails-the-configuration-reference-is-stale) | a setting changed without regenerating the page | `uv run python ci/scripts/config_reference.py --write` |
| [A pinned checksum is missing](../troubleshooting.md#lint-or-a-tool-install-fails-on-a-missing-pinned-checksum) | a version changed in `ci/versions.env` | `bash ci/scripts/install-tools.sh --update-checksums` |
| [The docs build fails on a link or a page](../troubleshooting.md#the-strict-build-fails-on-a-broken-link-or-anchor) | a broken link or anchor, or a page missing from the nav | fix the link, or add the page to `nav` in `mkdocs.yml` |

## Appendix G: Gaps found while writing this book

While this book was written (December 2026), the repository was checked against its own
documentation and the current Microsoft Learn pages. These items were open at the time; the last
column names the chapter that discusses each one. Remove an item once it is fixed.

### Built, documented only, or not yet run

| Item | Chapter |
|---|---|
| **Built, not yet run** against a workspace: Terraform apply, the CI/CD pipelines, the integration suite, the bundle-bind workflow, Lakebridge and the reconciliation against Synapse. The Delta tests and the tests that write files through local Spark have not run either: they skip on Windows without `HADOOP_HOME`, and CI has not run yet. | [Introduction](00-introduction.md), [13](13-cicd-testing.md) |
| There is no single root `databricks.yml`: six bundle roots, one of them (the resource library) validate-only. | [2](02-repository-tour.md) |
| Lakeflow Connect exists only as resource-library snippets and the template's `lakeflow-connect` pattern, validated and rendered in tests but never deployed. The Federation, JDBC, REST and Event Hubs references need real sources and are outside the integration suite. | [8](08-ingestion.md) |
| Row filters, column masks and ABAC policies are **documented only**; only governed tag policies are built. | [12](12-governance-security.md) |
| No Power BI artefacts (a non-goal of the design); the guidance is in the s07 README and the metric views. | [9](09-transformation.md) |
| Microsoft Learn now describes an integrated CDC architecture for the SQL Server connector (no separate gateway). The template, the resource library and the docs know only the gateway-based one. | [15](15-walkthroughs.md) |
| No table sets `pipelines.reset.allowed = false`, although a full refresh of a bronze table whose source keeps no history loses data. | [14](14-operations.md) |
| The ADF managed identity can be registered by layer 20 (`additional_service_principals`, empty by default), but no bundle grants it `CAN_MANAGE_RUN` on the jobs it calls during the hybrid phase, and no doc says to. | [11](11-migration.md) |

### Documentation that differs from the code or from Microsoft Learn

| Item | Chapter |
|---|---|
| The design specification differs from the repository: five Terraform layers (layer 15), `budget_policy_id` rather than `usage_policy_id`, fewer presets, no `grants` or `uc-volumes` modules. | [4](04-infrastructure.md) |
| `docs/decisions/table-layout.md` says every Python dataset passes `cluster_by_auto=True`; the `sales/orders` bronze and gold and the template's Auto Loader bronze and gold do not. | [3](03-foundations.md) |
| `bundles/README.md` lists three ingestion patterns for a new product; the template offers six. | [6](06-bundles.md) |
| The docstring of `dataplatform.quality.rules` says expectations force a full refresh of a materialized view; Microsoft Learn says such views refresh incrementally, with two exceptions. | [10](10-quality-backfill-reconciliation.md) |
| The migration pages delete the hybrid ADF objects at a wave's cutover; the cutover checklist keeps them for rollback and deletes them at the decommission (the safer rule). | [11](11-migration.md) |
| The Power BI guidance does not mention the 1-hour limit of M2M OAuth with Entra ID managed service principals. | [11](11-migration.md) |
| The `daily_cost` alert sums the whole account (every workspace and region); the operations pages describe it as yesterday's cost. | [14](14-operations.md) |
| The README of `sales/orders`, the template README, `add-domain.md` (step 9) and `migrate-adf-pipeline.md` (step 5) run `uv run --group dev pytest` inside the product folder, which creates a separate, unpinned environment and a `uv.lock` there. | [5](05-python-and-uv.md), [15](15-walkthroughs.md) |
| `ci/README.md`, `.pre-commit-config.yaml` and `.devcontainer/post-create.sh` give the recipes without `uv run`. | [13](13-cicd-testing.md) |
| `src/dataplatform/README.md` finds the library's callers with a `grep` that misses `migration/reconciliation/src`. | [7](07-shared-library.md) |
| The header of `src/config/quality/orders.yml` says the metadata-driven pipeline uses it; no s08 source names `orders`. | [10](10-quality-backfill-reconciliation.md) |
| The dbt job's header and the FAQ list three files to delete when no team uses dbt; the `sqlfluff dbt` lint check, its unit-test assertion and the pre-commit hook must go too. | [9](09-transformation.md) |
| `docs/governance/access-model.md` says a leaked CI token reaches neither prod data nor the run identity; the deploy service principal can deploy code that runs as the run service principal. | [12](12-governance-security.md) |

### Tooling gaps

| Item | Chapter |
|---|---|
| No `.python-version`: uv may pick a newer local interpreter than the Python 3.12 of CI and serverless. | [5](05-python-and-uv.md) |
| Nothing checks that `uv.lock` matches `pyproject.toml` (`uv lock --check`): a pull request that edits a dependency without re-locking passes on the old lock file. | [5](05-python-and-uv.md) |
| The docs test `test_commands_in_the_docs_exist` reads any prose "just" followed by a lowercase word as a recipe name. | none |

## Key takeaways

- Run everything from the repository root through `uv run just`. Pass the profile yourself: no
  recipe chooses one, and laptop deployments go to dev only.
- Each design question has a default and a decision guide. Read the guide before you choose
  differently.
- Values live in a few files: the tfvars of each environment, the shared bundle files, each
  product's `databricks.yml`, the configuration YAML under `src/config`, and `ci/versions.env`. The
  configuration reference is generated from them.
- For a definition, use the glossary and Appendix D. For an error, start with the troubleshooting
  page, which quotes the messages.
- The gaps in Appendix G are known and listed: much of the template is built but not yet run against
  a workspace, so treat the first deployment as its first real test.

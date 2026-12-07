# Glossary

The terms these pages use, with the meaning they have in this repository. Product names follow
the current Databricks names (Declarative Automation Bundles, Lakeflow Jobs, Lakeflow Spark
Declarative Pipelines, Unity Catalog); a former name is given where the old one is still common.

## Repository and deployment

| Term | Meaning here | See |
|---|---|---|
| Bundle | A Declarative Automation Bundle (formerly Databricks Asset Bundle): `databricks.yml`, resource YAML and source code, validated and deployed with `databricks bundle …`. Every job, pipeline, dashboard and alert is deployed by one; nothing is created by hand in test or prod. | [bundles README](../../bundles/README.md) |
| Target | A named deployment of a bundle: `dev` (default), `test` or `prod`, defined once for every bundle in `bundles/_shared/targets.yml` (workspace host, mode, `run_as`, presets). | [targets.yml](../../bundles/_shared/targets.yml) |
| Development mode | `mode: development` of the dev target: names prefixed `[dev <user>]`, schedules and triggers paused, pipelines in development mode, bundle-managed schemas prefixed `dev_<user>_`. | [Targets and identities](../../bundles/README.md#targets-and-identities) |
| Production mode | `mode: production` of test and prod: checks that `run_as` is set, the root path is not shared and the run identity has a permission on the bundle; `bundle validate --strict` (what CI runs) turns these warnings into errors. | [Targets and identities](../../bundles/README.md#targets-and-identities) |
| Data product | What one team owns and deploys on its own: one bundle under `bundles/<domain>/<product>`, generated from the data product template (`uv run just new-product <domain> <profile>`). `bundles/sales/orders` is the generated example. | [data product template](../../templates/data-product/README.md) |
| Domain | A business unit or subject area: a key of `domains` in Terraform layer 30, which creates its catalog `<env>_<domain>` per environment, its schemas, landing volumes and grants. `platform` is mandatory; `reference` holds the reference implementations (dev and test only). | [add a domain](../how-to/add-domain.md) |
| Reference bundles | `bundles/reference` (scenarios s01, s05 to s09 and their jobs) and `bundles/reference-sources` (s02 to s04): one runnable copy of every pattern, deployed to dev and test only; `bundles/reference` is also what the integration suite runs. | [patterns](../patterns/index.md) |
| Resource library | `bundles/_shared/resource-library/`: validated, copy-ready snippets of every resource type and pattern; validated in CI, never deployed. | [resource library](../../bundles/_shared/resource-library/README.md) |
| Shared library | The `dataplatform` Python package in `src/dataplatform`, built into a wheel with uv by each bundle that uses it (bundle artifact) and installed on its jobs and pipelines. | [dataplatform README](../../src/dataplatform/README.md) |
| Personal schemas | The schemas a bundle declares for the dev target (`targets.dev.resources.schemas`); development mode names them `dev_<user>_<product>_<layer>`, so two engineers never write the same table. | [Personal dev schemas](../../bundles/README.md#personal-dev-schemas) |
| Shared dev | Bundles deployed to the dev workspace by the manual CD run (`environment: dev`, any branch) as the dev deploy service principal, in development mode; layer 30 gives it write access in dev (`deploy_access = "write"`). Engineers otherwise deploy their own dev copies. | [ci README](../../ci/README.md) |
| `<<FILL_ME>>` | A value the company supplies (design §11). Each one is explained where it appears and collected in the configuration reference. | [configuration](configuration.md) |

## Environments and identities

| Term | Meaning here | See |
|---|---|---|
| Environment | `dev`, `test` (also UAT) or `prod`: one workspace each, values in `infra/envs/<env>/` (no logic), one bundle target, CI environments of the same name. `_global` holds the account-wide layer 15. | [environments](../architecture/environments.md) |
| Service principals | Three per environment, created by layer 00 with federated credentials and no secrets: the Terraform SP `sp-<prefix>-tf-<env>` plans and applies the environment's layers; the deploy SP `sp-<prefix>-deploy-<env>` deploys bundles and runs the integration checks (no Azure role); the run SP `sp-<prefix>-run-<env>` is the identity jobs and pipelines run as in test and prod (no credential CI can use). | [Identities](../../ci/README.md#identities) |
| `run_as` | The bundle setting that names the identity a deployed job or pipeline runs as: the run SP in test and prod (`run_as.service_principal_name`), the engineer in dev. The conformance check fails a test or prod target without it. | [targets.yml](../../bundles/_shared/targets.yml) |
| Federated credential | A trust between an Entra ID app registration and a CI identity token (a GitHub environment or an Azure DevOps service connection), so CI signs in without a stored secret. | [CI identities](../../infra/README.md#ci-identities) |
| CI environment | A GitHub or Azure DevOps environment that guards an identity: `dev`, `test`, `prod` for bundle deployments, `infra-dev`, `infra-test`, `infra-prod` for Terraform; approvals on `prod`, `infra-test` and `infra-prod`. | [ci README](../../ci/README.md) |
| Runner groups | Self-hosted runners (agent pools on Azure DevOps) in the VNet, split by trust level: dev (pull request plans, dev apply, shared dev) and release (test, prod, account-global, from `main` only); ephemeral. | [Runners](../../ci/README.md#runners) |
| `ci_reads`, `deploy_access`, `engineer_access` | Layer 30 switches: `domains.<d>.ci_reads` lets the deploy SP read a domain for the integration checks (refused in prod); `deploy_access = "write"` gives the dev deploy SP engineer rights for shared dev; `engineer_access` is `write` in dev, read in test and prod. | [Day-2 changes](../../infra/README.md#day-2-changes) |

## Terraform and the platform

| Term | Meaning here | See |
|---|---|---|
| Layer (Terraform) | A root module in `infra/layers/` with one state file per environment, applied in order: `00-bootstrap` (state storage, CI identities; once, by a platform admin), `10-azure-foundation`, `15-account-global` (account-wide), `20-databricks-account`, `30-databricks-workspace`. Not the same as a medallion layer. | [Why layers](../../infra/README.md#why-layers) |
| Module | A reusable building block in `infra/modules/` (naming, azure, account, workspace), with no provider or backend configuration of its own. | [infra README](../../infra/README.md) |
| `manage_shared_objects` | Set in exactly one environment (prod): it manages the metastore-wide objects (system schemas and their grants, governed tags), so several states never fight over them. | [infra README](../../infra/README.md) |
| Access connector | The Azure managed identity Unity Catalog uses to reach an environment's storage; its storage credential and the external locations on it are Terraform's (layer 30). | [unity catalog](../architecture/unity-catalog.md) |
| NCC | Network connectivity configuration: the account-level object that gives serverless compute private endpoints to the environment's storage and, through `ncc_extra_private_endpoint_rules`, to other Azure resources. The storage owner approves each endpoint after layer 20. | [networking](../architecture/networking.md) |
| Serverless egress policy | The network policy that restricts where serverless compute may connect; it starts in dry-run mode (`DRY_RUN`), denied destinations show in `system.access.outbound_network` [PUBLIC PREVIEW], then it is set to `ENFORCED`. | [networking](../architecture/networking.md) |
| Workspace binding | Catalogs are `ISOLATED` and bound to their environment's workspace, so a prod catalog cannot be used from the dev workspace even with a wrong grant. | [unity catalog](../architecture/unity-catalog.md) |
| Secret scope | The Azure Key Vault-backed scope (`keyvault`) layer 30 creates on the environment's secrets vault; secrets themselves live in Key Vault. | [where secrets live](../faq.md#where-do-secrets-live) |
| Usage policy | A serverless usage policy (formerly serverless budget policy) [PUBLIC PREVIEW]: stamps cost tags on serverless usage records. Created by layer 20 (`usage_policies`, off in prod), referenced by a bundle with `budget_policy_id`. | [cost controls](../operations/cost-controls.md) |
| Account budget | A monthly spending alert on the account [PUBLIC PREVIEW], layer 20 `usage_policies.budget`; it alerts, never stops a workload. | [cost controls](../operations/cost-controls.md) |

## Unity Catalog and data layout

| Term | Meaning here | See |
|---|---|---|
| Domain catalog | `<env>_<domain>`, one per environment and domain (catalog strategy option A), plus `<env>_platform` for operational data (observability views, data quality results, reconciliation). | [catalog strategy](../decisions/catalog-strategy.md) |
| Medallion layer | The schemas data moves through: `bronze_<source>` (as delivered, with audit columns), `silver` (cleansed, typed, keyed, validated), `gold` (star schema, aggregates, metric views); plus `landing` (volumes) and `ops` (event logs, run audit tables). | [medallion](../architecture/medallion.md) |
| Landing volume | An external volume `/Volumes/<catalog>/landing/<source>` that layer 30 creates on the environment's landing storage: where files arrive (file drops, ADF during the migration). Products read it (bundle variable `landing_root`); in dev all engineers read the same one. | [variables.yml](../../bundles/_shared/variables.yml) |
| Audit columns | The columns `dataplatform.common.audit` adds to bronze rows: `_ingested_at`, `_source_system`, `_source_file`, `_source_file_modified_at`, `_load_id`, `_record_hash`. | [audit.py](../../src/dataplatform/src/dataplatform/common/audit.py) |
| Connection | A Unity Catalog connection to an external system (layer 30 `connections`): Lakehouse Federation or Lakeflow Connect; its secrets come from Key Vault. | [ingestion](../decisions/ingestion.md) |
| Foreign catalog | A read-only catalog over a connection (Lakehouse Federation), named `<env>_<source>`, for example `<env>_synapse_dw` for Synapse during the migration (layer 30 `foreign_catalogs`). | [phased approach](../migration/phased-approach.md) |
| Service credential | A Unity Catalog credential for a cloud service; s04 reads Event Hubs (Kafka endpoint) with one instead of a SASL secret. | [s04 README](../../src/pipelines/s04_streaming/README.md) |
| Metric view | A Unity Catalog view `WITH METRICS` that defines governed measures over gold tables (`sales_metrics`, applied by `src/jobs/create_metric_views.py`); queried with `MEASURE()`. | [s07 README](../../src/pipelines/s07_gold/README.md) |

## Pipelines and jobs

| Term | Meaning here | See |
|---|---|---|
| Pipeline | A Lakeflow Spark Declarative Pipeline (formerly Delta Live Tables), written with `from pyspark import pipelines as dp` or SQL; serverless and triggered by default. | [orchestration](../decisions/orchestration.md) |
| Job | A Lakeflow Job: tasks (pipeline, Python, SQL file, dashboard, alert, dbt…) with dependencies, triggers, retries and notifications. | [orchestration](../decisions/orchestration.md) |
| Streaming table | A pipeline table that processes each input record once (an append or AUTO CDC target): bronze and keyed silver tables. | [dataset types](../decisions/dataset-types.md) |
| Materialized view | A table holding the result of a batch query, refreshed incrementally on serverless when the engine can, otherwise fully: the gold tables. | [dataset types](../decisions/dataset-types.md) |
| Temporary view | A view inside one pipeline, not published to the catalog, for an intermediate step (for example `s06_order_lines_typed`). | [s06 README](../../src/pipelines/s06_silver/README.md) |
| Flow | The unit of processing that writes into a pipeline target: an append flow, or an AUTO CDC flow. Several flows can write one streaming table. | [s05 README](../../src/pipelines/s05_cdc_scd/README.md) |
| AUTO CDC | Declarative change application (formerly `APPLY CHANGES`): from a change feed (`dp.create_auto_cdc_flow`, `CREATE FLOW … AS AUTO CDC INTO`) or from consecutive snapshots (`dp.create_auto_cdc_from_snapshot_flow`), with keys, a sequence column, deletes and an SCD type. Only its own pipeline writes the target. | [change data](../decisions/change-data.md) |
| SCD 1, SCD 2 | Slowly changing dimension types: type 1 keeps the latest version of each key, type 2 keeps every version with its validity range. | [s05 README](../../src/pipelines/s05_cdc_scd/README.md) |
| Sequence column | The column (`sequence_by`) that orders changes of one key; s05 uses a struct of change time and sequence number so ties sort the same way every time. | [s05 README](../../src/pipelines/s05_cdc_scd/README.md) |
| Event log | The record of a pipeline's updates, flows and expectation results, published as a table in the `ops` schema (`event_log`, required by the conformance check). | [observability](../operations/observability.md) |
| Full refresh | Recomputing a pipeline table from its sources, clearing its state (`databricks bundle run <pipeline> --full-refresh <table>`). | [run a backfill](../how-to/run-backfill.md) |
| Hash key, Unknown member, inferred member | Gold surrogate keys are `xxhash64` of the business key; facts that match no dimension row point at the Unknown member (key -1); a fact for a dimension member not yet delivered gets an inferred member. | [s07 README](../../src/pipelines/s07_gold/README.md) |
| Watermark (JDBC) | The highest change value an incremental JDBC extract has read, stored per target bronze table, so the next run reads only newer rows. | [s02 README](../../src/pipelines/s02_relational/README.md) |
| Backfill window | One date range of a backfill run (`reference_s09_backfill`): planned, logged and replayed window by window. | [s09 backfill](../patterns/s09-backfill.md) |

## Data quality and metadata-driven ingestion

| Term | Meaning here | See |
|---|---|---|
| Expectation | A data quality rule on a pipeline dataset with an action: `warn` keeps and counts the row, `drop` removes it, `fail` stops the update. Expectations belong on streaming tables. | [data quality](../standards/data-quality.md) |
| Rule set | A YAML file of expectations in `src/config/quality/` (schema `src/config/schemas/rule_set.schema.json`), loaded by `dataplatform.quality` and reviewed like code. | [s06 README](../../src/pipelines/s06_silver/README.md) |
| Quarantine | A streaming table of the rows the drop or fail rules rejected, with `_failed_rules` and `_quarantined_at`, so nothing is lost silently. | [s06 README](../../src/pipelines/s06_silver/README.md) |
| Data quality collector | The `dq_collector` job of `bundles/platform-observability`: reads the event logs into expectation results and the views the data quality dashboard shows. | [platform observability](../../bundles/platform-observability/README.md) |
| Metadata-driven source | A YAML source definition in `src/config/sources/` (schema `src/config/schemas/source.schema.json`); the generic s08 pipeline declares its bronze and silver tables. Adding a source is a reviewed YAML file. | [s08 README](../../src/pipelines/s08_metadata_driven/README.md) |

## Migration

| Term | Meaning here | See |
|---|---|---|
| Wave | A slice of the migration (a domain's pipelines, tables and reports) small enough to run in parallel, reconcile and cut over together: a row of `waves.csv`, a copy of `wave-plan.md`, a wave file of the reconciliation bundle. | [phased approach](../migration/phased-approach.md) |
| Reconciliation | Comparing Synapse (through the foreign catalog) with the migrated tables per wave: `counts`, `aggregates`, `column_hashes`, and `rows` when a cheaper check fails; results in `<env>_platform.reconciliation.reconciliation_results`. | [reconciliation](../migration/reconciliation.md) |
| Parallel run | The period both platforms load the same data and reconciliation runs daily, until every table of the wave passes. | [phased approach](../migration/phased-approach.md) |
| Hybrid phase | ADF keeps orchestrating and calls migrated Databricks jobs with the Databricks Job activity until the job can run on its own schedule. | [phased approach](../migration/phased-approach.md) |
| Cutover, hold period | The cutover moves the consumers (Power BI, readers) to the lakehouse; through the hold period ADF keeps loading Synapse so a rollback finds it current. | [cutover checklist](../../migration/cutover/checklist.md) |
| Lakebridge | The Databricks Labs migration toolkit: Analyzer (inventory and complexity), Transpile (T-SQL to Databricks SQL), Reconcile (used here for SQL Server and Oracle sources; Synapse is not a supported Reconcile source). | [Lakebridge README](../../migration/lakebridge/README.md) |

## CI/CD

| Term | Meaning here | See |
|---|---|---|
| Conformance check | `ci/scripts/check_bundle_conformance.py`: checks the resolved bundle (`bundle validate -o json`) against the standard: `run_as` service principal in test and prod, mandatory tags, serverless unless tagged `classic_compute_reason`, `performance_target` on every job with serverless tasks, an event log per pipeline, no Terraform-owned resource types, schemas only in dev. | [troubleshooting](../troubleshooting.md#bundle-validate-or-a-deployment-fails-the-conformance-check) |
| Mandatory tags | `cost_center`, `domain`, `product`, `owner`, `environment`, `data_classification`, set once in `bundles/_shared/targets.yml` (`presets.tags`). | [tagging](../governance/tagging-classification.md) |
| Change detection | What a run covers: `ci/scripts/changes.sh` diffs against the merge base (pull requests) or the commit of the last successful run of `main` (CD, Terraform) and maps files to bundles (registry `ci/bundle-paths.yml`) and Terraform layers. | [Change detection](../../ci/README.md#change-detection) |
| Bundle registry | `ci/bundle-paths.yml`: every bundle with the paths that trigger it and the environments CD deploys it to; a contract test keeps it complete. | [Change detection](../../ci/README.md#change-detection) |
| Integration suite | `tests/integration`, run by `ci/scripts/test.sh integration` in stages (`reset`, `e2e-1`, `e2e-2`, `sql-examples`) against a deployment of `bundles/reference` in test (CD) or your dev target. | [ci README](../../ci/README.md) |
| Destructive deployment | A bundle deployment that deletes or recreates resources: refused unless the CD run is started with `allow_destructive` / `allowDestructive`. | [Destructive deployments](../../ci/README.md#destructive-deployments) |
| Pinned tool checksums | `ci/tool-checksums.txt`: the SHA-256 of every CLI archive CI and the devcontainer install; `install-tools.sh` refuses a different or missing one. | [ci README](../../ci/README.md) |

## Documentation

| Term | Meaning here | See |
|---|---|---|
| Status flag | `[PREVIEW]`, `[PUBLIC PREVIEW]`, `[PRIVATE PREVIEW]`, `[BETA]`, `[EXPERIMENTAL]` or `[STATUS UNCONFIRMED]` next to a feature that is not generally available, where it is used. | [feature status](feature-status.md) |
| Feature-status register | The table of every status claim with its check date and official source, and the files that carry it. | [feature status](feature-status.md) |
| Repository page | A README next to the code, rendered as a page of this site by the documentation hook; links between repository files work on the site and in the repository. | [documentation standard](../standards/documentation.md) |

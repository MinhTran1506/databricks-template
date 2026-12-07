# Naming

Names are derived, not typed. Terraform builds Azure and identity names from a few inputs
([naming module](../../infra/modules/naming/main.tf)), layer 30 names the Unity Catalog objects
after the environment, domain and source, and bundles name their jobs, pipelines and tables after
the domain and product. A name that follows the convention says which environment, domain and
product it belongs to without a lookup, and one environment's objects never collide with
another's.

## The parts of a name

| Part | Rule | Example | Enforced by |
|---|---|---|---|
| `prefix` | 2–5 lowercase letters and digits, starting with a letter; the same in every environment | `dp` (`<<FILL_ME>>`) | [naming module](../../infra/modules/naming/variables.tf) validation |
| `business_unit` | optional, 2–10 lowercase letters and digits; only when several business units get their own Azure resources in one environment | `sales` | naming module validation |
| environment | 2–6 lowercase letters and digits | `dev`, `test`, `prod` | naming module, [uc-domain](../../infra/modules/workspace/uc-domain/variables.tf) validation |
| `location_short` | 2–4 lowercase letters and digits | `weu` | naming module validation |
| `instance` | 2–3 digits; a second copy of an environment side by side | `001` | naming module validation |
| domain | snake_case, starting with a letter, at most 30 characters | `sales`, `supply_chain` | uc-domain validation, template prompt |
| source | snake_case, starting with a letter | `sap`, `crm` | layer 30 `domains` validation, template prompt |
| product | snake_case, starting with a letter | `orders` | template prompt ([schema](../../templates/data-product/databricks_template_schema.json)) |

The values of `prefix`, `business_unit`, `location_short` and `instance` are set once per
environment in `infra/envs/<env>/common.tfvars`.

## Azure resources

The naming module follows the Azure Cloud Adoption Framework abbreviations:

```text
<type>-<prefix>[-<business_unit>]-<environment>-<location_short>-<instance>
```

Storage accounts allow no hyphens and at most 24 characters, so they use the same parts without
hyphens plus a purpose suffix. The module's output preconditions fail the plan when a combination
would exceed an Azure limit, rather than truncating a name that could then collide with another
environment's resource. With `prefix = "dp"`, `dev`, `weu`, `001`:

| Resource | Name |
|---|---|
| resource group | `rg-dp-dev-weu-001` |
| virtual network, subnets | `vnet-dp-dev-weu-001`; `snet-dp-dev-weu-001-dbw-host`, `-dbw-container`, `-pe` |
| network security groups | `nsg-dp-dev-weu-001-dbw`, `nsg-dp-dev-weu-001-pe` |
| NAT gateway, its public IP, route table | `ng-dp-dev-weu-001`, `pip-dp-dev-weu-001-ng`, `rt-dp-dev-weu-001` |
| storage accounts | `stdpdevweu001lake` (landing), `stdpdevweu001uc` (Unity Catalog managed storage), `stdpdevweu001dbw` (the workspace's own storage) |
| Key Vault | `kv-dp-dev-weu-001` (at most 24 characters, checked) |
| access connector, Log Analytics | `dbac-dp-dev-weu-001`, `log-dp-dev-weu-001` |
| workspace, its managed resource group | `dbw-dp-dev-weu-001`, `rg-dp-dev-weu-001-dbw-managed` |
| private endpoints | `pe-dp-dev-weu-001-...` |
| network connectivity configuration, serverless network policy | `ncc-dp-dev-weu-001`, `np-dp-dev-weu-001` |

Layer 00 names the Terraform state with environment `shared`: resource group
`rg-dp-shared-weu-001-tfstate`, storage account `stdpsharedweu001tfst`, one container per
environment (`tfstate-<env>`, plus `tfstate-global`) and state keys `<env>/<layer>.tfstate`.

## Unity Catalog objects

Layer 30 ([main.tf](../../infra/layers/30-databricks-workspace/main.tf)) creates the governed
frame products deploy into; the catalog strategy behind it is design §8.1 option A
([catalogs and schemas](../decisions/catalog-strategy.md)).

| Object | Name | Example |
|---|---|---|
| domain catalog | `<env>_<domain>`, one per entry of `domains` | `prod_sales` |
| platform catalog | `<env>_platform` (the mandatory `platform` domain) | `prod_platform` |
| layer schemas | `bronze_<source>` per source, `silver`, `gold`, `ops`; `landing` when the domain has sources | `prod_sales.bronze_sap` |
| other schemas | `extra_schemas` of the domain; they may not reuse a convention name | `prod_platform.observability` |
| landing volumes | `landing.<source>`, external, at `<landing container>/<catalog>/<source>` | `/Volumes/prod_sales/landing/sap` |
| storage credential | `<env>_access_connector` | `prod_access_connector` |
| external locations | `<env>_uc_managed`, `<env>_landing`, plus `additional_external_locations` | `prod_landing` |
| connections, foreign catalogs | `<env>_<source>` | `prod_synapse`, `prod_synapse_dw` |
| service credentials | `<env>_<purpose>` | `dev_eventhubs_reader` |
| secret scope | `keyvault` in every environment, so code reads `{{secrets/keyvault/<key>}}` without environment logic | `keyvault` |
| SQL warehouses | `<env>-etl` (jobs, SQL tasks), `<env>-adhoc` (dashboards, analysts), optional `<env>-bi` | `prod-etl` |
| cluster policies | by purpose, the same in every environment | `job-classic`, `lakeflow-connect-gateway` |

Bundles find the warehouses and policies by name (`lookup` in
[variables.yml](../../bundles/_shared/variables.yml)), which is why the names must not vary
between environments except for the `<env>` part.

## Tables and columns

| Kind | Name | Example |
|---|---|---|
| reference scenario tables | the scenario number first, so scenarios share one catalog without clashes; the s07 star schema uses `dim_`, `fact_`, `agg_` | `s01_order_lines_csv`, `s06_order_lines`, `s09_sales_by_outlet_day`, `fact_order_lines` |
| product tables | the product name first (`product` "prefixes table, job and pipeline names"); the template generates `<product>` in bronze and silver and `<product>_by_day` in gold | `bronze_crm.orders`, `silver.orders`, `gold.orders_by_day` |
| pipeline event logs | `<product>_pipeline_event_log` (template), `<product>_<pipeline>_event_log` (reference), in the ops schema; the data-quality collector finds them by the `_event_log` suffix | `orders_pipeline_event_log` |
| bundle-managed volumes | `<product>_<purpose>` | `orders_files` |
| columns | the source's names in bronze; snake_case from silver on (`standardize_column_names` in the shared library) | `order_id` |
| audit columns | a leading underscore, added by `add_audit_columns` | `_ingested_at`, `_source_file`, `_load_id` |

## Bundles, jobs and pipelines

| Object | Name | Example |
|---|---|---|
| product bundle folder | `bundles/<domain>/<product>` | `bundles/sales/orders` |
| bundle | `<domain>_<product>`, unique, so deployments never overwrite each other | `sales_orders` |
| jobs, pipelines | `<domain>_<product>`, with a suffix for further resources (`_dbt`, `_gateway`, `_ingestion`); reference: `reference_<scenario>`, reference-sources bundle (product `reference_sources`): `reference_sources_<scenario>` | `sales_orders`, `reference_s09_backfill` |
| resource files | `<name>.<type>.yml` | `orders.pipeline.yml` |
| dev deployments | development mode prefixes job and pipeline names with `[dev <user>]` and bundle-managed schemas with `dev_<user>_` | `dev_<user>_orders_silver` |

Never write the development prefix by hand: the CLI derives `<user>` from the user name. Two
bundles of one domain that declared the same personal schema would claim each other's tables, so
the product is part of every personal schema name, and `tests/bundles` checks that generated
products never collide ([bundles README](../../bundles/README.md#personal-dev-schemas)).

## Identities and CI

| Object | Name | Example |
|---|---|---|
| service principals | `sp-<prefix>[-<business_unit>]-<role>-<env>`, roles `tf`, `deploy`, `run` | `sp-dp-tf-dev`, `sp-dp-deploy-prod`, `sp-dp-run-prod` |
| federated credentials | `ci-<role>-<env>`, roles `terraform` and `deploy` (the run service principal has none) | `ci-terraform-prod`, `ci-deploy-test` |
| Entra ID groups | your directory's names (`<<FILL_ME>>`); the examples use `grp-dbx-<scope>-<role>` | `grp-dbx-platform-admins`, `grp-dbx-sales-engineers`, `grp-dbx-sales-analysts` |
| Unity Catalog owner group | one per environment, its name containing the environment | `grp-dbx-uc-owners-prod` |
| GitHub environments | `<env>` for bundle deployments, `infra-<env>` for Terraform | `prod`, `infra-prod` |
| Azure DevOps service connections | `sc-<prefix>-tf-<env>`, `sc-<prefix>-deploy-<env>` | `sc-dp-deploy-test` |

Group names in bundles and CODEOWNERS are written unquoted, so the template accepts letters,
digits and `. _ @ -` only, no spaces.

## Where the rules are enforced

| Rule | Check | When it fails |
|---|---|---|
| name parts, Azure length limits | naming module validations and output preconditions; [naming.tftest.hcl](../../infra/modules/naming/tests/naming.tftest.hcl) | `terraform plan`, `ci/scripts/tf-check.sh` |
| domain, source and schema names; `extra_schemas` and `extra_volumes` never redefine the convention | [layer 30 variables](../../infra/layers/30-databricks-workspace/variables.tf), uc-domain validations | `terraform plan` |
| one owner group per environment | layer 30 `check "uc_owner_is_environment_specific"` | a warning in the plan |
| domain, product, source and group names of a new product | the template's prompt patterns | `uv run just new-product <domain> <your-profile>` |
| catalogs, external locations, secret scopes, policies, warehouses not in bundles; schemas only in dev | [check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py) | pull requests (`ci/scripts/test.sh bundles`), `bundle-deploy.sh` before each deploy |
| personal schemas unique across bundles | `tests/bundles` | `ci/scripts/test.sh bundles` |

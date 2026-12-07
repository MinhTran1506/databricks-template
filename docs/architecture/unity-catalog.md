# Unity Catalog

Each environment gets one catalog per domain plus a platform catalog, all in the region's
metastore, all created by Terraform layer 30 from the `domains` map of
`infra/envs/<env>/30-databricks-workspace.tfvars`. A domain's catalog holds its landing volumes and
one schema per medallion layer; its data lands in its environment's own storage account. Products
deploy tables into these schemas; they never create catalogs, governed schemas or grants on them.

```mermaid
flowchart TB
  ms[("Metastore of the region")]
  cred["Storage credential prod_access_connector"]
  loc["External locations prod_landing and prod_uc_managed"]
  cred --> loc
  ms --> sales["Catalog prod_sales, bound to the prod workspace"]
  ms --> platform["Catalog prod_platform"]
  loc --> sales
  sales --> landing["landing: volumes crm, sap"]
  sales --> bronze["bronze_crm, bronze_sap"]
  sales --> silver["silver"]
  sales --> gold["gold"]
  sales --> ops["ops: event logs, run audit"]
  platform --> obs["observability"]
  platform --> rec["reconciliation"]
```

## Catalogs

| Catalog | Holds | Environments |
|---|---|---|
| `<env>_<domain>` (`prod_sales`) | one domain's data products: landing volumes, bronze, silver, gold, ops | one per entry of `domains` |
| `<env>_platform` | platform operations: observability views and data quality results, migration reconciliation results; the workspace's default catalog | every environment (`domains` must contain `platform`) |
| `<env>_reference` | the reference scenarios and the integration suite's data | dev and test only |
| `<env>_<source>` (`<env>_synapse_dw`) | foreign catalogs over a Unity Catalog connection (Lakehouse Federation), read in place | where `foreign_catalogs` declares one |

Every domain catalog is created by the
[uc-domain module](../../infra/modules/workspace/uc-domain/main.tf) with:

- **managed storage** under the environment's `uc` storage account (`managed/<catalog>`), so a
  domain's tables and volumes stay in its environment's storage, not in a metastore-wide root;
- **isolation mode `ISOLATED`** and a read-write **workspace binding** to its own workspace;
  `additional_workspace_bindings` binds it elsewhere (for example read-only);
- **predictive optimization** on (`ENABLE`), which also maintains `CLUSTER BY AUTO` tables;
- **tags**: `domain` and the domain's `tags` (for example `data_classification`);
- `force_destroy = false` on the catalog and its schemas: Terraform never drops data.

The catalog-per-environment-and-domain layout is option A of design §8.1; the alternatives
(catalogs per layer, catalogs without the environment) are compared in
[Catalogs and schemas](../decisions/catalog-strategy.md).

## Schemas

| Schema | Created for | Holds |
|---|---|---|
| `bronze_<source>` | each entry of the domain's `sources` | data as received from that source |
| `landing` | domains with at least one source | the landing volumes (no tables) |
| `silver` | every domain | cleansed, conformed tables |
| `gold` | every domain | business-level tables, views and metric views |
| `ops` | every domain | pipeline event logs, run audit, maintenance reports |
| `extra_schemas` | as declared | beyond the convention: `observability` and `reconciliation` in `platform`, `sql_examples` in `reference` |

Source names must be lowercase snake_case (they become schema and volume names), and an extra
schema cannot redefine a convention schema: both are validations of layer 30's `domains`.

## Landing volumes

Each source gets an **external volume** `landing.<source>`, stored at
`<lake landing container>/<catalog>/<source>`, so files arrive at
`/Volumes/<env>_<domain>/landing/<source>/`. Source systems, file drops and ADF copy activities
write there; products only read (`landing_root` in `bundles/_shared/variables.yml`). In dev the
landing volumes are shared by every engineer, not personal. Volumes a product manages itself
(managed volumes) belong to its bundle.

## Storage credentials and external locations

The [uc-storage module](../../infra/modules/workspace/uc-storage/main.tf) creates, per
environment:

| Object | Name | Points to | Notes |
|---|---|---|---|
| storage credential | `<env>_access_connector` | the access connector's managed identity (layer 10) | its identity has roles on this environment's two storage accounts only, so a dev credential cannot read prod storage even with a wrong grant |
| external location | `<env>_uc_managed` | the `managed` container of the `uc` account | holds the catalogs' managed storage roots |
| external location | `<env>_landing` | the `landing` container of the `lake` account | file events on (a Databricks-managed queue), which Auto Loader and file-arrival triggers read instead of listing folders |
| external location | `additional_external_locations` | anything else, for example a legacy ADLS zone during the migration | read-only where `read_only` is set |

The credential and the locations are `ISOLATED` and bound to the environment's workspace, like the
catalogs.

## Ownership and grants

- **Owner**: every catalog, schema, volume, credential and location is owned by the environment's
  UC owner group `groups.uc_owner` (`grp-dbx-uc-owners-<env>`), whose only members are that
  environment's Terraform SP and break-glass administrators. Layer 30 warns when the name does not
  contain the environment code: a shared group would make the dev Terraform SP an owner of prod
  objects.
- **Grants are authoritative** (`databricks_grants`): Terraform's list is the whole list, and a
  `GRANT` made by hand is reverted by the next apply. They are given on the catalog and inherited
  by its schemas, with schema-level grants only where a group reads one layer.
- **Product-level grants** on tables and views belong to the product (a bundle's `grants:` on a
  volume, or a SQL task), not to Terraform.

| Principal | Catalog privileges (layer 30) | dev | test | prod |
|---|---|---|---|---|
| run SP | read and write: `USE_CATALOG`, `USE_SCHEMA`, `SELECT`, `MODIFY`, `CREATE_TABLE`, `CREATE_MATERIALIZED_VIEW`, `CREATE_FUNCTION`, `CREATE_VOLUME`, `EXECUTE`, `READ_VOLUME`, `WRITE_VOLUME` | yes | yes | yes |
| deploy SP | names only: `USE_CATALOG`, `USE_SCHEMA`, `BROWSE` | engineers' write privileges (`deploy_access = "write"`) | names, plus `SELECT`, `EXECUTE`, `READ_VOLUME` on `ci_reads` domains | names only |
| domain `engineers_group` | `engineer_access`: write (the run SP's privileges plus `CREATE_SCHEMA` and `BROWSE`) or read (`USE_CATALOG`, `USE_SCHEMA`, `SELECT`, `EXECUTE`, `READ_VOLUME`, `BROWSE`) | write | read | read |
| domain `analysts_group` | `USE_CATALOG`, `BROWSE` on the catalog; `USE_SCHEMA`, `SELECT`, `EXECUTE` on `gold` | yes | yes | yes |
| others | `extra_catalog_grants` | as declared | as declared | as declared |

`ci_reads` is refused in prod and `deploy_access = "write"` outside dev (validations of layer 30).
The groups, service principals and how a person gets access are in the
[access model](../governance/access-model.md).

## Personal schemas in dev

In dev every engineer writes to schemas of their own, so two people never overwrite each other's
tables. A bundle declares them under `targets.dev.resources.schemas`, and development mode names
them `dev_<user>_<product>_<layer>` (for example `dev_<user>_orders_silver` in `dev_sales`); the
first deploy creates them and `databricks bundle destroy` drops them. Engineers can do this because
their dev catalog grants include `CREATE_SCHEMA`. In test and prod the schema variables keep their
defaults (`silver`, `gold`, `ops`, `bronze_<source>`), the schemas Terraform created, and the
conformance check refuses any schema a bundle declares there
([bundles/README.md](../../bundles/README.md#personal-dev-schemas)).

## Metastore-wide objects

System schemas (with `USE_CATALOG`, `USE_SCHEMA` and `SELECT` for the prod run SP and the prod
`system_table_readers`, which list the test run SP, the dev deploy SP and the dev engineers of
platform-observability; not authoritative) and governed tags (`governed_tags`: the allowed values of
`data_classification` and `domain`) exist once per metastore, so only the environment with
`manage_shared_objects = true` (prod) manages them.

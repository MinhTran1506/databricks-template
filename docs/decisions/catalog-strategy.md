# Catalogs and schemas

**Question.** How are Unity Catalog catalogs and schemas cut: one catalog per environment and domain
(option A), per environment and medallion layer (B), or per domain without the environment in the
name (C)?

**Recommendation.** Option A (design §8.1): catalogs `<env>_<domain>` such as `prod_sales`, with the
schemas `bronze_<source>`, `silver`, `gold` and `ops`, plus `landing` for the source volumes; and
`<env>_platform` for platform operations. Each catalog is isolated and bound to its environment's
workspace. Country-level access is a row filter on a `country_code` column, not a catalog per
country.

## Decision tree

```mermaid
flowchart TD
    Q1{"Do several domain teams own their data, with access and cost per domain?"}
    Q1 -->|yes| A["Option A: env_domain catalogs"]
    Q1 -->|no| Q2{"One central team that grants access per layer?"}
    Q2 -->|yes| B["Option B: env_layer catalogs"]
    Q2 -->|no| Q3{"Must SQL be identical in every environment, with environments in separate metastores?"}
    Q3 -->|yes| C["Option C: domain catalogs, no env in the name"]
    Q3 -->|no| A
```

## Options compared

| Option | Use when | Avoid when | Status |
|---|---|---|---|
| **A: `<env>_<domain>`** (recommended, built); schemas `bronze_<source>`, `silver`, `gold`, `ops`, `landing` | many domain teams and federated ownership: the catalog is the unit of ownership, access, workspace binding and cost attribution | one small central team that wants access by layer, where B has fewer grants | GA |
| **B: `<env>_<layer>`** (for example `prod_bronze`); schemas `<domain>_<source>` or `<domain>` | a small central team; access granted per layer | many domains: grants multiply per schema, and ownership and cost per domain need tags instead of catalogs | GA |
| **C: `<domain>`**, environments isolated by workspace binding only; schemas as A | teams want identical SQL in every environment, and each environment has its own metastore (another region or account) | dev, test and prod in one region and account, as here: one metastore serves the region, and catalog names are unique in a metastore | GA |

Next to the domain catalogs: `<env>_platform` (observability views, reconciliation results, data
quality results; mandatory in layer 30), `<env>_reference` (reference scenarios, dev and test only),
foreign catalogs `<env>_<source>` (Lakehouse Federation, for example `<env>_synapse_dw`) and an
optional `<env>_sandbox` (not created by default).

## In this template

- **Layer 30 builds option A.** Each entry of the `domains` map in
  [the dev tfvars](../../infra/envs/dev/30-databricks-workspace.tfvars) (`platform`, `sales`,
  `reference`) becomes a catalog through the
  [uc-domain module](../../infra/modules/workspace/uc-domain/main.tf): name
  `<environment>_<domain>`, `isolation_mode = "ISOLATED"`, a read-write binding to the environment's
  workspace, managed storage under the environment's storage account, predictive optimization on,
  authoritative grants. [Layer 30](../../infra/layers/30-databricks-workspace/main.tf) derives the
  schemas from the domain's `sources` (`bronze_<source>` and a `landing.<source>` external volume
  per source) and adds `silver`, `gold` and `ops`; `extra_schemas` adds others.
- **Grants follow the layout.** Engineers of the domain get the catalog-level privileges, analysts
  `USE_CATALOG` on the catalog and `SELECT` on `gold` only; the run service principal writes, the
  deploy service principal sees names. See [Access model](../governance/access-model.md).
- **Bundles follow the convention.** The `catalog` variable defaults to
  `${bundle.target}_${var.domain}` and the schema variables to `silver`, `gold`, `ops`
  ([variables.yml](../../bundles/_shared/variables.yml)). In dev, each engineer writes to personal
  schemas `dev_<user>_<product>_<layer>` in the same catalog
  ([bundles README](../../bundles/README.md#personal-dev-schemas)).
- **Every pipeline publishes its event log** to the domain's `ops` schema, where the
  platform-observability collector finds it.

**Switching to B or C.** The uc-domain module accepts a `catalog_name` override for that purpose;
layer 30 does not pass one, and the bundle variables and the data product template assume option A.
A switch therefore changes layer 30, [variables.yml](../../bundles/_shared/variables.yml) and the
[template](../../templates/data-product/README.md) together. Option B also changes the module's
shape (one catalog per layer holding every domain's schemas); option C needs a metastore per
environment.

## Costs and pitfalls

- **Bindings are the boundary.** A prod catalog is usable only from the prod workspace, even for a
  user who holds grants on it: there is no "query prod from dev".
- **Cost by domain** comes from the mandatory tags of jobs and pipelines (`domain`, `product`,
  `cost_center`): serverless usage records carry only the usage policy's tags ([PUBLIC PREVIEW]), so
  the cost views take them from the job or pipeline in `system.lakeflow`; the catalog's own tags
  (`domain`, `data_classification`) serve governance. See
  [Tagging and classification](../governance/tagging-classification.md).
- **A new domain** is a map entry in layer 30, applied before its first bundle deploy
  ([Add a domain or team](../how-to/add-domain.md)).
- **Catalogs are not dropped by Terraform** while they hold data (`force_destroy = false`).

## Related

- [Unity Catalog](../architecture/unity-catalog.md), [Naming](../governance/naming.md),
  [Terraform or bundles](terraform-vs-bundles.md), [Table layout](table-layout.md)
- Official documentation:
  [create a metastore (one per region)](https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/create-metastore)

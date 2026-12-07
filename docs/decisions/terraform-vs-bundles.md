# Terraform or bundles

**Question.** Which tool creates a given resource: Terraform (`infra/`, run by the platform team) or
a Declarative Automation Bundle (`bundles/`, deployed with a product's code)?

**Recommendation.** The rule of thumb of design §4.3: slow-changing, platform-owned, shared or
security-relevant resources belong to **Terraform**; workload-owned resources that change with the
code and deploy with it belong to **bundles**. Bundles can manage catalogs, external locations,
secret scopes and cluster policies with the direct engine; this template keeps them in Terraform
because they are security boundaries shared across products, and a CI check rejects them in
bundles.

## Decision tree

```mermaid
flowchart TD
    Q1{"Is it a security boundary or shared by several products?"}
    Q1 -->|"yes: storage, identities, catalogs, connections, policies, warehouses, secret scopes"| TF["Terraform"]
    Q1 -->|no| Q2{"Does it change with a product's code and deploy with it?"}
    Q2 -->|"yes: jobs, pipelines, dashboards, alerts"| B["Bundle"]
    Q2 -->|no| Q3{"Which object is it?"}
    Q3 -->|"governed layer schema, landing volume, grant on a catalog or schema"| TF
    Q3 -->|"personal dev schema, product volume, grants on them"| B
    Q3 -->|"grant on a product table or view"| SQL["SQL task in the product's bundle"]
```

## Options compared

| Option | Use when | Avoid when | Status |
|---|---|---|---|
| **Terraform** (`infra/`, layers 00 to 30) | Azure network, storage, Key Vault, access connector; the workspace, metastore assignment, network connectivity configuration; groups, service principals; storage credentials, external locations; catalogs, layer schemas, landing volumes; grants on catalogs and schemas; cluster policies, SQL warehouses, secret scopes; Unity Catalog connections and service credentials; workspace settings, system schemas | product workloads: a Terraform apply for every job change mixes approvers, state and blast radius | GA |
| **Bundles** (`bundles/`) | jobs, pipelines (Lakeflow Connect gateway and ingestion pipelines included), dashboards, alerts and their permissions; product volumes (managed); personal dev schemas; `grants:` on the bundle's schemas and volumes; grants on a product's own tables and views through a SQL task (none in the template) | catalogs, external locations, secret scopes, secrets, cluster policies, SQL warehouses, clusters, instance pools: the conformance check rejects them; shared schemas in test and prod | GA |
| **Python bundle definitions** (`databricks-bundles`) | many similar resources generated from code | tables generated inside one pipeline: the metadata-driven pipeline needs no generated resources ([Metadata-driven or per source](metadata-driven.md)) | GA |

The full ownership table:

| Resource | Owner | Tool |
|---|---|---|
| Resource groups, network, storage, Key Vault, access connector | Platform | Terraform |
| Workspace, metastore assignment, network connectivity configuration, network policy | Platform | Terraform |
| Groups (synced from Entra ID), service principals, workspace assignment | Platform | Terraform |
| Storage credentials, external locations | Platform | Terraform |
| Catalogs | Platform | Terraform |
| Schemas | Platform (layer schemas); product team (personal dev schemas) | Terraform; bundle in dev only |
| Landing volumes (external) | Platform | Terraform |
| Product volumes (managed) | Product team | Bundle |
| Grants on catalogs and schemas | Platform | Terraform |
| Grants on product volumes and personal dev schemas | Product team | Bundle (`grants:`) |
| Grants on product tables and views | Product team | SQL task of the product (none in the template) |
| Cluster policies, SQL warehouses, secret scopes | Platform | Terraform |
| Usage policies, workspace settings, system schemas | Platform | Terraform |
| Jobs, pipelines, dashboards, alerts and their permissions | Product team | Bundle |
| Lakeflow Connect gateway and ingestion pipelines | Product team | Bundle (the connection in Terraform) |
| Unity Catalog connections, service credentials | Platform | Terraform |

## In this template

- **The check.** [check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py) reads
  `databricks bundle validate -o json` per target and fails a bundle that declares a
  Terraform-owned type (`TERRAFORM_OWNED`: catalogs, external locations, secret scopes, secrets,
  cluster policies, SQL warehouses, clusters, instance pools), creates schemas outside dev, lacks a
  mandatory tag or an event log, or uses classic compute without `classic_compute_reason`.
  Pull requests run it offline with `ci/scripts/test.sh bundles` (`tests/bundles`, an in-process
  fake workspace); [bundle-deploy.sh](../../ci/scripts/bundle-deploy.sh) runs it with
  `validate --strict` before every deploy, and
  [bundle-validate.sh](../../ci/scripts/bundle-validate.sh) against a real workspace, by hand. The
  offline test of one bundle and target:

  ```bash
  uv run just validate bundles/sales/orders prod
  ```

- **Terraform side.** Layer 30 creates the governed frame products deploy into: catalogs, schemas,
  landing volumes and grants (`domains` map,
  [uc-domain module](../../infra/modules/workspace/uc-domain/main.tf)), connections, secret
  scopes, cluster policies and warehouses
  (layer 30, [main.tf](../../infra/layers/30-databricks-workspace/main.tf)). Its outputs feed the
  bundles: `terraform output bundle_settings` gives the hosts and service principals of
  [targets.yml](../../bundles/_shared/targets.yml); see the [infra README](../../infra/README.md).
- **Bundle side.** Bundles look up Terraform's objects by name (warehouse `<env>-etl`, policy
  `job-classic`) and use the convention names of
  [variables.yml](../../bundles/_shared/variables.yml) (catalog `<target>_<domain>`, schemas
  `silver`, `gold`, `ops`). In dev they declare personal
  schemas under `targets.dev.resources.schemas`
  ([bundles README](../../bundles/README.md#personal-dev-schemas)). The
  [managed volume snippet](../../bundles/_shared/resource-library/resources/managed_volume.volume.yml)
  shows a product volume with grants.
- **Order.** A new domain is a layer 30 change applied before the product's first deploy
  ([Add a domain or team](../how-to/add-domain.md)).

## Related Terraform choices

`infra/` makes three more choices with documented alternatives:

| Built | Alternative | When the alternative is right |
|---|---|---|
| One Databricks provider per layer: account-level in layers 15 and 20, workspace-level in layer 30 (the SRA pattern) | the unified `provider_config { workspace_id }` style on resources (design §4.1) | many workspaces managed from one root module; the explicit providers are easier to read and debug |
| State in Azure Storage (`azurerm` backend, Entra ID auth, blob locking; layer 00) | HCP Terraform or Terraform Enterprise | the company already runs Terraform there and accepts the extra service |
| Entra ID service principals with federated credentials, one trust per environment for Azure and Databricks ([CI identities](../../ci/README.md#identities)) | Databricks OAuth token federation policies on the service principal (`DATABRICKS_AUTH_TYPE=github-oidc` or `azure-devops-oidc`, design §8.4) | Databricks is deployed without any Azure permissions |

Per-environment copies of the HCL and Terragrunt were considered for the layout (design §2.1):
layers times environments keep one root module per layer, with environments differing only in
`infra/envs/` values.

## Related

- [Catalogs and schemas](catalog-strategy.md), [Compute](compute.md)
- [Overview](../architecture/overview.md), [Bundles](../../bundles/README.md),
  [Infrastructure](../../infra/README.md)

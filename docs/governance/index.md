# Governance

Governance here is the frame that products deploy into, not a review step after them. Terraform
owns the governed objects: identities, workspace assignments, catalogs, schemas, volumes, grants,
tag policies and workspace settings. Bundles own the products and can only add what the frame
allows: CI rejects a bundle that declares a catalog, misses a mandatory tag or runs as a person in
test or prod. The design behind it is §8.1 (catalog strategy) and §8.2 (other governance items);
[Terraform or bundles](../decisions/terraform-vs-bundles.md) explains the split.

| Page | Covers | Implemented in |
|---|---|---|
| [Naming](naming.md) | the parts of a name; Azure, Unity Catalog, bundle, table and identity names; where each rule is enforced | [naming module](../../infra/modules/naming/main.tf), layer 30, `bundles/_shared`, the data product template |
| [Access model](access-model.md) | Entra ID groups, the three service principals per environment, Unity Catalog grants and ownership, bundle permissions and `run_as`, row filters and column masks | layers 00, 20 and 30, [permissions.yml](../../bundles/_shared/permissions.yml), [targets.yml](../../bundles/_shared/targets.yml) |
| [Tagging and classification](tagging-classification.md) | the mandatory tags, where they are set and checked, governed tags, data classification | `presets.tags`, [check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py), layers 10 to 30 |
| [Lineage](lineage.md) | what Unity Catalog captures, who sees it, queries for a data product, pipeline event logs | Unity Catalog; system schemas from layer 30, event logs from every pipeline |

## What is implemented

| Design item | Status | Where |
|---|---|---|
| a catalog per environment and domain, layer schemas inside (§8.1 option A) | implemented | layer 30 `domains`, [uc-domain](../../infra/modules/workspace/uc-domain/main.tf); [catalog strategy](../decisions/catalog-strategy.md) |
| catalogs bound to their environment's workspace | implemented | uc-domain (`ISOLATED`, workspace bindings) |
| groups from Entra ID through automatic identity management, referenced by name | implemented; enabling automatic identity management is an account setting, a prerequisite of the [infrastructure](../../infra/README.md) | layer 20 `workspace_groups` |
| grants as code (`databricks_grants`) | implemented, derived from the `domains` map and the privilege sets of layer 30 rather than from a separate access matrix file | [layer 30 main.tf](../../infra/layers/30-databricks-workspace/main.tf) |
| mandatory tags | implemented and checked in CI | `presets.tags`, conformance check |
| governed tags (`databricks_tag_policy`) | implemented, managed from prod | layer 30 `governed_tags` |
| lineage through the system tables | available: the `access` schema is enabled from prod; no lineage view is built | [system-schemas](../../infra/modules/workspace/system-schemas/main.tf) |
| row filters and column masks: ABAC policies on governed tags, SQL functions for single tables, country filters from a mapping table | documented only | [access model](access-model.md#row-filters-and-column-masks) |
| data classification (`databricks_data_classification_catalog_config`) and its automatic tagging | documented only | [tagging and classification](tagging-classification.md#data-classification) |

## Day-to-day tasks

| Task | Guide |
|---|---|
| give a person or a team access | [Onboard users](../how-to/onboard-users.md) |
| add a domain: catalog, groups, governed tag value | [Add a domain](../how-to/add-domain.md) |
| add a source system: bronze schema, landing volume, connection | [Add a source](../how-to/add-source.md) |
| find who reads a table before changing it | [Lineage](lineage.md#query-the-lineage-of-a-data-product) |
| find cost without an owner | [Tagging and classification](tagging-classification.md#how-tags-are-checked), [cost controls](../operations/cost-controls.md) |

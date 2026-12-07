# Tagging and classification

Tags do three jobs here: they charge cost back (`cost_center`, `domain`, `product`), they say who
answers for a resource (`owner`, `domain`, `product`), and they say how sensitive its data is
(`data_classification`), which access policies can act on. The values come from configuration, never
from typing them in the UI, and CI refuses a job or pipeline without them.

## The mandatory tags

Every job and pipeline of every bundle carries six tags, set once for all bundles in
[targets.yml](../../bundles/_shared/targets.yml) (`presets.tags`) from the bundle's variables:

| Tag | Meaning | Value from | Example |
|---|---|---|---|
| `cost_center` | who pays for the compute | `var.cost_center`, per product (`<<FILL_ME>>`) | `CC-0000` |
| `domain` | owning domain; a key of layer 30 `domains`, it also selects the catalog | `var.domain` | `sales` |
| `product` | the data product | `var.product` | `orders` |
| `owner` | Entra ID group accountable for the product | `var.owner_group` | `grp-dbx-sales-engineers` |
| `environment` | the deployment target | `${bundle.target}` | `prod` |
| `data_classification` | the highest class of data the product handles | `var.data_classification` | `confidential` |

These are the design's mandatory tags (§11 item 14: cost center, owner, domain, environment, data
classification) plus `product`, which charge-back per product needs. A job on classic compute also
needs `classic_compute_reason`, which says why serverless does not fit
([compute decision](../decisions/compute.md)).

`data_classification` takes one of four values, the same everywhere: `public`, `internal`,
`confidential`, `restricted`. Your data protection policy defines what each class means and which
controls it needs (`<<FILL_ME>>`).

## Where tags are set and where they land

| Resource | Tags | Set by | Visible in |
|---|---|---|---|
| jobs and pipelines | the six mandatory tags | bundles, `presets.tags` | the Jobs & Pipelines list, `system.lakeflow.jobs` and `system.lakeflow.pipelines` (`tags`); job tags also propagate to classic job clusters |
| serverless jobs, pipelines and notebooks | the usage policy's `custom_tags`: `cost_center`, `domain` | layer 20 [usage policies](../../infra/modules/account/usage-policies/main.tf) [PUBLIC PREVIEW], one per domain, enabled in dev and test only; a bundle attaches one with `budget_policy_id` | `system.billing.usage` (`custom_tags`), Azure cost analysis |
| classic clusters | `cost_center`, `domain = platform`, fixed by policy unless the policy sets its own | layer 30 cluster policies | `system.billing.usage`, the Azure VMs |
| SQL warehouses | `cost_center`, `environment` (a warehouse without `cost_center` fails validation) | layer 30 SQL warehouses | `system.billing.usage` |
| Azure resources | `tags` (`cost_center` and `owner` required, non-empty in layer 10) plus `environment`, `domain = platform`, `data_classification`, `managed_by = terraform`, `layer` | layers 10 and 20 | Azure cost management |
| catalogs | `domain` plus the domain's `tags`, for example `data_classification = confidential` on `<env>_sales` | layer 30, [uc-domain](../../infra/modules/workspace/uc-domain/main.tf) (`databricks_entity_tag_assignment`) | Catalog Explorer, `information_schema.catalog_tags`; ABAC `WHEN` conditions see them on every table below |
| schemas, tables, columns | none set by the template | — | — |

What reaches the bill differs by compute. Classic clusters and SQL warehouses carry their tags into
`system.billing.usage`. For serverless compute, the product documentation names one source of
billing tags: the serverless usage policy ([tag serverless
workloads](https://learn.microsoft.com/en-us/azure/databricks/admin/account-settings/usage-detail-tags#tag-serverless-compute-workloads));
pipeline tags "are not associated with billing". Usage policies are off in prod until preview
features are allowed there (design §11 item 21), and their tags hold no `product`. The cost views
of [platform-observability](../../bundles/platform-observability/README.md) (`v_cost_daily`,
`v_untagged_cost`) therefore take each tag from the usage record first, then from the latest row
of the job (`usage_metadata.job_id` in `system.lakeflow.jobs`), then of the pipeline
(`usage_metadata.dlt_pipeline_id` in `system.lakeflow.pipelines`), so serverless cost splits by
product without a policy. `system.lakeflow` holds the workspaces of this region only: usage of
another region keeps the usage record's tags. [Cost controls](../operations/cost-controls.md)
covers the policies and budgets.

## How tags are checked

| Check | What it enforces | Fails |
|---|---|---|
| [check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py) | the six tags present and non-empty on every job and pipeline; `classic_compute_reason` on classic compute; with `--require-budget-policy`, a usage policy set (opt-in, unused by CI) | pull requests (`ci/scripts/test.sh bundles`, offline), `bundle-deploy.sh` before each deploy, `uv run just validate <bundle>` locally |
| data product template | `data_classification` one of the four values; `cost_center` without spaces | `uv run just new-product <domain> <your-profile>` |
| Terraform validations | `tags` with non-empty `cost_center` and `owner` (layer 10; layers 20 and 30 require the keys); `data_classification` one of the four values (layer 10); `cost_center` on every warehouse | `terraform plan` |
| governed tags | only allowed values on Unity Catalog securables, set only by permitted principals | the tag assignment, in Terraform or SQL |
| `v_untagged_cost` and the `untagged_cost` alert | daily cost of usage missing `cost_center`, `domain` or `product`, by workload | the alert above its threshold, in prod ([platform-observability](../../bundles/platform-observability/README.md)) |

The conformance check sees only what a bundle deploys. A cluster, warehouse or job created by hand,
or a serverless workload without a usage policy, shows up in `v_untagged_cost` instead: fix the
source, do not add exceptions to the view.

## Governed tags

A governed tag is an account-level tag policy: its key accepts only the listed values, and only
principals with the assigner role may set it. Governed tags apply to Unity Catalog securables
(catalogs, schemas, tables, columns, volumes and more), not to compute or jobs; the bundle tags
stay ordinary tags, held consistent by the conformance check and the template. Status: GA (no
banner), see the [feature-status register](../reference/feature-status.md).

Layer 30 creates them from `governed_tags`
([governed-tags module](../../infra/modules/workspace/governed-tags/main.tf)), only in the
environment with `manage_shared_objects = true` (prod), because they are account-wide:

| Tag | Allowed values (prod `30-databricks-workspace.tfvars`) |
|---|---|
| `data_classification` | `public`, `internal`, `confidential`, `restricted` |
| `domain` | `platform`, `sales` (`<<FILL_ME>>` with your domains) |

| Role | Who | Variable |
|---|---|---|
| `roles/tagPolicy.assigner`: set the tag on securables | the prod Terraform service principal, and the dev and test Terraform service principals, which tag their own catalogs | added automatically; `governed_tag_assigners` |
| `roles/tagPolicy.manager`: change the tag's values and permissions | the data governance group | `governed_tag_managers` |

One policy serves every environment, so `domain` must list the domains of every environment's
`domains` map, not only prod's: a catalog tag with a value outside the list fails. Add a value in
prod's layer 30 before the domain's catalog is applied anywhere
([add a domain](../how-to/add-domain.md)).

## Data classification

Databricks Data Classification scans the tables of a catalog with an AI agent, detects sensitive
data (names, email addresses, card numbers and more) and can tag the matching columns with system
governed tags `class.*`. The results land in `system.data_classification.results`, which holds
sample values from every classified catalog of the metastore and is readable by account admins
only until they share it. Status: GA (no banner); automatic tagging through Terraform
(`auto_tag_configs`) is [PUBLIC PREVIEW].

**Not configured.** Neither Terraform nor the bundles enable it. The template's
`data_classification` tag is a declared class per product and catalog; data classification adds
detected classes per column, which column masks can then act on. To adopt it:

1. **Enable it per catalog** in layer 30. It needs serverless compute and ownership of the catalog
   or `MANAGE` on it, which the environment's Terraform service principal has through the owner
   group. The provider version of this repository has the resource:

   ```hcl
   resource "databricks_data_classification_catalog_config" "sales" {
     parent = "catalogs/prod_sales"
   }
   ```

2. **Review the detections** in Catalog Explorer (catalog, Details, Data Classification, View
   results) and exclude false ones.
3. **Turn on automatic tagging** per class, at metastore or catalog level. It needs `APPLY TAG` on
   the catalog and `ASSIGN` on the `class.*` tag, which only account admins hold by default.
4. **Protect the columns** with an ABAC column mask policy on the class tags, for example
   `MATCH COLUMNS has_tag('class.email_address')`
   ([access model](access-model.md#row-filters-and-column-masks)).

Scans are billed under `billing_origin_product = 'DATA_CLASSIFICATION'` in `system.billing.usage`.
References:
[data classification](https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/data-classification),
[governed tags](https://learn.microsoft.com/en-us/azure/databricks/admin/governed-tags/).

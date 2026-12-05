# One Unity Catalog metastore per Azure region (Databricks limit and recommendation).
# Environment isolation comes from catalog-workspace bindings and grants, not separate metastores.
# default_catalog_name is deprecated on the assignment; the default namespace is set per workspace
# in layer 30 (databricks_default_namespace_setting).

data "databricks_metastore" "regional" {
  count  = var.metastore_id == null ? 1 : 0
  region = var.region
}

locals {
  metastore_id = coalesce(var.metastore_id, try(data.databricks_metastore.regional[0].id, null))
}

resource "databricks_metastore_assignment" "this" {
  count = var.manage_assignment ? 1 : 0

  workspace_id = var.workspace_id
  metastore_id = local.metastore_id
}

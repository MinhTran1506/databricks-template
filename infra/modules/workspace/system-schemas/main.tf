# System schemas are metastore-wide (one regional metastore shared by all environments).
# Enable them from exactly ONE environment (layer 30, manage_shared_objects = true),
# otherwise several states fight over the same objects.
#
# Granting on the system catalog requires a METASTORE ADMIN: Azure's auto-created metastores have
# none until you assign one (account console > Catalog > metastore > Metastore admin). Assign a group
# that contains the managing environment's Terraform SP (see infra/README.md).
# The grants are non-authoritative (databricks_grant): grants that FinOps or security teams made
# by hand on system tables stay in place.

resource "databricks_system_schema" "this" {
  for_each = var.schemas

  schema = each.value
}

resource "databricks_grant" "system_catalog" {
  for_each = toset(var.readers)

  catalog    = "system"
  principal  = each.value
  privileges = ["USE_CATALOG"]
}

resource "databricks_grant" "system_schema" {
  # billing is always enabled, so it is granted even though it is not declared above.
  for_each = {
    for pair in setproduct(setunion(var.schemas, ["billing"]), var.readers) : "${pair[0]}|${pair[1]}" => {
      schema    = pair[0]
      principal = pair[1]
    }
  }

  schema     = "system.${each.value.schema}"
  principal  = each.value.principal
  privileges = ["USE_SCHEMA", "SELECT"]

  depends_on = [databricks_system_schema.this]
}

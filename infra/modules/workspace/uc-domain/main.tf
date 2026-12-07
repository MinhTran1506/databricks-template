# One Unity Catalog domain catalog (strategy A: <env>_<domain>) with its schemas, volumes,
# workspace binding and grants.
#
# Why per-catalog managed storage: data of each domain/environment lands in that environment's
# storage account (cost, residency, blast radius), not in a metastore-wide root.
# Why ISOLATED + binding: a prod catalog can only be used from the prod workspace even if a user
# holds grants on it (defense in depth against "query prod from dev").
# Why grants here are authoritative (databricks_grants): drift from ad-hoc GRANTs is reverted on
# the next apply. Product-owned objects below schema level (tables, views) are granted by the product (a SQL task); bundle `grants:` cover bundle schemas and volumes.

locals {
  catalog_name = coalesce(var.catalog_name, "${var.environment}_${var.domain}")

  schema_grants = { for s, cfg in var.schemas : s => cfg.grants if length(cfg.grants) > 0 }
  volume_grants = { for v, cfg in var.volumes : v => cfg.grants if length(cfg.grants) > 0 }

  volume_locations = {
    for v, cfg in var.volumes : v => (
      cfg.volume_type == "MANAGED" ? null : coalesce(
        cfg.storage_location,
        var.landing_storage_root == null ? null : "${trimsuffix(var.landing_storage_root, "/")}/${local.catalog_name}/${v}"
      )
    )
  }
}

resource "databricks_catalog" "this" {
  name                           = local.catalog_name
  comment                        = var.comment
  owner                          = var.owner
  storage_root                   = "${trimsuffix(var.managed_storage_root, "/")}/${local.catalog_name}"
  isolation_mode                 = "ISOLATED"
  enable_predictive_optimization = var.predictive_optimization
  force_destroy                  = false # never drop a catalog with data from Terraform

  properties = {
    domain      = var.domain
    environment = var.environment
  }
}

resource "databricks_workspace_binding" "primary" {
  securable_name = databricks_catalog.this.name
  securable_type = "catalog"
  workspace_id   = var.workspace_id
  binding_type   = "BINDING_TYPE_READ_WRITE"
}

resource "databricks_workspace_binding" "additional" {
  for_each = var.additional_workspace_bindings

  securable_name = databricks_catalog.this.name
  securable_type = "catalog"
  workspace_id   = tonumber(each.key)
  binding_type   = each.value
}

resource "databricks_entity_tag_assignment" "catalog" {
  for_each = var.tags

  entity_type = "catalogs"
  entity_name = databricks_catalog.this.name
  tag_key     = each.key
  tag_value   = each.value
}

resource "databricks_grants" "catalog" {
  count   = length(var.catalog_grants) > 0 ? 1 : 0
  catalog = databricks_catalog.this.name

  dynamic "grant" {
    for_each = var.catalog_grants

    content {
      principal  = grant.key
      privileges = grant.value
    }
  }
}

resource "databricks_schema" "this" {
  for_each = var.schemas

  catalog_name  = databricks_catalog.this.name
  name          = each.key
  comment       = each.value.comment
  owner         = var.owner
  properties    = each.value.properties
  force_destroy = false
}

resource "databricks_grants" "schema" {
  for_each = local.schema_grants
  schema   = databricks_schema.this[each.key].id

  dynamic "grant" {
    for_each = each.value

    content {
      principal  = grant.key
      privileges = grant.value
    }
  }
}

resource "databricks_volume" "this" {
  for_each = var.volumes

  catalog_name     = databricks_catalog.this.name
  schema_name      = databricks_schema.this[each.value.schema].name
  name             = each.key
  volume_type      = each.value.volume_type
  storage_location = local.volume_locations[each.key]
  comment          = each.value.comment
  owner            = var.owner

  lifecycle {
    precondition {
      condition     = each.value.volume_type == "MANAGED" || local.volume_locations[each.key] != null
      error_message = "EXTERNAL volume ${each.key} needs storage_location or a landing_storage_root."
    }
  }
}

resource "databricks_grants" "volume" {
  for_each = local.volume_grants
  volume   = databricks_volume.this[each.key].id

  dynamic "grant" {
    for_each = each.value

    content {
      principal  = grant.key
      privileges = grant.value
    }
  }
}

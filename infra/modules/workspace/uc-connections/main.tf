# Unity Catalog connections (federation / Lakeflow Connect) and service credentials.
#
# Secrets: each secret option is read from Key Vault with an *ephemeral* resource and passed through
# the write-only argument options_wo (Terraform >= 1.11). Neither the plan nor the state ever
# contains the value, so the state file is not a secret store. Rotation = update Key Vault, then
# bump secret_version.

locals {
  secret_refs = merge([
    for conn, cfg in var.connections : {
      for opt, secret_name in cfg.secret_options : "${conn}/${opt}" => {
        connection  = conn
        option      = opt
        secret_name = secret_name
      }
    }
  ]...)
}

ephemeral "azurerm_key_vault_secret" "this" {
  for_each = local.secret_refs

  name         = each.value.secret_name
  key_vault_id = var.key_vault_id
}

resource "databricks_connection" "this" {
  for_each = var.connections

  name            = each.key
  connection_type = each.value.connection_type
  comment         = each.value.comment
  owner           = var.owner
  options         = each.value.options

  options_wo = length(each.value.secret_options) == 0 ? null : jsonencode({
    for opt in keys(each.value.secret_options) :
    opt => ephemeral.azurerm_key_vault_secret.this["${each.key}/${opt}"].value
  })
  options_wo_version = length(each.value.secret_options) == 0 ? null : each.value.secret_version

  lifecycle {
    precondition {
      condition     = length(each.value.secret_options) == 0 || var.key_vault_id != null
      error_message = "Connection ${each.key} has secret_options: set key_vault_id."
    }

    precondition {
      condition     = length(setintersection(keys(each.value.options), keys(each.value.secret_options))) == 0
      error_message = "Connection ${each.key}: an option key cannot be both in options and secret_options."
    }
  }
}

resource "databricks_grants" "connection" {
  for_each           = { for k, v in var.connections : k => v.grants if length(v.grants) > 0 }
  foreign_connection = databricks_connection.this[each.key].name

  dynamic "grant" {
    for_each = each.value

    content {
      principal  = grant.key
      privileges = grant.value
    }
  }
}

resource "databricks_credential" "service" {
  for_each = var.service_credentials

  name           = each.key
  purpose        = "SERVICE"
  owner          = var.owner
  comment        = each.value.comment
  isolation_mode = "ISOLATION_MODE_ISOLATED"

  azure_managed_identity {
    access_connector_id = each.value.access_connector_id
  }
}

resource "databricks_workspace_binding" "service_credential" {
  for_each = var.service_credentials

  securable_name = databricks_credential.service[each.key].name
  securable_type = "credential"
  workspace_id   = var.workspace_id
  binding_type   = "BINDING_TYPE_READ_WRITE"
}

resource "databricks_grants" "service_credential" {
  for_each   = { for k, v in var.service_credentials : k => v.grants if length(v.grants) > 0 }
  credential = databricks_credential.service[each.key].name

  dynamic "grant" {
    for_each = each.value

    content {
      principal  = grant.key
      privileges = grant.value
    }
  }
}

# Foreign catalogs (Lakehouse Federation): read-through access to a source database without copying
# data. Used for exploration, small reference tables and migration reconciliation (Synapse); bulk or
# incremental loads use Lakeflow Connect or JDBC extracts instead (docs: decision guide "ingestion").
resource "databricks_catalog" "foreign" {
  for_each = var.foreign_catalogs

  name            = each.key
  connection_name = databricks_connection.this[each.value.connection].name
  options         = { database = each.value.database }
  comment         = each.value.comment
  owner           = var.owner
  isolation_mode  = "ISOLATED"
}

resource "databricks_workspace_binding" "foreign_catalog" {
  for_each = var.foreign_catalogs

  securable_name = databricks_catalog.foreign[each.key].name
  securable_type = "catalog"
  workspace_id   = var.workspace_id
  binding_type   = "BINDING_TYPE_READ_ONLY" # federation is read-only by nature; say so explicitly
}

resource "databricks_grants" "foreign_catalog" {
  for_each = { for k, v in var.foreign_catalogs : k => v.grants if length(v.grants) > 0 }
  catalog  = databricks_catalog.foreign[each.key].name

  dynamic "grant" {
    for_each = each.value

    content {
      principal  = grant.key
      privileges = grant.value
    }
  }
}

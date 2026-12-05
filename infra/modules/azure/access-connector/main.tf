# Access Connector = the managed identity Unity Catalog uses for storage credentials.
# This replaces DBFS mounts and storage keys: data access is governed by UC grants, and the
# identity's Azure roles are the only storage-side permission.
#
# Roles (per Databricks docs, "Manage external locations > Set up file events"):
#   Storage Blob Data Contributor            - read/write data
#   Storage Queue Data Contributor           - consume file events
#   Storage Account Contributor              - let Databricks create the queue (Automatic mode)
#   EventGrid EventSubscription Contributor  - let Databricks create the subscription (Automatic mode, RG scope)
# Storage Account Contributor normally allows listing account keys; that is harmless here because
# the storage module disables shared-key access entirely.

locals {
  file_events_roles = var.file_events.enabled ? (
    var.file_events.automatic_setup
    ? ["Storage Queue Data Contributor", "Storage Account Contributor"]
    : ["Storage Queue Data Contributor"]
  ) : []

  storage_roles = ["Storage Blob Data Contributor"]

  storage_role_assignments = {
    for pair in setproduct(keys(var.storage_account_ids), concat(local.storage_roles, local.file_events_roles)) :
    "${pair[0]}|${pair[1]}" => { scope = var.storage_account_ids[pair[0]], role = pair[1] }
  }

  eventgrid_scopes = { for k, id in var.file_events.storage_resource_group_ids : k => id if var.file_events.enabled && var.file_events.automatic_setup }
}

resource "azurerm_databricks_access_connector" "this" {
  name                = var.name
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_role_assignment" "storage" {
  for_each = local.storage_role_assignments

  scope                = each.value.scope
  role_definition_name = each.value.role
  principal_id         = azurerm_databricks_access_connector.this.identity[0].principal_id
  principal_type       = "ServicePrincipal"
  description          = "Unity Catalog access connector ${var.name}"
}

resource "azurerm_role_assignment" "eventgrid" {
  for_each = local.eventgrid_scopes

  scope                = each.value
  role_definition_name = "EventGrid EventSubscription Contributor"
  principal_id         = azurerm_databricks_access_connector.this.identity[0].principal_id
  principal_type       = "ServicePrincipal"
  description          = "Unity Catalog managed file events (${var.name})"
}

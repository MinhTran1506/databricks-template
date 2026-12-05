# Storage credential + external locations for one environment.
#
# Why one credential per environment: the access connector's managed identity only has RBAC on that
# environment's storage accounts, so a dev credential physically cannot read prod storage.
# Why ISOLATED + bindings: the securables are only usable from the bound workspace.
# Why file events: Auto Loader and file-arrival triggers then read change notifications from a
# Databricks-managed queue instead of listing directories (cheaper and faster at scale; GA).

resource "databricks_storage_credential" "this" {
  name           = var.storage_credential_name
  owner          = var.owner
  isolation_mode = "ISOLATION_MODE_ISOLATED"
  comment        = "Managed identity of the environment's access connector. Managed by Terraform."

  azure_managed_identity {
    access_connector_id = var.access_connector_id
  }
}

resource "databricks_workspace_binding" "credential" {
  securable_name = databricks_storage_credential.this.name
  securable_type = "storage_credential"
  workspace_id   = var.workspace_id
  binding_type   = "BINDING_TYPE_READ_WRITE"
}

resource "databricks_grants" "credential" {
  count              = length(var.credential_grants) > 0 ? 1 : 0
  storage_credential = databricks_storage_credential.this.id

  dynamic "grant" {
    for_each = var.credential_grants

    content {
      principal  = grant.key
      privileges = grant.value
    }
  }
}

resource "databricks_external_location" "this" {
  for_each = var.external_locations

  name               = each.key
  url                = each.value.url
  credential_name    = databricks_storage_credential.this.id
  owner              = var.owner
  comment            = each.value.comment
  read_only          = each.value.read_only
  isolation_mode     = "ISOLATION_MODE_ISOLATED"
  enable_file_events = each.value.enable_file_events
  force_destroy      = false

  dynamic "file_event_queue" {
    for_each = each.value.enable_file_events ? [1] : []

    content {
      managed_aqs {
        resource_group  = var.file_events.resource_group
        subscription_id = var.file_events.subscription_id
      }
    }
  }

  lifecycle {
    precondition {
      condition     = !each.value.enable_file_events || var.file_events != null
      error_message = "External location ${each.key} enables file events: set var.file_events."
    }
  }

  # The credential must be usable from the workspace before UC validates the location through it.
  # (Azure role assignments of the access connector come from layer 10, applied earlier.)
  depends_on = [databricks_workspace_binding.credential]
}

resource "databricks_workspace_binding" "location" {
  for_each = var.external_locations

  securable_name = databricks_external_location.this[each.key].name
  securable_type = "external_location"
  workspace_id   = var.workspace_id
  # READ_ONLY bindings exist only for catalogs; for locations the location's own read_only flag
  # is what prevents writes.
  binding_type = "BINDING_TYPE_READ_WRITE"
}

resource "databricks_grants" "location" {
  for_each          = { for k, v in var.external_locations : k => v.grants if length(v.grants) > 0 }
  external_location = databricks_external_location.this[each.key].id

  dynamic "grant" {
    for_each = each.value

    content {
      principal  = grant.key
      privileges = grant.value
    }
  }
}

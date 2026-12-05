# ADLS Gen2 account for Unity Catalog (managed storage or landing zone).
#
# Security baseline:
# - Hierarchical namespace (ADLS Gen2), TLS 1.2, HTTPS only, infrastructure (double) encryption.
# - shared_access_key_enabled = false: no account keys or SAS. Everything uses Entra ID; the root
#   provider must set storage_use_azuread = true.
# - Containers are created through the management plane (storage_account_id), so Terraform does
#   not need data-plane network access through the storage firewall.
# - Firewall default-deny. "AzureServices" bypass plus a resource instance rule for the access
#   connector are what Databricks requires for Unity Catalog and for managed file events.
# - Blob versioning is not enabled: it is not supported with hierarchical namespace.
#   Soft delete covers accidental deletes, and Delta time travel covers table history.

locals {
  private_endpoint_subresources = var.private_endpoints == null ? toset([]) : toset(["dfs", "blob"])
}

resource "azurerm_storage_account" "this" {
  #checkov:skip=CKV_AZURE_59:public_network_access is a variable defaulting to "Disabled"; Checkov cannot resolve it
  #checkov:skip=CKV2_AZURE_33:dfs and blob private endpoints are created by module.private_endpoint in this module
  #checkov:skip=CKV_AZURE_33:classic Storage Analytics queue logging is legacy; Azure Monitor diagnostic settings are used instead
  #checkov:skip=CKV2_AZURE_1:platform-managed keys + infrastructure encryption by default; customer-managed keys are a company decision (docs/reference/security-exceptions.md)
  name                              = var.name
  location                          = var.location
  resource_group_name               = var.resource_group_name
  account_kind                      = "StorageV2"
  account_tier                      = "Standard" # Premium does not support Storage Queues, which managed file events need
  account_replication_type          = var.replication_type
  access_tier                       = "Hot"
  is_hns_enabled                    = true
  min_tls_version                   = "TLS1_2"
  https_traffic_only_enabled        = true
  shared_access_key_enabled         = false
  default_to_oauth_authentication   = true
  allow_nested_items_to_be_public   = false
  cross_tenant_replication_enabled  = false
  infrastructure_encryption_enabled = true
  local_user_enabled                = false
  sftp_enabled                      = false
  public_network_access             = var.public_network_access
  tags                              = var.tags

  blob_properties {
    delete_retention_policy {
      days = var.blob_soft_delete_days
    }

    container_delete_retention_policy {
      days = var.container_soft_delete_days
    }
  }

  network_rules {
    default_action = "Deny"
    bypass         = ["AzureServices", "Logging", "Metrics"]
    ip_rules       = var.allowed_ip_ranges

    dynamic "private_link_access" {
      for_each = toset(var.resource_access_rule_ids)

      content {
        endpoint_resource_id = private_link_access.value
      }
    }
  }

  # Holds data or configuration that cannot be recreated. To delete an environment on purpose,
  # see "Tearing down an environment" in infra/README.md.
  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_storage_container" "this" {
  #checkov:skip=CKV2_AZURE_21:blob read/write/delete logs go to Log Analytics via the blob-service diagnostic setting in this module
  for_each = toset(var.containers)

  name                  = each.value
  storage_account_id    = azurerm_storage_account.this.id
  container_access_type = "private"
}

module "private_endpoint" {
  source   = "../private-endpoint"
  for_each = local.private_endpoint_subresources

  name                 = "${var.private_endpoints.name_prefix}-${var.name}-${each.value}"
  location             = var.location
  resource_group_name  = var.resource_group_name
  subnet_id            = var.private_endpoints.subnet_id
  target_resource_id   = azurerm_storage_account.this.id
  subresource_name     = each.value
  private_dns_zone_ids = [var.private_endpoints.dns_zone_ids[each.value]]
  tags                 = var.tags
}

# Storage diagnostics live on the blob service sub-resource, not on the account.
data "azurerm_monitor_diagnostic_categories" "blob" {
  count       = var.diagnostics_enabled ? 1 : 0
  resource_id = "${azurerm_storage_account.this.id}/blobServices/default"
}

resource "azurerm_monitor_diagnostic_setting" "blob" {
  count = var.diagnostics_enabled ? 1 : 0

  name                       = "diag-to-log-analytics"
  target_resource_id         = "${azurerm_storage_account.this.id}/blobServices/default"
  log_analytics_workspace_id = var.log_analytics_workspace_id

  dynamic "enabled_log" {
    for_each = toset(data.azurerm_monitor_diagnostic_categories.blob[0].log_category_types)

    content {
      category = enabled_log.value
    }
  }

  enabled_metric {
    category = "Transaction"
  }
}

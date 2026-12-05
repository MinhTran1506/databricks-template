# VNet-injected Premium workspace following the Databricks Security Reference Architecture (SRA):
# - Secure cluster connectivity (no public IPs on cluster nodes).
# - Simplified Private Link: ONE databricks_ui_api endpoint in the workspace VNet serves both
#   front-end (users, REST API) and back-end (compute -> control plane) traffic.
# - Optional browser_authentication endpoint (one per region for SSO callbacks).
# - Workspace (DBFS root) storage behind a firewall, reached through dfs/blob private endpoints.
#   New code never uses DBFS (Unity Catalog volumes and tables replace it); this only hardens
#   the account Azure always creates.
# - Every diagnostic log category goes to Log Analytics (workspace audit events).

locals {
  cmk = var.customer_managed_keys
  esc = var.enhanced_security_compliance

  esc_enabled = anytrue([
    local.esc.automatic_cluster_update_enabled,
    local.esc.compliance_security_profile_enabled,
    local.esc.enhanced_security_monitoring_enabled,
  ])

  # Workspace storage (DBFS root) private endpoints. The account lives in the managed resource group.
  dbfs_private_endpoints = var.default_storage_firewall_enabled ? {
    dfs  = var.network.private_dns_zone_id_dfs
    blob = var.network.private_dns_zone_id_blob
  } : {}
}

resource "azurerm_databricks_workspace" "this" {
  #checkov:skip=CKV2_AZURE_48:DBFS root is disabled for data (legacy DBFS off); CMK for DBFS root is optional via customer_managed_keys.dbfs_cmk_enabled (company decision)
  name                        = var.name
  location                    = var.location
  resource_group_name         = var.resource_group_name
  managed_resource_group_name = var.managed_resource_group_name
  sku                         = "premium" # Unity Catalog, Private Link and serverless need Premium

  public_network_access_enabled         = var.public_network_access_enabled
  network_security_group_rules_required = var.backend_private_link_enabled ? "NoAzureDatabricksRules" : "AllRules"

  default_storage_firewall_enabled  = var.default_storage_firewall_enabled
  access_connector_id               = var.default_storage_firewall_enabled ? var.access_connector_id : null
  infrastructure_encryption_enabled = var.infrastructure_encryption_enabled

  customer_managed_key_enabled                        = local.cmk.dbfs_cmk_enabled
  managed_services_cmk_key_vault_key_id               = local.cmk.managed_services_key_id
  managed_disk_cmk_key_vault_key_id                   = local.cmk.managed_disk_key_id
  managed_disk_cmk_rotation_to_latest_version_enabled = local.cmk.managed_disk_key_id == null ? null : local.cmk.managed_disk_auto_rotation

  tags = var.tags

  custom_parameters {
    no_public_ip                                         = true # secure cluster connectivity
    virtual_network_id                                   = var.network.vnet_id
    public_subnet_name                                   = var.network.host_subnet_name
    private_subnet_name                                  = var.network.container_subnet_name
    public_subnet_network_security_group_association_id  = var.network.host_nsg_association_id
    private_subnet_network_security_group_association_id = var.network.container_nsg_association_id
    storage_account_name                                 = var.dbfs_storage_account_name
  }

  dynamic "enhanced_security_compliance" {
    for_each = local.esc_enabled ? [1] : []

    content {
      automatic_cluster_update_enabled      = local.esc.automatic_cluster_update_enabled
      compliance_security_profile_enabled   = local.esc.compliance_security_profile_enabled
      compliance_security_profile_standards = local.esc.compliance_security_profile_standards
      enhanced_security_monitoring_enabled  = local.esc.enhanced_security_monitoring_enabled
    }
  }

  lifecycle {
    # The workspace holds workspace files, job run history and settings. To delete an environment on
    # purpose, see "Tearing down an environment" in infra/README.md.
    prevent_destroy = true

    precondition {
      condition     = var.public_network_access_enabled || var.backend_private_link_enabled
      error_message = "A workspace without public network access must use back-end Private Link (backend_private_link_enabled = true)."
    }

    precondition {
      condition     = !var.default_storage_firewall_enabled || var.access_connector_id != null
      error_message = "default_storage_firewall_enabled = true requires access_connector_id."
    }
  }
}

# Front-end + back-end (simplified deployment: one endpoint in the workspace VNet).
module "pe_ui_api" {
  source = "../private-endpoint"
  count  = var.backend_private_link_enabled ? 1 : 0

  name                 = "pe-${var.name}-ui-api"
  location             = var.location
  resource_group_name  = var.resource_group_name
  subnet_id            = var.network.private_endpoint_subnet_id
  target_resource_id   = azurerm_databricks_workspace.this.id
  subresource_name     = "databricks_ui_api"
  private_dns_zone_ids = [var.network.private_dns_zone_id_databricks]
  tags                 = var.tags
}

module "pe_browser_auth" {
  source = "../private-endpoint"
  count  = var.create_browser_authentication_endpoint ? 1 : 0

  name                 = "pe-${var.name}-browser-auth"
  location             = var.location
  resource_group_name  = var.resource_group_name
  subnet_id            = var.network.private_endpoint_subnet_id
  target_resource_id   = azurerm_databricks_workspace.this.id
  subresource_name     = "browser_authentication"
  private_dns_zone_ids = [var.network.private_dns_zone_id_databricks]
  tags                 = var.tags
}

module "pe_dbfs" {
  source   = "../private-endpoint"
  for_each = local.dbfs_private_endpoints

  name                 = "pe-${var.name}-dbfs-${each.key}"
  location             = var.location
  resource_group_name  = var.resource_group_name
  subnet_id            = var.network.private_endpoint_subnet_id
  target_resource_id   = "${azurerm_databricks_workspace.this.managed_resource_group_id}/providers/Microsoft.Storage/storageAccounts/${var.dbfs_storage_account_name}"
  subresource_name     = each.key
  private_dns_zone_ids = [each.value]
  tags                 = var.tags
}

data "azurerm_monitor_diagnostic_categories" "workspace" {
  count       = var.diagnostics_enabled ? 1 : 0
  resource_id = azurerm_databricks_workspace.this.id
}

resource "azurerm_monitor_diagnostic_setting" "workspace" {
  count = var.diagnostics_enabled ? 1 : 0

  name                       = "diag-to-log-analytics"
  target_resource_id         = azurerm_databricks_workspace.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id

  dynamic "enabled_log" {
    for_each = toset(data.azurerm_monitor_diagnostic_categories.workspace[0].log_category_types)

    content {
      category = enabled_log.value
    }
  }
}

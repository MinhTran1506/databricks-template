# Central sink for Azure diagnostic logs (Databricks workspace, storage, Key Vault).
# Databricks-side operational analytics (jobs, billing, query history) use system tables instead,
# which are cheaper to query and richer; Log Analytics covers the Azure control/data plane.

resource "azurerm_log_analytics_workspace" "this" {
  name                         = var.name
  location                     = var.location
  resource_group_name          = var.resource_group_name
  sku                          = "PerGB2018"
  retention_in_days            = var.retention_in_days
  daily_quota_gb               = var.daily_quota_gb
  local_authentication_enabled = false # Entra ID only, no shared keys
  tags                         = var.tags
}

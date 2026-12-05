# Key Vault that backs Databricks secret scopes (connection passwords, API keys for REST sources).
#
# Why the access-policy model: Azure Databricks Key Vault-backed secret scopes do not support the
# Azure RBAC permission model (Microsoft Learn, "Secret management"). Purge protection and
# soft delete stop a compromised identity from destroying secrets permanently.
# Policies are separate resources (not inline blocks) so other layers can add their own without
# fighting this module.

resource "azurerm_key_vault" "this" {
  name                          = var.name
  location                      = var.location
  resource_group_name           = var.resource_group_name
  tenant_id                     = var.tenant_id
  sku_name                      = var.sku_name
  rbac_authorization_enabled    = var.rbac_authorization_enabled
  purge_protection_enabled      = true
  soft_delete_retention_days    = var.soft_delete_retention_days
  public_network_access_enabled = var.public_network_access_enabled
  tags                          = var.tags

  network_acls {
    default_action = "Deny"
    bypass         = "AzureServices" # Azure Databricks is a trusted service for KV-backed scopes
    ip_rules       = var.allowed_ip_ranges
  }
}

resource "azurerm_key_vault_access_policy" "this" {
  for_each = var.rbac_authorization_enabled ? {} : var.access_policies

  key_vault_id            = azurerm_key_vault.this.id
  tenant_id               = var.tenant_id
  object_id               = each.value.object_id
  secret_permissions      = each.value.secret_permissions
  key_permissions         = each.value.key_permissions
  certificate_permissions = each.value.certificate_permissions
}

module "private_endpoint" {
  source = "../private-endpoint"
  count  = var.private_endpoint == null ? 0 : 1

  name                 = "${var.private_endpoint.name_prefix}-${var.name}-vault"
  location             = var.location
  resource_group_name  = var.resource_group_name
  subnet_id            = var.private_endpoint.subnet_id
  target_resource_id   = azurerm_key_vault.this.id
  subresource_name     = "vault"
  private_dns_zone_ids = [var.private_endpoint.dns_zone_id]
  tags                 = var.tags
}

resource "azurerm_monitor_diagnostic_setting" "this" {
  count = var.log_analytics_workspace_id == null ? 0 : 1

  name                       = "diag-to-log-analytics"
  target_resource_id         = azurerm_key_vault.this.id
  log_analytics_workspace_id = var.log_analytics_workspace_id

  enabled_log {
    category_group = "audit"
  }

  enabled_metric {
    category = "AllMetrics"
  }
}

# Auth comes from the environment (az login locally; OIDC in CI). The identity (environment's
# Terraform SP) needs:
#  - Databricks: workspace admin (layer 20), member of groups.uc_owner (or metastore admin),
#    account admin only for restrict_workspace_admins_setting and governed-tag rule sets
#  - Azure: Key Vault Get/List on secrets (layer 10 access policy) for connection secrets

provider "azurerm" {
  subscription_id                 = var.subscription_id
  storage_use_azuread             = true
  resource_provider_registrations = "none" # registered by layer 10

  features {}
}

# Workspace-level provider. azure_workspace_resource_id makes the provider use Microsoft Entra ID
# tokens (needed to create Key Vault-backed secret scopes).
provider "databricks" {
  host                        = local.a.workspace_url
  azure_workspace_resource_id = local.a.workspace_resource_id
}

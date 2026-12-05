# Azure Key Vault-backed secret scopes + ACLs.
#
# Requirements (all handled by layer 10):
# - the vault uses the access-policy permission model (Key Vault-backed scopes do not support
#   Azure RBAC vaults) and grants Get/List to the AzureDatabricks first-party application;
# - the vault allows trusted Microsoft services through its firewall.
# Creating the scope needs a Microsoft Entra ID token: the Terraform SP must authenticate to
# Databricks with Azure credentials (OIDC / azure-cli / managed identity), not a Databricks OAuth secret.

locals {
  acls = merge([
    for scope, cfg in var.scopes : {
      for principal, permission in cfg.acls : "${scope}/${principal}" => {
        scope      = scope
        principal  = principal
        permission = permission
      }
    }
  ]...)
}

resource "databricks_secret_scope" "this" {
  for_each = var.scopes

  name         = each.key
  backend_type = "AZURE_KEYVAULT"

  keyvault_metadata {
    resource_id = each.value.key_vault_id
    dns_name    = each.value.key_vault_uri
  }
}

resource "databricks_secret_acl" "this" {
  for_each = local.acls

  scope      = databricks_secret_scope.this[each.value.scope].name
  principal  = each.value.principal
  permission = each.value.permission
}

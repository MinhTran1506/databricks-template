# Auth comes from the environment (az login locally; OIDC in CI). The identity needs:
#  - Azure: Contributor on the environment resource group/subscription
#  - Databricks: account admin (workspace assignment, NCC, network policies, SPs)

provider "azurerm" {
  subscription_id                 = var.subscription_id
  storage_use_azuread             = true
  resource_provider_registrations = "none" # registered by layer 10

  features {}
}

# Account-level provider: everything in this layer except the workspace itself is account-scoped.
provider "databricks" {
  host       = "https://accounts.azuredatabricks.net"
  account_id = var.databricks_account_id
}

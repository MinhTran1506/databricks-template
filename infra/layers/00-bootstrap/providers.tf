# Run once by a platform administrator (az login). Needs:
#  - Azure: Owner (or Contributor + Role Based Access Control Administrator) on the state
#    subscription and on every environment subscription (to assign the CI identities' roles)
#  - Entra ID: Application Developer (or Application Administrator) to create app registrations

provider "azurerm" {
  subscription_id                 = var.subscription_id
  storage_use_azuread             = true
  resource_provider_registrations = "none"
  resource_providers_to_register  = ["Microsoft.Storage"]

  features {
    resource_group {
      prevent_deletion_if_contains_resources = true
    }
  }
}

provider "azuread" {}

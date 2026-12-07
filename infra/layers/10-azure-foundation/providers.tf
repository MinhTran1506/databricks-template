# Authentication is NOT configured here. Locally: `az login`. In CI: OIDC / workload identity
# federation through ARM_USE_OIDC=true, ARM_CLIENT_ID, ARM_TENANT_ID (see ci/README.md "Identities").

provider "azurerm" {
  subscription_id = var.subscription_id

  # Storage accounts disable shared keys, so data-plane calls must use Entra ID.
  storage_use_azuread = true

  # azurerm 5.x no longer registers resource providers automatically. Register only what this
  # platform uses (needs */register/action on the subscription; Contributor includes it).
  resource_provider_registrations = "none"
  resource_providers_to_register = [
    "Microsoft.Databricks",
    "Microsoft.EventGrid",
    "Microsoft.Insights",
    "Microsoft.KeyVault",
    "Microsoft.ManagedIdentity",
    "Microsoft.Network",
    "Microsoft.OperationalInsights",
    "Microsoft.Storage",
  ]

  features {
    key_vault {
      # Never purge a soft-deleted vault on destroy: it holds production secrets.
      purge_soft_delete_on_destroy = false
    }

    resource_group {
      prevent_deletion_if_contains_resources = true
    }
  }
}

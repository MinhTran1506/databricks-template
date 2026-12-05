# Contract consumed by layers 20 and 30 through terraform_remote_state. Renaming an output is a
# breaking change for those layers.

output "resource_group_name" {
  description = "Environment resource group."
  value       = azurerm_resource_group.this.name
}

output "resource_group_id" {
  description = "Environment resource group ID."
  value       = azurerm_resource_group.this.id
}

output "location" {
  description = "Azure region of the environment."
  value       = var.location
}

output "names" {
  description = "Resource names from the naming module (so later layers use identical names)."
  value       = module.naming.names
}

output "service_principal_names" {
  description = "Standard service principal display names for this environment."
  value       = module.naming.service_principal_names
}

output "network" {
  description = "Network IDs/names needed for VNet injection and private endpoints."
  value = {
    vnet_id             = module.network.vnet_id
    subnet_ids          = module.network.subnet_ids
    subnet_names        = module.network.subnet_names
    nsg_association_ids = module.network.nsg_association_ids
    nat_public_ip       = module.network.nat_gateway_public_ip
  }
}

output "private_dns_zone_ids" {
  description = "Map of private DNS zone name => ID."
  value       = module.private_dns.zone_ids
}

output "storage_accounts" {
  description = "ADLS Gen2 accounts: lake (landing) and uc (managed storage)."
  value = {
    lake = {
      id             = module.storage_lake.id
      name           = module.storage_lake.name
      container_urls = module.storage_lake.container_urls
    }
    uc = {
      id             = module.storage_uc.id
      name           = module.storage_uc.name
      container_urls = module.storage_uc.container_urls
    }
  }
}

output "key_vault" {
  description = "Key Vault backing Databricks secret scopes."
  value = {
    id        = module.key_vault.id
    name      = module.key_vault.name
    vault_uri = module.key_vault.vault_uri
  }
}

output "access_connector" {
  description = "Unity Catalog access connector."
  value = {
    id           = module.access_connector.id
    principal_id = module.access_connector.principal_id
  }
}

output "log_analytics_workspace_id" {
  description = "Log Analytics workspace resource ID for diagnostic settings."
  value       = module.log_analytics.id
}

output "subscription_id" {
  description = "Subscription of this environment."
  value       = var.subscription_id
}

output "tenant_id" {
  description = "Entra ID tenant."
  value       = data.azurerm_client_config.current.tenant_id
}

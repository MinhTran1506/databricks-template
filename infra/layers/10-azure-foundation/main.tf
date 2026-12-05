# Layer 10 — Azure foundation for one environment.
# Creates everything Azure-side that the Databricks workspace and Unity Catalog sit on.
# No Databricks provider here: this layer can be applied by a subscription-scoped identity
# that has no Databricks account rights.

data "azurerm_client_config" "current" {}

module "naming" {
  source = "../../modules/naming"

  prefix         = var.prefix
  business_unit  = var.business_unit
  environment    = var.environment
  location_short = var.location_short
  instance       = var.instance
}

locals {
  names = module.naming.names

  tags = merge(var.tags, {
    environment         = var.environment
    domain              = "platform"
    data_classification = var.data_classification
    managed_by          = "terraform"
    layer               = "10-azure-foundation"
  })

  pe_prefix = local.names.private_endpoint_prefix
  dns       = module.private_dns.zone_ids
}

resource "azurerm_resource_group" "this" {
  name     = local.names.resource_group
  location = var.location
  tags     = local.tags
}

module "log_analytics" {
  source = "../../modules/azure/log-analytics"

  name                = local.names.log_analytics
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  retention_in_days   = var.log_analytics.retention_in_days
  daily_quota_gb      = var.log_analytics.daily_quota_gb
  tags                = local.tags
}

module "network" {
  source = "../../modules/azure/network"

  resource_group_name     = azurerm_resource_group.this.name
  location                = var.location
  names                   = local.names
  address_space           = var.network.address_space
  subnet_cidrs            = var.network.subnet_cidrs
  egress_mode             = var.network.egress_mode
  hub_firewall_private_ip = var.network.hub_firewall_private_ip
  dns_servers             = var.network.dns_servers
  nat_gateway_zones       = var.network.nat_gateway_zones
  tags                    = local.tags
}

module "private_dns" {
  source = "../../modules/azure/private-dns"

  mode                = var.private_dns.mode
  existing_zone_ids   = var.private_dns.existing_zone_ids
  resource_group_name = azurerm_resource_group.this.name
  virtual_network_id  = module.network.vnet_id
  link_name_prefix    = local.names.virtual_network
  tags                = local.tags
}

# The managed identity Unity Catalog uses for all storage access in this environment.
module "access_connector" {
  source = "../../modules/azure/access-connector"

  name                = local.names.access_connector
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name

  storage_account_ids = {
    lake = module.storage_lake.id
    uc   = module.storage_uc.id
  }

  file_events = {
    enabled                    = true
    automatic_setup            = var.file_events_automatic_setup
    storage_resource_group_ids = { environment = azurerm_resource_group.this.id }
  }

  tags = local.tags
}

# Landing zone for files from source systems / ADF during migration (exposed as UC external volumes).
module "storage_lake" {
  source = "../../modules/azure/storage-adls"

  name                       = local.names.storage_lake
  location                   = var.location
  resource_group_name        = azurerm_resource_group.this.name
  replication_type           = var.storage.replication_type
  containers                 = var.storage.lake_containers
  public_network_access      = var.storage.public_network_access
  allowed_ip_ranges          = var.storage.allowed_ip_ranges
  resource_access_rule_ids   = [module.access_connector.id]
  blob_soft_delete_days      = var.storage.soft_delete_days
  container_soft_delete_days = var.storage.soft_delete_days
  log_analytics_workspace_id = module.log_analytics.id
  tags                       = local.tags

  private_endpoints = {
    subnet_id   = module.network.subnet_ids.private_endpoints
    name_prefix = local.pe_prefix
    dns_zone_ids = {
      dfs  = local.dns["privatelink.dfs.core.windows.net"]
      blob = local.dns["privatelink.blob.core.windows.net"]
    }
  }
}

# Unity Catalog managed storage: catalog storage roots live here (managed tables + volumes).
module "storage_uc" {
  source = "../../modules/azure/storage-adls"

  name                       = local.names.storage_uc
  location                   = var.location
  resource_group_name        = azurerm_resource_group.this.name
  replication_type           = var.storage.replication_type
  containers                 = var.storage.uc_containers
  public_network_access      = var.storage.public_network_access
  allowed_ip_ranges          = []
  resource_access_rule_ids   = [module.access_connector.id]
  blob_soft_delete_days      = var.storage.soft_delete_days
  container_soft_delete_days = var.storage.soft_delete_days
  log_analytics_workspace_id = module.log_analytics.id
  tags                       = local.tags

  private_endpoints = {
    subnet_id   = module.network.subnet_ids.private_endpoints
    name_prefix = local.pe_prefix
    dns_zone_ids = {
      dfs  = local.dns["privatelink.dfs.core.windows.net"]
      blob = local.dns["privatelink.blob.core.windows.net"]
    }
  }
}

module "key_vault" {
  source = "../../modules/azure/key-vault"

  name                       = local.names.key_vault
  location                   = var.location
  resource_group_name        = azurerm_resource_group.this.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = var.key_vault.sku_name
  rbac_authorization_enabled = false # Databricks KV-backed secret scopes need the access-policy model
  allowed_ip_ranges          = var.key_vault.allowed_ip_ranges
  log_analytics_workspace_id = module.log_analytics.id
  tags                       = local.tags

  private_endpoint = {
    subnet_id   = module.network.subnet_ids.private_endpoints
    name_prefix = local.pe_prefix
    dns_zone_id = local.dns["privatelink.vaultcore.azure.net"]
  }

  access_policies = merge(
    {
      # The environment's Terraform SP reads connection secrets (layer 30) and may seed secrets.
      # Explicit object ID so a human `az login` run does not swap the policy to that person.
      terraform = {
        object_id          = coalesce(var.terraform_principal_object_id, data.azurerm_client_config.current.object_id)
        secret_permissions = ["Get", "List", "Set", "Delete", "Recover", "Backup", "Restore"]
      }
      # Databricks control plane reads secrets for Key Vault-backed secret scopes.
      azure_databricks = {
        object_id          = var.azure_databricks_enterprise_app_object_id
        secret_permissions = ["Get", "List"]
      }
    },
    {
      for i, oid in var.key_vault.secret_admin_object_ids : "secret_admin_${i}" => {
        object_id          = oid
        secret_permissions = ["Get", "List", "Set", "Delete", "Recover", "Backup", "Restore"]
      }
    }
  )
}

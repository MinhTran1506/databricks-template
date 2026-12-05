# Layer 20 — the workspace and everything account-scoped about it.
# The workspace (an Azure resource) lives here rather than in layer 10 because its lifecycle is
# tied to account-level configuration: metastore, identities, NCC and network policy.

data "terraform_remote_state" "foundation" {
  backend = "azurerm"

  config = {
    resource_group_name  = var.state_backend.resource_group_name
    storage_account_name = var.state_backend.storage_account_name
    container_name       = var.state_backend.container_name
    key                  = "${var.environment}/10-azure-foundation.tfstate"
    use_azuread_auth     = true
  }
}

locals {
  f       = data.terraform_remote_state.foundation.outputs
  names   = local.f.names
  sp_name = local.f.service_principal_names

  tags = merge(var.tags, {
    environment         = var.environment
    domain              = "platform"
    data_classification = var.data_classification
    managed_by          = "terraform"
    layer               = "20-databricks-account"
  })

  dns = local.f.private_dns_zone_ids
}

module "workspace" {
  source = "../../modules/azure/databricks-workspace"

  name                        = local.names.databricks_workspace
  location                    = local.f.location
  resource_group_name         = local.f.resource_group_name
  managed_resource_group_name = local.names.databricks_managed_rg
  dbfs_storage_account_name   = local.names.storage_dbfs
  access_connector_id         = local.f.access_connector.id
  log_analytics_workspace_id  = local.f.log_analytics_workspace_id

  public_network_access_enabled          = var.workspace.public_network_access_enabled
  backend_private_link_enabled           = var.workspace.backend_private_link_enabled
  create_browser_authentication_endpoint = var.workspace.create_browser_authentication_endpoint
  default_storage_firewall_enabled       = var.workspace.default_storage_firewall_enabled
  customer_managed_keys                  = var.workspace.customer_managed_keys
  enhanced_security_compliance           = var.workspace.enhanced_security_compliance

  network = {
    vnet_id                        = local.f.network.vnet_id
    host_subnet_name               = local.f.network.subnet_names.host
    container_subnet_name          = local.f.network.subnet_names.container
    host_nsg_association_id        = local.f.network.nsg_association_ids.host
    container_nsg_association_id   = local.f.network.nsg_association_ids.container
    private_endpoint_subnet_id     = local.f.network.subnet_ids.private_endpoints
    private_dns_zone_id_databricks = local.dns["privatelink.azuredatabricks.net"]
    private_dns_zone_id_dfs        = local.dns["privatelink.dfs.core.windows.net"]
    private_dns_zone_id_blob       = local.dns["privatelink.blob.core.windows.net"]
  }

  tags = local.tags
}

module "metastore" {
  source = "../../modules/account/metastore"

  region            = local.f.location
  metastore_id      = var.metastore.metastore_id
  manage_assignment = var.metastore.manage_assignment
  workspace_id      = module.workspace.workspace_id
}

module "identities" {
  source = "../../modules/account/identities"

  account_id   = var.databricks_account_id
  workspace_id = module.workspace.workspace_id

  service_principals = merge(
    {
      terraform = { application_id = var.service_principal_application_ids.terraform, display_name = local.sp_name.terraform, workspace_permission = "ADMIN" }
      deploy    = { application_id = var.service_principal_application_ids.deploy, display_name = local.sp_name.deploy, workspace_permission = "USER" }
      run       = { application_id = var.service_principal_application_ids.run, display_name = local.sp_name.run, workspace_permission = "USER" }
    },
    var.additional_service_principals
  )

  workspace_groups = { for name, perm in var.workspace_groups : name => { permission = perm } }

  # CI (deploy SP) may set run_as = run SP in bundles; platform admins may too (break-glass reruns).
  service_principal_users = {
    run = { service_principals = ["deploy"], groups = [var.platform_admin_group] }
  }
  service_principal_managers = [var.platform_admin_group]
}

module "serverless_network" {
  source = "../../modules/account/serverless-network"

  name         = local.names.ncc
  region       = local.f.location
  workspace_id = module.workspace.workspace_id

  # Serverless compute reaches both ADLS accounts privately (dfs for data, blob for some APIs).
  private_endpoint_rules = merge(
    {
      for pair in setproduct(["lake", "uc"], ["dfs", "blob"]) : "${pair[0]}_${pair[1]}" => {
        resource_id = local.f.storage_accounts[pair[0]].id
        group_id    = pair[1]
      }
    },
    var.ncc_extra_private_endpoint_rules
  )

  network_policy = var.serverless_network_policy == null ? null : {
    name                          = local.names.network_policy
    restriction_mode              = var.serverless_network_policy.restriction_mode
    enforcement_mode              = var.serverless_network_policy.enforcement_mode
    allowed_internet_destinations = var.serverless_network_policy.allowed_internet_destinations
    allowed_storage_destinations  = []
  }
}

module "usage_policies" {
  source = "../../modules/account/usage-policies"
  count  = var.usage_policies.enabled ? 1 : 0

  account_id   = var.databricks_account_id
  workspace_id = module.workspace.workspace_id
  policies     = var.usage_policies.policies
  # The deploy SP attaches the policy when it deploys a bundle; the run SP runs the workloads.
  default_users = [
    "servicePrincipals/${var.service_principal_application_ids.deploy}",
    "servicePrincipals/${var.service_principal_application_ids.run}",
  ]
  budget = var.usage_policies.budget
}

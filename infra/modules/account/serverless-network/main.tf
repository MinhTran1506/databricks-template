# Serverless (Databricks-hosted) compute networking.
#
# Serverless compute does not run in our VNet, so the storage firewall would block it. Instead of
# opening the firewall, an NCC creates Databricks-managed private endpoints into our storage
# accounts (and optionally SQL Server/Key Vault...). The network policy then restricts serverless
# egress (exfiltration control), which classic VNet-injected compute gets from the NSG/firewall.

resource "databricks_mws_network_connectivity_config" "this" {
  name   = var.name
  region = var.region
}

resource "databricks_mws_ncc_private_endpoint_rule" "this" {
  for_each = var.private_endpoint_rules

  network_connectivity_config_id = databricks_mws_network_connectivity_config.this.network_connectivity_config_id
  resource_id                    = each.value.resource_id
  group_id                       = each.value.group_id
}

resource "databricks_mws_ncc_binding" "this" {
  network_connectivity_config_id = databricks_mws_network_connectivity_config.this.network_connectivity_config_id
  workspace_id                   = var.workspace_id
}

resource "databricks_account_network_policy" "this" {
  count = var.network_policy == null ? 0 : 1

  network_policy_id = var.network_policy.name

  egress = {
    network_access = {
      restriction_mode = var.network_policy.restriction_mode

      allowed_internet_destinations = [
        for d in var.network_policy.allowed_internet_destinations : {
          destination               = d
          internet_destination_type = "DNS_NAME"
        }
      ]

      allowed_storage_destinations = [
        for s in var.network_policy.allowed_storage_destinations : {
          azure_storage_account    = s.account
          azure_storage_service    = s.service
          storage_destination_type = "AZURE_STORAGE"
        }
      ]

      policy_enforcement = {
        enforcement_mode = var.network_policy.enforcement_mode
      }
    }
  }
}

resource "databricks_workspace_network_option" "this" {
  count = var.network_policy == null ? 0 : 1

  workspace_id      = var.workspace_id
  network_policy_id = databricks_account_network_policy.this[0].network_policy_id
}

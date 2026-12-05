variable "name" {
  description = "Workspace name."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group of the workspace."
  type        = string
}

variable "managed_resource_group_name" {
  description = "Name of the Databricks-managed resource group (created by Azure; must not exist)."
  type        = string
}

variable "dbfs_storage_account_name" {
  description = "Name of the workspace (DBFS root) storage account Azure creates in the managed resource group. Set explicitly so its private endpoints can be addressed."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]{3,24}$", var.dbfs_storage_account_name))
    error_message = "dbfs_storage_account_name must be 3-24 lowercase alphanumerics."
  }
}

variable "network" {
  description = "VNet injection settings (outputs of the network module)."
  type = object({
    vnet_id                        = string
    host_subnet_name               = string
    container_subnet_name          = string
    host_nsg_association_id        = string
    container_nsg_association_id   = string
    private_endpoint_subnet_id     = string
    private_dns_zone_id_databricks = string
    private_dns_zone_id_dfs        = string
    private_dns_zone_id_blob       = string
  })
}

variable "public_network_access_enabled" {
  description = "false = front-end Private Link only (users reach the UI/API through private endpoints). true = public endpoint stays reachable (restrict with context-based ingress / IP access lists)."
  type        = bool
  default     = false
}

variable "backend_private_link_enabled" {
  description = "true = classic compute reaches the control plane through the databricks_ui_api private endpoint (network_security_group_rules_required = NoAzureDatabricksRules). Required when public_network_access_enabled = false."
  type        = bool
  default     = true
}

variable "create_browser_authentication_endpoint" {
  description = "Create the browser_authentication (web auth) private endpoint. Needed ONCE per Azure region per private DNS zone for SSO callbacks; enable it for one workspace (commonly prod, or a dedicated web-auth workspace) only."
  type        = bool
  default     = false
}

variable "default_storage_firewall_enabled" {
  description = "Lock the workspace (DBFS root) storage account behind a firewall, reachable only through private endpoints and the access connector. Recommended; requires access_connector_id."
  type        = bool
  default     = true
}

variable "access_connector_id" {
  description = "Access connector used for the workspace storage firewall."
  type        = string
  default     = null
}

variable "infrastructure_encryption_enabled" {
  description = "Double encryption for the DBFS root storage. Can only be set at creation."
  type        = bool
  default     = true
}

variable "customer_managed_keys" {
  description = "Optional customer-managed keys (Key Vault key IDs). Leave null to use platform-managed keys. Key creation/rotation and Key Vault permissions for the Databricks identities are a separate, company-level decision (see docs)."
  type = object({
    managed_services_key_id    = optional(string)
    managed_disk_key_id        = optional(string)
    managed_disk_auto_rotation = optional(bool, true)
    dbfs_cmk_enabled           = optional(bool, false)
  })
  default = {}
}

variable "enhanced_security_compliance" {
  description = "Enhanced security and compliance add-on. compliance_security_profile_enabled CANNOT be turned off once enabled."
  type = object({
    automatic_cluster_update_enabled      = optional(bool, false)
    compliance_security_profile_enabled   = optional(bool, false)
    compliance_security_profile_standards = optional(list(string), [])
    enhanced_security_monitoring_enabled  = optional(bool, false)
  })
  default = {}
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics workspace for Databricks diagnostic logs (all categories). Used when diagnostics_enabled = true."
  type        = string
  default     = null
}

variable "diagnostics_enabled" {
  description = "Send diagnostic logs to log_analytics_workspace_id. A separate switch because the workspace ID is often unknown until apply, and count must be known at plan time."
  type        = bool
  default     = true
}

variable "tags" {
  description = "Tags applied to the workspace (propagated by Azure to managed resources)."
  type        = map(string)
}

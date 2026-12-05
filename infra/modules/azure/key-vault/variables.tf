variable "name" {
  description = "Key Vault name (3-24 characters)."
  type        = string

  validation {
    condition     = can(regex("^[a-zA-Z][a-zA-Z0-9-]{1,22}[a-zA-Z0-9]$", var.name))
    error_message = "Key Vault names must be 3-24 alphanumerics or hyphens, starting with a letter."
  }
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group."
  type        = string
}

variable "tenant_id" {
  description = "Entra ID tenant ID."
  type        = string
}

variable "sku_name" {
  description = "standard or premium (premium = HSM-backed keys, needed only for some CMK policies)."
  type        = string
  default     = "standard"

  validation {
    condition     = contains(["standard", "premium"], var.sku_name)
    error_message = "sku_name must be standard or premium."
  }
}

variable "rbac_authorization_enabled" {
  description = "false (default) = access-policy permission model. Azure Databricks Key Vault-backed secret scopes REQUIRE the access-policy model, so the vault that backs secret scopes must keep this false."
  type        = bool
  default     = false
}

variable "public_network_access_enabled" {
  description = "Keep true with default-deny network ACLs + AzureServices bypass: the Databricks control plane reads Key Vault-backed scopes as a trusted Microsoft service. Clients still reach the vault only through the private endpoint or allowed_ip_ranges."
  type        = bool
  default     = true
}

variable "allowed_ip_ranges" {
  description = "Public IP ranges allowed through the vault firewall (e.g. CI runners that must read connection secrets). Prefer self-hosted runners in the VNet."
  type        = list(string)
  default     = []
}

variable "soft_delete_retention_days" {
  description = "Soft delete retention (7-90 days)."
  type        = number
  default     = 90

  validation {
    condition     = var.soft_delete_retention_days >= 7 && var.soft_delete_retention_days <= 90
    error_message = "soft_delete_retention_days must be between 7 and 90."
  }
}

variable "access_policies" {
  description = "Access policies (access-policy model only), keyed by a stable label. Typical: platform admins (manage), Terraform identity (manage), AzureDatabricks app (get/list)."
  type = map(object({
    object_id               = string
    secret_permissions      = optional(list(string), [])
    key_permissions         = optional(list(string), [])
    certificate_permissions = optional(list(string), [])
  }))
  default = {}
}

variable "private_endpoint" {
  description = "Private endpoint settings. null = none."
  type = object({
    subnet_id   = string
    name_prefix = string
    dns_zone_id = string
  })
  default = null
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics workspace for audit logs. Used when diagnostics_enabled = true."
  type        = string
  default     = null
}

variable "diagnostics_enabled" {
  description = "Send diagnostic logs to log_analytics_workspace_id. A separate switch because the workspace ID is often unknown until apply, and count must be known at plan time."
  type        = bool
  default     = true
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
}

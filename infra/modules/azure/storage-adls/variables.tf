variable "name" {
  description = "Storage account name (3-24 lowercase alphanumerics; use module.naming)."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9]{3,24}$", var.name))
    error_message = "Storage account names must be 3-24 lowercase alphanumerics."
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

variable "replication_type" {
  description = "Replication: ZRS for dev/test, GZRS (or ZRS + Delta Deep Clone/Sharing DR) for prod."
  type        = string
  default     = "ZRS"

  validation {
    condition     = contains(["LRS", "ZRS", "GRS", "GZRS", "RAGRS", "RAGZRS"], var.replication_type)
    error_message = "replication_type must be one of LRS, ZRS, GRS, GZRS, RAGRS, RAGZRS."
  }
}

variable "containers" {
  description = "Containers (file systems) to create, e.g. [\"landing\"] or [\"managed\"]."
  type        = list(string)

  validation {
    condition     = alltrue([for c in var.containers : can(regex("^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$", c))])
    error_message = "Container names must be 3-63 lowercase alphanumerics or hyphens."
  }
}

variable "public_network_access" {
  description = "\"Disabled\" (default; access only through private endpoints and trusted Azure services such as the Databricks access connector) or \"Enabled\" (firewall still denies by default; use with allowed_ip_ranges)."
  type        = string
  default     = "Disabled"

  validation {
    condition     = contains(["Disabled", "Enabled"], var.public_network_access)
    error_message = "public_network_access must be \"Disabled\" or \"Enabled\"."
  }
}

variable "allowed_ip_ranges" {
  description = "Public IP ranges allowed through the storage firewall (only meaningful with public_network_access = \"Enabled\"), e.g. an on-prem egress range used by legacy ADF Self-hosted IR."
  type        = list(string)
  default     = []
}

variable "resource_access_rule_ids" {
  description = "Resource instance rules: Azure resource IDs (e.g. the Databricks access connector) allowed through the firewall. Required by Unity Catalog when the storage firewall is on."
  type        = list(string)
  default     = []
}

variable "private_endpoints" {
  description = "Private endpoints to create. null = none. dns_zone_ids keys: dfs, blob."
  type = object({
    subnet_id    = string
    name_prefix  = string
    dns_zone_ids = map(string)
  })
  default = null

  validation {
    condition     = var.private_endpoints == null || alltrue([for k in ["dfs", "blob"] : contains(keys(try(var.private_endpoints.dns_zone_ids, {})), k)])
    error_message = "private_endpoints.dns_zone_ids must contain dfs and blob."
  }
}

variable "blob_soft_delete_days" {
  description = "Soft delete retention for blobs (recovery from accidental deletes; 7-365)."
  type        = number
  default     = 14

  validation {
    condition     = var.blob_soft_delete_days >= 1 && var.blob_soft_delete_days <= 365
    error_message = "blob_soft_delete_days must be between 1 and 365."
  }
}

variable "container_soft_delete_days" {
  description = "Soft delete retention for containers (1-365)."
  type        = number
  default     = 14

  validation {
    condition     = var.container_soft_delete_days >= 1 && var.container_soft_delete_days <= 365
    error_message = "container_soft_delete_days must be between 1 and 365."
  }
}

variable "log_analytics_workspace_id" {
  description = "Log Analytics workspace for blob-service diagnostic logs. Used when diagnostics_enabled = true."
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

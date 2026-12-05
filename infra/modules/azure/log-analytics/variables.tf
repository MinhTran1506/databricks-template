variable "name" {
  description = "Log Analytics workspace name."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group."
  type        = string
}

variable "retention_in_days" {
  description = "Interactive retention. 30-90 days is typical; long-term audit retention belongs in Databricks system tables (system.access.audit) or an archive."
  type        = number
  default     = 90

  validation {
    condition     = var.retention_in_days >= 30 && var.retention_in_days <= 730
    error_message = "retention_in_days must be between 30 and 730."
  }
}

variable "daily_quota_gb" {
  description = "Daily ingestion cap in GB (-1 = unlimited). A cap protects against runaway diagnostic-log cost in non-prod."
  type        = number
  default     = -1
}

variable "tags" {
  description = "Tags applied to the workspace."
  type        = map(string)
}

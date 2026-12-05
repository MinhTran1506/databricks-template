variable "databricks_account_id" {
  description = "Databricks account ID (account console > top-right menu). <<FILL_ME>>"
  type        = string

  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.databricks_account_id))
    error_message = "databricks_account_id must be a GUID."
  }
}

variable "metastores" {
  description = "Metastores to create, keyed by Azure region (e.g. westeurope). Leave empty when the region already has an auto-created metastore. owner should be an account admin group."
  type = map(object({
    name  = string
    owner = string
  }))
  default = {}
}

variable "disable_legacy_features_for_new_workspaces" {
  description = "Account setting: new workspaces start without DBFS root/mounts, Hive metastore, No-isolation clusters and old runtimes. Recommended."
  type        = bool
  default     = true
}

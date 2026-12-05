# Layer 15 — account-wide singletons that must never live in an environment's state
# (destroying "dev" must not destroy the metastore that prod also uses).
#
# Usually tiny: Azure auto-creates one metastore per region when the first workspace is created,
# so `metastores` stays empty unless your account predates automatic enablement or you want the
# metastore owned by a group as code.

provider "databricks" {
  host       = "https://accounts.azuredatabricks.net"
  account_id = var.databricks_account_id
  # Auth from the environment: azure-cli locally, OIDC in CI (see docs/how-to/ci-auth.md).
}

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

resource "databricks_metastore" "this" {
  for_each = var.metastores

  name          = each.value.name
  region        = each.key
  owner         = each.value.owner
  force_destroy = false
  # No storage_root: managed storage is set per catalog (layer 30), which keeps each domain's
  # data in its own environment's storage account.
}

resource "databricks_disable_legacy_features_setting" "this" {
  count = var.disable_legacy_features_for_new_workspaces ? 1 : 0

  disable_legacy_features {
    value = true
  }
}

output "metastore_ids" {
  description = "Metastore IDs created by this layer, keyed by region. Pass to layer 20 (metastore_id) only if you created one here."
  value       = { for k, m in databricks_metastore.this : k => m.id }
}

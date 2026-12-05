output "names" {
  description = "Map of resource names keyed by resource type."
  value       = local.names

  precondition {
    condition = alltrue([
      for n in [local.names.storage_lake, local.names.storage_uc, local.names.storage_tfstate, local.names.storage_dbfs] :
      length(n) >= 3 && length(n) <= 24
    ])
    error_message = "A storage account name would exceed 24 characters. Shorten prefix, business_unit or environment."
  }

  precondition {
    condition     = length(local.names.key_vault) >= 3 && length(local.names.key_vault) <= 24
    error_message = "The Key Vault name would exceed 24 characters. Shorten prefix, business_unit or environment."
  }
}

output "service_principal_names" {
  description = "Display names for the per-environment service principals (terraform, deploy, run)."
  value       = local.service_principal_names
}

output "base" {
  description = "Hyphenated base name, for resources not covered by `names`."
  value       = local.base
}

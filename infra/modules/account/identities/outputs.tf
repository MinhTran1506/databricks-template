output "service_principal_ids" {
  description = "Databricks account IDs of the registered service principals, keyed like var.service_principals."
  value       = { for k, sp in databricks_service_principal.this : k => sp.id }
}

output "service_principal_application_ids" {
  description = "Entra application (client) IDs keyed like var.service_principals. Bundles use these for run_as and permissions."
  value       = { for k, sp in var.service_principals : k => sp.application_id }
}

output "group_ids" {
  description = "Databricks account group IDs of the workspace groups."
  value       = { for k, g in data.databricks_group.this : k => g.id }
}

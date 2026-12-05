# Contract consumed by layer 30, bundles (Phase 3) and CI (Phase 6).

output "workspace_id" {
  description = "Numeric workspace ID."
  value       = module.workspace.workspace_id
}

output "workspace_url" {
  description = "Workspace URL (use as DATABRICKS_HOST and in bundle targets)."
  value       = "https://${module.workspace.workspace_url}"
}

output "workspace_resource_id" {
  description = "Azure resource ID of the workspace."
  value       = module.workspace.id
}

output "metastore_id" {
  description = "Unity Catalog metastore ID."
  value       = module.metastore.metastore_id
}

output "service_principal_application_ids" {
  description = "Application IDs of the environment's SPs (terraform, deploy, run, plus additional)."
  value       = module.identities.service_principal_application_ids
}

output "ncc_id" {
  description = "Network connectivity configuration ID."
  value       = module.serverless_network.ncc_id
}

output "ncc_pending_approvals" {
  description = "Serverless private endpoints that still need approval on the storage accounts."
  value       = module.serverless_network.pending_approvals
}

output "usage_policy_ids" {
  description = "Serverless usage policy IDs keyed by name (empty when disabled)."
  value       = try(module.usage_policies[0].policy_ids, {})
}

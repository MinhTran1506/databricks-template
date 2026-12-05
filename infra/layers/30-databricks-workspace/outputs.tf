# Contract consumed by bundles (Phase 3: bundle variables per target) and CI (Phase 6).

output "workspace_url" {
  description = "Workspace URL (bundle target workspace.host)."
  value       = local.a.workspace_url
}

output "catalogs" {
  description = "Domain => catalog name (bundle variable catalog)."
  value       = { for d, m in module.uc_domain : d => m.catalog_name }
}

output "schemas" {
  description = "Domain => schema => <catalog>.<schema>."
  value       = { for d, m in module.uc_domain : d => m.schema_full_names }
}

output "volume_paths" {
  description = "Domain => volume => /Volumes/... path (Auto Loader sources)."
  value       = { for d, m in module.uc_domain : d => m.volume_paths }
}

output "external_location_urls" {
  description = "External location name => URL."
  value       = module.uc_storage.external_location_urls
}

output "connection_names" {
  description = "Connection key => UC connection name."
  value       = module.uc_connections.connection_names
}

output "secret_scope" {
  description = "Key Vault-backed secret scope name."
  value       = var.secret_scope.name
}

output "cluster_policy_ids" {
  description = "Policy name => ID (bundle variables for classic job clusters and gateways)."
  value       = module.cluster_policies.policy_ids
}

output "sql_warehouse_ids" {
  description = "Warehouse name => ID (bundle variable warehouse_id)."
  value       = module.sql_warehouses.warehouse_ids
}

output "sql_warehouse_http_paths" {
  description = "Warehouse name => HTTP path (Power BI connection)."
  value       = module.sql_warehouses.warehouse_http_paths
}

output "service_principal_application_ids" {
  description = "deploy/run SP application IDs (bundle run_as and CI)."
  value       = { deploy = local.sp.deploy, run = local.sp.run }
}

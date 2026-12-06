output "connection_names" {
  description = "Connection key => connection name (use in foreign catalogs and Lakeflow Connect gateways)."
  value       = { for k, c in databricks_connection.this : k => c.name }
}

output "service_credential_names" {
  description = "Service credential names."
  value       = [for c in databricks_credential.service : c.name]
}

output "foreign_catalog_names" {
  description = "Foreign catalog names (Lakehouse Federation)."
  value       = [for c in databricks_catalog.foreign : c.name]
}

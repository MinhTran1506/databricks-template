output "storage_credential_name" {
  description = "Storage credential name."
  value       = databricks_storage_credential.this.name
}

output "external_location_urls" {
  description = "External location name => URL."
  value       = { for k, l in databricks_external_location.this : k => l.url }
}

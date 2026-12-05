output "id" {
  description = "Access Connector resource ID (used by Unity Catalog storage credentials)."
  value       = azurerm_databricks_access_connector.this.id
}

output "principal_id" {
  description = "Object ID of the connector's system-assigned managed identity."
  value       = azurerm_databricks_access_connector.this.identity[0].principal_id
}

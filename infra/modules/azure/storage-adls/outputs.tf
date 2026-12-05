output "id" {
  description = "Storage account resource ID."
  value       = azurerm_storage_account.this.id
}

output "name" {
  description = "Storage account name."
  value       = azurerm_storage_account.this.name
}

output "dfs_endpoint" {
  description = "Primary DFS endpoint (https://<name>.dfs.core.windows.net/)."
  value       = azurerm_storage_account.this.primary_dfs_endpoint
}

output "container_urls" {
  description = "Map of container => abfss:// URL (root of the container), for Unity Catalog external locations."
  value       = { for c in var.containers : c => "abfss://${c}@${azurerm_storage_account.this.name}.dfs.core.windows.net/" }
}

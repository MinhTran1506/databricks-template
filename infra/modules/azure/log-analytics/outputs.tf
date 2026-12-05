output "id" {
  description = "Log Analytics workspace resource ID (target for diagnostic settings)."
  value       = azurerm_log_analytics_workspace.this.id
}

output "workspace_id" {
  description = "Log Analytics workspace (customer) ID used by queries and agents."
  value       = azurerm_log_analytics_workspace.this.workspace_id
}

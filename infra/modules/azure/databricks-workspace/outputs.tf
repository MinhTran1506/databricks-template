output "id" {
  description = "Azure resource ID of the workspace (azure_workspace_resource_id for the Databricks provider)."
  value       = azurerm_databricks_workspace.this.id
}

output "workspace_id" {
  description = "Numeric Databricks workspace ID."
  value       = azurerm_databricks_workspace.this.workspace_id
}

output "workspace_url" {
  description = "Workspace host name, e.g. adb-1234567890123456.7.azuredatabricks.net."
  value       = azurerm_databricks_workspace.this.workspace_url
}

output "managed_resource_group_id" {
  description = "ID of the Databricks-managed resource group."
  value       = azurerm_databricks_workspace.this.managed_resource_group_id
}

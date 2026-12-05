output "warehouse_ids" {
  description = "Warehouse name => ID (bundle variable warehouse_id)."
  value       = { for k, w in databricks_sql_endpoint.this : k => w.id }
}

output "warehouse_http_paths" {
  description = "Warehouse name => HTTP path (Power BI / JDBC / ODBC connection settings)."
  value       = { for k, w in databricks_sql_endpoint.this : k => w.odbc_params[0].path }
}

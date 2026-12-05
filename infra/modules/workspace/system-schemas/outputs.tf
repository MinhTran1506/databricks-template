output "readers" {
  description = "Principals granted SELECT on the enabled system schemas."
  value       = var.readers
}

output "enabled_schemas" {
  description = "Enabled system schemas (system.<name>)."
  value       = [for s in databricks_system_schema.this : "system.${s.schema}"]
}

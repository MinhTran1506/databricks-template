output "scope_names" {
  description = "Secret scope names."
  value       = [for s in databricks_secret_scope.this : s.name]
}

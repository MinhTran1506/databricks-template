output "tag_keys" {
  description = "Governed tag keys."
  value       = keys(databricks_tag_policy.this)
}

output "personal_access_tokens_enabled" {
  description = "Whether PATs can still be created in the workspace (should be false)."
  value       = !var.disable_personal_access_tokens
}

output "ip_access_list_labels" {
  description = "Labels of the IP access lists applied."
  value       = keys(databricks_ip_access_list.this)
}

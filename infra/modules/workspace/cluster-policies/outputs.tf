output "policy_ids" {
  description = "Policy name => policy ID (bundle variables such as job_cluster_policy_id)."
  value       = { for k, p in databricks_cluster_policy.this : k => p.id }
}

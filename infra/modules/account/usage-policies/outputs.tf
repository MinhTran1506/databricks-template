output "policy_ids" {
  description = "Usage policy IDs keyed by policy name (bundle variable usage_policy_id)."
  value       = { for k, p in databricks_budget_policy.this : k => p.policy_id }
}

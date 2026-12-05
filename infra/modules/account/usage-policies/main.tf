# Cost attribution and guard-rails for serverless compute.
# Classic compute gets tags from cluster policies (layer 30); serverless has no cluster, so usage
# policies are the way to attach mandatory cost tags. Both resources are PUBLIC PREVIEW; the layer
# enables them through a feature flag.

resource "databricks_budget_policy" "this" {
  for_each = var.policies

  policy_name           = each.key
  binding_workspace_ids = [var.workspace_id]

  custom_tags = [
    for k in sort(keys(each.value.custom_tags)) : {
      key   = k
      value = each.value.custom_tags[k]
    }
  ]
}

# Only principals with the policy's user role can attach it to a job or pipeline (bundle variable
# budget_policy_id). The rule set is authoritative for the policy: account admins keep full control.
resource "databricks_access_control_rule_set" "policy_users" {
  for_each = var.policies

  name = "accounts/${var.account_id}/budgetPolicies/${databricks_budget_policy.this[each.key].policy_id}/ruleSets/default"

  grant_rules {
    role       = "roles/budgetPolicy.user"
    principals = distinct(concat(var.default_users, [for g in each.value.user_groups : "groups/${g}"]))
  }
}

resource "databricks_budget" "this" {
  count = var.budget == null ? 0 : 1

  display_name = var.budget.display_name

  alert_configurations {
    time_period        = "MONTH"
    trigger_type       = "CUMULATIVE_SPENDING_EXCEEDED"
    quantity_type      = "LIST_PRICE_DOLLARS_USD"
    quantity_threshold = tostring(var.budget.monthly_limit_usd)

    dynamic "action_configurations" {
      for_each = toset(var.budget.alert_emails)

      content {
        action_type = "EMAIL_NOTIFICATION"
        target      = action_configurations.value
      }
    }
  }

  filter {
    workspace_id {
      operator = "IN"
      values   = [var.workspace_id]
    }
  }
}

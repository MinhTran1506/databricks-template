# Governed tags (tag policies): account-wide, so managed from ONE environment only.
# They keep classification/cost tags consistent, which ABAC policies and cost reports rely on.

resource "databricks_tag_policy" "this" {
  for_each = var.tag_policies

  tag_key     = each.key
  description = each.value.description
  values      = [for v in each.value.values : { name = v }]
}

resource "databricks_access_control_rule_set" "this" {
  for_each = length(var.assigners) + length(var.managers) > 0 ? var.tag_policies : {}

  name = "accounts/${var.account_id}/tagPolicies/${databricks_tag_policy.this[each.key].id}/ruleSets/default"

  dynamic "grant_rules" {
    for_each = length(var.assigners) > 0 ? [1] : []

    content {
      principals = var.assigners
      role       = "roles/tagPolicy.assigner"
    }
  }

  dynamic "grant_rules" {
    for_each = length(var.managers) > 0 ? [1] : []

    content {
      principals = var.managers
      role       = "roles/tagPolicy.manager"
    }
  }
}

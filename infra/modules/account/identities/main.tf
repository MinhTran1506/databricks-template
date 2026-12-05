# Account-level identities for one environment.
#
# - Service principals are Entra ID-managed (one identity for Azure and Databricks, federated
#   credentials for CI, no Databricks-managed secrets). This module only registers them in the
#   Databricks account and assigns them to the workspace.
# - Groups are NOT created here: Entra ID is the source of truth (automatic identity management).
#   Terraform only looks them up by name and assigns them to the workspace.
# - Rule sets grant "Service principal: User" so the CI deploy identity can set run_as to the
#   production run identity, without being able to log in as it.

resource "databricks_service_principal" "this" {
  for_each = var.service_principals

  application_id = each.value.application_id
  display_name   = each.value.display_name
  active         = true

  # With automatic identity management an SP may already exist after its first login.
  # force = true adopts the existing record instead of failing.
  force = true
}

data "databricks_group" "this" {
  for_each = var.workspace_groups

  display_name = each.key
}

locals {
  sp_assignments = {
    for k, sp in var.service_principals : "sp:${k}" => {
      principal_id = databricks_service_principal.this[k].id
      permission   = sp.workspace_permission
    } if sp.workspace_permission != null
  }

  group_assignments = {
    for name, g in var.workspace_groups : "group:${name}" => {
      principal_id = data.databricks_group.this[name].id
      permission   = g.permission
    }
  }

  manager_principals = [for g in var.service_principal_managers : "groups/${g}"]
}

resource "databricks_mws_permission_assignment" "this" {
  for_each = merge(local.sp_assignments, local.group_assignments)

  workspace_id = var.workspace_id
  principal_id = each.value.principal_id
  permissions  = [each.value.permission]
}

resource "databricks_access_control_rule_set" "service_principal_users" {
  for_each = var.service_principal_users

  name = "accounts/${var.account_id}/servicePrincipals/${var.service_principals[each.key].application_id}/ruleSets/default"

  grant_rules {
    role = "roles/servicePrincipal.user"
    principals = concat(
      [for sp in each.value.service_principals : "servicePrincipals/${var.service_principals[sp].application_id}"],
      [for g in each.value.groups : "groups/${g}"]
    )
  }

  dynamic "grant_rules" {
    for_each = length(local.manager_principals) > 0 ? [1] : []

    content {
      role       = "roles/servicePrincipal.manager"
      principals = local.manager_principals
    }
  }

  depends_on = [databricks_service_principal.this]
}

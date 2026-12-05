# Unit tests for account/identities with a mocked Databricks provider (no credentials needed).
# Run: terraform -chdir=infra/modules/account/identities init && terraform -chdir=infra/modules/account/identities test

mock_provider "databricks" {
  mock_data "databricks_group" {
    defaults = {
      id = "2001"
    }
  }

  mock_resource "databricks_service_principal" {
    defaults = {
      id = "1001"
    }
  }
}

variables {
  account_id   = "00000000-0000-0000-0000-000000000000"
  workspace_id = 1234567890123456

  service_principals = {
    terraform = { application_id = "11111111-1111-1111-1111-111111111111", display_name = "sp-dp-tf-dev", workspace_permission = "ADMIN" }
    deploy    = { application_id = "22222222-2222-2222-2222-222222222222", display_name = "sp-dp-deploy-dev", workspace_permission = "USER" }
    run       = { application_id = "33333333-3333-3333-3333-333333333333", display_name = "sp-dp-run-dev", workspace_permission = "USER" }
    external  = { application_id = "44444444-4444-4444-4444-444444444444", display_name = "sp-dp-ext-dev" }
  }

  workspace_groups = {
    "grp-platform-admins" = { permission = "ADMIN" }
    "grp-data-engineers"  = { permission = "USER" }
  }

  service_principal_users = {
    run = { service_principals = ["deploy"], groups = ["grp-platform-admins"] }
  }
}

run "assigns_only_principals_with_a_permission" {
  command = apply

  assert {
    condition = toset(keys(databricks_mws_permission_assignment.this)) == toset([
      "sp:terraform", "sp:deploy", "sp:run", "group:grp-platform-admins", "group:grp-data-engineers",
    ])
    error_message = "Service principals without workspace_permission must not be assigned to the workspace."
  }

  assert {
    condition     = databricks_mws_permission_assignment.this["sp:terraform"].permissions == toset(["ADMIN"])
    error_message = "The Terraform service principal must be workspace admin."
  }
}

run "run_as_rule_set_lets_deploy_sp_use_run_sp" {
  command = apply

  assert {
    condition     = databricks_access_control_rule_set.service_principal_users["run"].name == "accounts/00000000-0000-0000-0000-000000000000/servicePrincipals/33333333-3333-3333-3333-333333333333/ruleSets/default"
    error_message = "Rule set must target the run service principal."
  }

  assert {
    condition = anytrue([
      for r in databricks_access_control_rule_set.service_principal_users["run"].grant_rules :
      r.role == "roles/servicePrincipal.user" && contains(r.principals, "servicePrincipals/22222222-2222-2222-2222-222222222222")
    ])
    error_message = "The deploy SP must get roles/servicePrincipal.user on the run SP (needed for bundle run_as)."
  }
}

run "rejects_unknown_permission" {
  command = plan

  variables {
    workspace_groups = {
      "grp-x" = { permission = "OWNER" }
    }
  }

  expect_failures = [var.workspace_groups]
}

run "rejects_rule_for_unknown_service_principal" {
  command = plan

  variables {
    service_principal_users = {
      run = { service_principals = ["does-not-exist"] }
    }
  }

  expect_failures = [var.service_principal_users]
}

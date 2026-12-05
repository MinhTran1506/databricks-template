# Unit tests for the naming module. Pure logic: no providers, no credentials.
# Run: terraform -chdir=infra/modules/naming init && terraform -chdir=infra/modules/naming test

variables {
  prefix         = "dp"
  environment    = "dev"
  location_short = "weu"
  instance       = "001"
}

run "standard_names" {
  command = plan

  assert {
    condition     = output.names.resource_group == "rg-dp-dev-weu-001"
    error_message = "Resource group name must follow rg-<prefix>-<env>-<loc>-<instance>."
  }

  assert {
    condition     = output.names.databricks_workspace == "dbw-dp-dev-weu-001"
    error_message = "Workspace name must follow dbw-<base>."
  }

  assert {
    condition     = output.names.storage_lake == "stdpdevweu001lake"
    error_message = "Storage names are the base without hyphens plus a purpose suffix."
  }

  assert {
    condition = alltrue([
      for n in [output.names.storage_lake, output.names.storage_uc, output.names.storage_tfstate, output.names.storage_dbfs] :
      length(n) <= 24 && can(regex("^[a-z0-9]+$", n))
    ])
    error_message = "Storage account names must be <= 24 lowercase alphanumerics."
  }

  assert {
    condition     = length(output.names.key_vault) <= 24
    error_message = "Key Vault names must be <= 24 characters."
  }

  assert {
    condition     = output.service_principal_names.deploy == "sp-dp-deploy-dev"
    error_message = "Service principal names must follow sp-<prefix>-<role>-<env>."
  }
}

run "business_unit_is_included" {
  command = plan

  variables {
    business_unit = "sales"
  }

  assert {
    condition     = output.names.resource_group == "rg-dp-sales-dev-weu-001"
    error_message = "Business unit must be inserted after the prefix."
  }

  assert {
    condition     = output.service_principal_names.run == "sp-dp-sales-run-dev"
    error_message = "Business unit must be part of service principal names."
  }
}

run "rejects_uppercase_environment" {
  command = plan

  variables {
    environment = "Prod"
  }

  expect_failures = [var.environment]
}

run "rejects_names_that_would_exceed_azure_limits" {
  command = plan

  variables {
    prefix        = "abcde"
    business_unit = "supplych"
  }

  # Storage/Key Vault names would exceed 24 characters: the output precondition must fail.
  expect_failures = [output.names]
}

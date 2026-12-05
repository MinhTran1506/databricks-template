# Unit tests for workspace/uc-domain with a mocked Databricks provider.
# Run: terraform -chdir=infra/modules/workspace/uc-domain init && terraform -chdir=infra/modules/workspace/uc-domain test

mock_provider "databricks" {}

variables {
  environment          = "dev"
  domain               = "sales"
  managed_storage_root = "abfss://managed@stdpdevweu001uc.dfs.core.windows.net/"
  workspace_id         = 1234567890123456
  owner                = "grp-platform-admins"
  catalog_grants       = { "grp-sales-engineers" = ["USE_CATALOG", "BROWSE"] }
  landing_storage_root = "abfss://landing@stdpdevweu001lake.dfs.core.windows.net/"

  schemas = {
    bronze_sap = { comment = "Raw SAP extracts", grants = { "grp-sales-engineers" = ["USE_SCHEMA", "SELECT"] } }
    silver     = {}
    gold       = { grants = { "grp-sales-analysts" = ["USE_SCHEMA", "SELECT"] } }
    landing    = {}
  }

  volumes = {
    sap_files   = { schema = "landing", volume_type = "EXTERNAL", grants = { "grp-sales-engineers" = ["READ_VOLUME"] } }
    checkpoints = { schema = "silver", volume_type = "MANAGED" }
  }
}

run "catalog_follows_env_domain_convention" {
  command = apply

  assert {
    condition     = databricks_catalog.this.name == "dev_sales"
    error_message = "Catalog name must be <env>_<domain>."
  }

  assert {
    condition     = databricks_catalog.this.storage_root == "abfss://managed@stdpdevweu001uc.dfs.core.windows.net/dev_sales"
    error_message = "Each catalog gets its own managed storage path."
  }

  assert {
    condition     = databricks_catalog.this.isolation_mode == "ISOLATED"
    error_message = "Catalogs are isolated and bound to their environment's workspace."
  }

  assert {
    condition     = output.schema_full_names["gold"] == "dev_sales.gold"
    error_message = "Schema full names must be catalog.schema."
  }
}

run "only_schemas_with_grants_get_grant_resources" {
  command = apply

  assert {
    condition     = toset(keys(databricks_grants.schema)) == toset(["bronze_sap", "gold"])
    error_message = "Schemas without grants must not get an (authoritative, empty) grants resource."
  }
}

run "external_volume_path_is_derived_from_landing_root" {
  command = apply

  assert {
    condition     = databricks_volume.this["sap_files"].storage_location == "abfss://landing@stdpdevweu001lake.dfs.core.windows.net/dev_sales/sap_files"
    error_message = "External volumes live under <landing root>/<catalog>/<volume>."
  }

  assert {
    condition     = databricks_volume.this["checkpoints"].storage_location == null
    error_message = "Managed volumes must not set storage_location."
  }

  assert {
    condition     = output.volume_paths["sap_files"] == "/Volumes/dev_sales/landing/sap_files"
    error_message = "Volume path must be /Volumes/<catalog>/<schema>/<volume>."
  }
}

run "rejects_volume_in_unknown_schema" {
  command = plan

  variables {
    volumes = {
      bad = { schema = "missing", volume_type = "MANAGED" }
    }
  }

  expect_failures = [var.volumes]
}

run "rejects_invalid_domain_name" {
  command = plan

  variables {
    domain = "Sales-EU"
  }

  expect_failures = [var.domain]
}

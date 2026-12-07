# Plan-level test of the layer 30 composition with mocked providers and remote states.
# Run: terraform -chdir=infra/layers/30-databricks-workspace init -backend=false
#      terraform -chdir=infra/layers/30-databricks-workspace test

mock_provider "databricks" {}
mock_provider "azurerm" {}

override_data {
  target = data.terraform_remote_state.foundation
  values = {
    outputs = {
      resource_group_name = "rg-dp-dev-weu-001"
      subscription_id     = "00000000-0000-0000-0000-000000000000"
      access_connector    = { id = "/subscriptions/0/resourceGroups/rg/providers/Microsoft.Databricks/accessConnectors/dbac", principal_id = "p" }
      key_vault           = { id = "/subscriptions/0/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/kv", name = "kv", vault_uri = "https://kv.vault.azure.net/" }
      storage_accounts = {
        lake = { id = "lake", name = "stdpdevweu001lake", container_urls = { landing = "abfss://landing@stdpdevweu001lake.dfs.core.windows.net/" } }
        uc   = { id = "uc", name = "stdpdevweu001uc", container_urls = { managed = "abfss://managed@stdpdevweu001uc.dfs.core.windows.net/" } }
      }
    }
  }
}

override_data {
  target = data.terraform_remote_state.account
  values = {
    outputs = {
      workspace_id          = 1234567890123456
      workspace_url         = "https://adb-1234567890123456.7.azuredatabricks.net"
      workspace_resource_id = "/subscriptions/0/resourceGroups/rg/providers/Microsoft.Databricks/workspaces/dbw"
      service_principal_application_ids = {
        terraform = "11111111-1111-1111-1111-111111111111"
        deploy    = "22222222-2222-2222-2222-222222222222"
        run       = "33333333-3333-3333-3333-333333333333"
      }
    }
  }
}

variables {
  subscription_id       = "00000000-0000-0000-0000-000000000000"
  prefix                = "dp"
  environment           = "dev"
  location              = "westeurope"
  location_short        = "weu"
  tags                  = { cost_center = "CC-0000", owner = "data-platform" }
  state_backend         = { resource_group_name = "rg", storage_account_name = "st", container_name = "tfstate" }
  databricks_account_id = "00000000-0000-0000-0000-000000000000"
  groups                = { uc_owner = "grp-uc-owners-dev", platform_admins = "grp-platform-admins" }
  engineer_access       = "write"

  domains = {
    platform = { engineers_group = "grp-platform-engineers", extra_schemas = { observability = {}, reconciliation = {} } }
    sales    = { engineers_group = "grp-sales-engineers", analysts_group = "grp-sales-analysts", sources = ["sap", "crm"] }
  }

  cluster_policies = {
    job-classic = { kind = "job", node_type_ids = ["Standard_D4ds_v5"] }
  }

  sql_warehouses = {
    dev-adhoc = {}
  }
}

run "domain_conventions" {
  command = plan

  assert {
    condition     = toset(keys(module.uc_domain["sales"].schema_full_names)) == toset(["bronze_sap", "bronze_crm", "landing", "silver", "gold", "ops"])
    error_message = "A domain gets bronze_<source>, landing, silver, gold and ops schemas."
  }

  assert {
    condition     = toset(keys(module.uc_domain["platform"].schema_full_names)) == toset(["silver", "gold", "ops", "observability", "reconciliation"])
    error_message = "A domain without sources gets no landing schema."
  }

  assert {
    condition     = module.uc_domain["sales"].volume_paths["sap"] == "/Volumes/dev_sales/landing/sap"
    error_message = "Each source gets a landing volume."
  }

  assert {
    condition     = output.bundle_settings.host == "https://adb-1234567890123456.7.azuredatabricks.net" && output.bundle_settings.run_as_service_principal == "33333333-3333-3333-3333-333333333333"
    error_message = "bundle_settings exposes the values bundles/_shared/targets.yml needs."
  }

  assert {
    condition     = output.bundle_settings.warehouse_names == tolist(["dev-adhoc"]) && output.bundle_settings.catalogs["sales"] == "dev_sales"
    error_message = "bundle_settings lists warehouse names (bundle lookups) and catalogs."
  }

  assert {
    condition     = output.secret_scope == "keyvault"
    error_message = "The secret scope name is identical in every environment."
  }
}

run "shared_objects_only_where_enabled" {
  command = plan

  assert {
    condition     = length(module.system_schemas) == 0 && length(module.governed_tags) == 0
    error_message = "Shared objects must not be managed unless manage_shared_objects = true."
  }
}

run "read_only_engineers_in_prod" {
  command = plan

  variables {
    environment           = "prod"
    groups                = { uc_owner = "grp-uc-owners-prod", platform_admins = "grp-platform-admins" }
    engineer_access       = "read"
    manage_shared_objects = true
    governed_tags         = { data_classification = { values = ["public", "internal", "confidential", "restricted"] } }
  }

  assert {
    condition     = length(module.governed_tags) == 1 && length(module.system_schemas) == 1
    error_message = "The managing environment owns system schemas and governed tags."
  }

  assert {
    condition     = contains(module.system_schemas[0].readers, "33333333-3333-3333-3333-333333333333")
    error_message = "The run SP reads system tables (it owns the platform-observability views)."
  }

  assert {
    condition     = module.uc_domain["sales"].catalog_name == "prod_sales"
    error_message = "Catalog names follow the environment."
  }
}

run "ci_reads_only_where_enabled" {
  command = plan

  variables {
    domains = {
      platform  = { engineers_group = "grp-platform-engineers" }
      reference = { engineers_group = "grp-data-engineers", sources = ["files"], ci_reads = true }
      sales     = { engineers_group = "grp-sales-engineers" }
    }
  }

  assert {
    condition = toset(local.domains["reference"].catalog_grants["22222222-2222-2222-2222-222222222222"]) == toset([
      "USE_CATALOG", "USE_SCHEMA", "BROWSE", "SELECT", "EXECUTE", "READ_VOLUME",
    ])
    error_message = "ci_reads lets the deploy SP (the integration suite's identity) read the catalog."
  }

  assert {
    condition     = toset(local.domains["sales"].catalog_grants["22222222-2222-2222-2222-222222222222"]) == toset(["USE_CATALOG", "USE_SCHEMA", "BROWSE"])
    error_message = "Without ci_reads the deploy SP sees names only."
  }
}

run "ci_reads_never_in_prod" {
  command = plan

  variables {
    environment = "prod"
    groups      = { uc_owner = "grp-uc-owners-prod", platform_admins = "grp-platform-admins" }
    domains = {
      platform = { engineers_group = "grp-platform-engineers", ci_reads = true }
    }
  }

  expect_failures = [var.domains]
}

run "deploy_access_write_for_shared_dev" {
  command = plan

  variables {
    deploy_access = "write"
  }

  assert {
    condition = toset(local.domains["sales"].catalog_grants["22222222-2222-2222-2222-222222222222"]) == toset([
      "USE_CATALOG", "USE_SCHEMA", "SELECT", "MODIFY", "CREATE_SCHEMA", "CREATE_TABLE",
      "CREATE_MATERIALIZED_VIEW", "CREATE_FUNCTION", "CREATE_VOLUME", "EXECUTE", "READ_VOLUME", "WRITE_VOLUME",
      "BROWSE",
    ])
    error_message = "Development-mode bundles run as the deployer and create their schemas: the dev deploy SP writes like an engineer."
  }
}

run "deploy_access_write_never_outside_dev" {
  command = plan

  variables {
    environment   = "test"
    groups        = { uc_owner = "grp-uc-owners-test", platform_admins = "grp-platform-admins" }
    deploy_access = "write"
  }

  expect_failures = [var.deploy_access]
}

run "foreign_catalogs_on_connections" {
  command = plan

  variables {
    connections = {
      dev_synapse = { connection_type = "SQLDW", options = { host = "example.sql.azuresynapse.net", port = "1433" } }
    }
    foreign_catalogs = {
      dev_synapse_dw = { connection = "dev_synapse", database = "dw", grants = { "grp-sales-engineers" = ["USE_CATALOG", "USE_SCHEMA", "SELECT"] } }
    }
  }

  assert {
    condition     = module.uc_connections.foreign_catalog_names == ["dev_synapse_dw"]
    error_message = "Foreign catalogs are created from foreign_catalogs."
  }
}

run "foreign_catalog_needs_its_connection" {
  command = plan

  variables {
    foreign_catalogs = {
      dev_synapse_dw = { connection = "dev_missing", database = "dw" }
    }
  }

  expect_failures = [var.foreign_catalogs]
}

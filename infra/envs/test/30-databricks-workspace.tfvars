# Layer 30 — Unity Catalog objects, compute guardrails, secrets and settings (test).

databricks_account_id = "<<FILL_ME>>" # same as in 20-databricks-account.tfvars

groups = {
  uc_owner        = "grp-dbx-uc-owners-test"  # <<FILL_ME>> members: only the test Terraform SP (+ break-glass)
  platform_admins = "grp-dbx-platform-admins" # <<FILL_ME>>
}

# dev: engineers build and test directly; test/prod: read only, the run SP writes.
engineer_access = "read"

# One catalog per domain: test_<domain>. "platform" is mandatory.
domains = {
  platform = {
    comment         = "Platform operations: pipeline audit, data quality results, migration reconciliation."
    engineers_group = "grp-dbx-data-engineers"
    extra_schemas = {
      observability  = { comment = "Platform observability views over system tables (bundles/platform-observability)." }
      reconciliation = { comment = "Migration reconciliation results (legacy vs. lakehouse)." }
    }
  }

  # Example domain. <<FILL_ME>> your domains and source systems.
  sales = {
    comment         = "Sales and commercial data products."
    sources         = ["sap", "crm"]
    engineers_group = "grp-dbx-sales-engineers"
    analysts_group  = "grp-dbx-sales-analysts"
    tags            = { data_classification = "confidential" }
  }

  # Reference implementations (bundles/reference, bundles/reference-sources): every ETL pattern of
  # the template, deployed to dev and test only (the integration-test target). Not in prod.
  reference = {
    comment         = "Reference ETL/ELT scenarios (src/pipelines) and integration tests."
    sources         = ["files", "erp", "api", "events"]
    engineers_group = "grp-dbx-data-engineers"
    tags            = { data_classification = "internal" }
    # The integration suite reads what the CI runs wrote, as the deploy SP (sample data only).
    ci_reads = true
    # The converted Synapse examples and their sample data (job reference_sql_examples). The run
    # service principal writes it through its catalog grants; engineers read it.
    extra_schemas = {
      sql_examples = { comment = "Synapse migration examples on sample data (integration tests)." }
    }
  }
}

# During migration: legacy ADLS containers (written by ADF / read by Synapse) exposed read-only.
# The access connector needs Storage Blob Data Reader on those accounts.
# additional_external_locations = {
#   test_legacy_raw = { url = "abfss://raw@<legacy account>.dfs.core.windows.net/", comment = "Legacy ADF raw zone (read-only)." }
# }
additional_external_locations = {}

# Lakehouse Federation / Lakeflow Connect connections. Secrets come from the test Key Vault (names only here).
# connections = {
#   test_erp_sqlserver = {
#     connection_type = "SQLSERVER"
#     options         = { host = "<server>.database.windows.net", port = "1433", trustServerCertificate = "false" }
#     secret_options  = { user = "erp-sql-user", password = "erp-sql-password" }
#     grants          = { "grp-dbx-sales-engineers" = ["USE_CONNECTION"] }
#   }
#   test_synapse = {
#     connection_type = "SQLDW"
#     options         = { host = "<workspace>.sql.azuresynapse.net", port = "1433" }
#     secret_options  = { user = "synapse-user", password = "synapse-password" }
#   }
# }
connections = {}

# Lakehouse Federation: read-through catalogs on top of a connection above (exploration, reference
# tables, migration reconciliation). Name them <env>_<source>.
# foreign_catalogs = {
#   test_synapse_dw = {
#     connection = "test_synapse"
#     database   = "<<FILL_ME>>"
#     grants = {
#       "grp-dbx-data-engineers" = ["USE_CATALOG", "USE_SCHEMA", "SELECT"]
#       # The run service principal (application ID): the reconciliation jobs read Synapse
#       # through this catalog (migration/reconciliation).
#       "<<FILL_ME>>" = ["USE_CATALOG", "USE_SCHEMA", "SELECT"]
#     }
#   }
# }
foreign_catalogs = {}

service_credentials = {}

secret_scope = {
  name    = "keyvault"
  readers = [] # only the run SP reads secrets outside dev
}

# Classic compute guardrails (serverless is the default; see docs/decisions/compute.md).
cluster_policies = {
  "job-classic" = {
    kind          = "job"
    description   = "Classic job clusters for workloads serverless cannot run."
    node_type_ids = ["Standard_D4ds_v5", "Standard_D8ds_v5", "Standard_E8ds_v5"]
    max_workers   = 8
  }
  "lakeflow-connect-gateway" = {
    kind          = "dlt"
    description   = "Lakeflow Connect ingestion gateways (classic compute in the workspace VNet)."
    node_type_ids = ["Standard_E4ds_v5", "Standard_E8ds_v5"]
    max_workers   = 2
  }
}

sql_warehouses = {
  "test-adhoc" = {
    cluster_size     = "2X-Small"
    max_num_clusters = 1
    auto_stop_mins   = 5
    can_use          = ["grp-dbx-data-engineers", "grp-dbx-sales-engineers", "grp-dbx-sales-analysts"]
  }
  "test-etl" = {
    cluster_size     = "Small"
    max_num_clusters = 2
    can_use          = ["grp-dbx-data-engineers"]
  }
}

workspace_settings = {
  disable_legacy_dbfs            = true
  disable_legacy_access          = true
  restrict_workspace_admins      = true
  default_catalog                = "test_platform"
  disable_personal_access_tokens = true
  ip_access_lists                = {} # not needed: no public network access
}

# Metastore/account-wide objects are managed from prod only.
manage_shared_objects = false

# Layer 30 — Unity Catalog objects, compute guardrails, secrets and settings (dev).

databricks_account_id = "<<FILL_ME>>" # same as in 20-databricks-account.tfvars

groups = {
  uc_owner        = "grp-dbx-uc-owners-dev"   # <<FILL_ME>> members: only the dev Terraform SP (+ break-glass)
  platform_admins = "grp-dbx-platform-admins" # <<FILL_ME>>
}

# dev: engineers build and test directly; test/prod: read only, the run SP writes.
engineer_access = "write"
# The manual CD run deploys development-mode bundles to shared dev as the deploy SP (they run as the
# deployer and create their schemas). test/prod keep the default "names".
deploy_access = "write"

# One catalog per domain: dev_<domain>. "platform" is mandatory.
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
#   dev_legacy_raw = { url = "abfss://raw@<legacy account>.dfs.core.windows.net/", comment = "Legacy ADF raw zone (read-only)." }
# }
additional_external_locations = {}

# Lakehouse Federation / Lakeflow Connect connections. Secrets come from the dev Key Vault (names only here).
# connections = {
#   dev_erp_sqlserver = {
#     connection_type = "SQLSERVER"
#     options         = { host = "<server>.database.windows.net", port = "1433", trustServerCertificate = "false" }
#     secret_options  = { user = "erp-sql-user", password = "erp-sql-password" }
#     grants          = { "grp-dbx-sales-engineers" = ["USE_CONNECTION"] }
#   }
#   dev_synapse = {
#     connection_type = "SQLDW"
#     options         = { host = "<workspace>.sql.azuresynapse.net", port = "1433" }
#     secret_options  = { user = "synapse-user", password = "synapse-password" }
#   }
# }
connections = {}

# Lakehouse Federation: read-through catalogs on top of a connection above (exploration, reference
# tables, migration reconciliation). Name them <env>_<source>.
# foreign_catalogs = {
#   dev_synapse_dw = {
#     connection = "dev_synapse"
#     database   = "<<FILL_ME>>"
#     grants     = { "grp-dbx-data-engineers" = ["USE_CATALOG", "USE_SCHEMA", "SELECT"] }
#   }
# }
foreign_catalogs = {}

service_credentials = {}

secret_scope = {
  name    = "keyvault"
  readers = ["grp-dbx-data-engineers"] # dev only; in test/prod only the run SP reads secrets
}

# Classic compute guardrails (serverless is the default; see docs/decisions/compute.md).
cluster_policies = {
  "job-classic" = {
    kind          = "job"
    description   = "Classic job clusters for workloads serverless cannot run."
    node_type_ids = ["Standard_D4ds_v5", "Standard_D8ds_v5", "Standard_E8ds_v5"]
    max_workers   = 8
    # In dev, jobs run as the engineer who deployed them, so engineers need the job policies too.
    can_use_groups = ["grp-dbx-data-engineers", "grp-dbx-sales-engineers"]
  }
  "interactive-dedicated" = {
    kind                     = "interactive"
    description              = "Dedicated all-purpose clusters (ML, R, Scala RDD)."
    node_type_ids            = ["Standard_D4ds_v5", "Standard_E4ds_v5"]
    max_workers              = 4
    autotermination_max_mins = 60
    max_clusters_per_user    = 1
    can_use_groups           = ["grp-dbx-data-engineers", "grp-dbx-sales-engineers"]
  }
  "lakeflow-connect-gateway" = {
    kind           = "dlt"
    description    = "Lakeflow Connect ingestion gateways (classic compute in the workspace VNet)."
    node_type_ids  = ["Standard_E4ds_v5", "Standard_E8ds_v5"]
    max_workers    = 2
    can_use_groups = ["grp-dbx-data-engineers", "grp-dbx-sales-engineers"]
  }
}

sql_warehouses = {
  "dev-adhoc" = {
    cluster_size     = "2X-Small"
    max_num_clusters = 1
    auto_stop_mins   = 5
    can_use          = ["grp-dbx-data-engineers", "grp-dbx-sales-engineers", "grp-dbx-sales-analysts"]
  }
  "dev-etl" = {
    cluster_size     = "Small"
    max_num_clusters = 2
    # Dev SQL tasks and alerts run as the engineer who deployed them.
    can_use = ["grp-dbx-data-engineers", "grp-dbx-sales-engineers"]
  }
}

workspace_settings = {
  disable_legacy_dbfs            = true
  disable_legacy_access          = true
  restrict_workspace_admins      = true
  default_catalog                = "dev_platform"
  disable_personal_access_tokens = true
  ip_access_lists                = {} # not needed: no public network access
}

# Metastore/account-wide objects are managed from prod only.
manage_shared_objects = false

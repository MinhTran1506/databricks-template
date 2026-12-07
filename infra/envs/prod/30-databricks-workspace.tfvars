# Layer 30 — Unity Catalog objects, compute guardrails, secrets and settings (prod).

databricks_account_id = "<<FILL_ME>>" # same as in 20-databricks-account.tfvars

groups = {
  uc_owner        = "grp-dbx-uc-owners-prod"  # <<FILL_ME>> members: only the prod Terraform SP (+ break-glass)
  platform_admins = "grp-dbx-platform-admins" # <<FILL_ME>>
}

# dev: engineers build and test directly; test/prod: read only, the run SP writes.
engineer_access = "read"

# One catalog per domain: prod_<domain>. "platform" is mandatory.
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
}

# During migration: legacy ADLS containers (written by ADF / read by Synapse) exposed read-only.
# The access connector needs Storage Blob Data Reader on those accounts.
# additional_external_locations = {
#   prod_legacy_raw = { url = "abfss://raw@<legacy account>.dfs.core.windows.net/", comment = "Legacy ADF raw zone (read-only)." }
# }
additional_external_locations = {}

# Lakehouse Federation / Lakeflow Connect connections. Secrets come from the prod Key Vault (names only here).
# connections = {
#   prod_erp_sqlserver = {
#     connection_type = "SQLSERVER"
#     options         = { host = "<server>.database.windows.net", port = "1433", trustServerCertificate = "false" }
#     secret_options  = { user = "erp-sql-user", password = "erp-sql-password" }
#     grants          = { "grp-dbx-sales-engineers" = ["USE_CONNECTION"] }
#   }
#   prod_synapse = {
#     connection_type = "SQLDW"
#     options         = { host = "<workspace>.sql.azuresynapse.net", port = "1433" }
#     secret_options  = { user = "synapse-user", password = "synapse-password" }
#   }
# }
connections = {}

# Lakehouse Federation: read-through catalogs on top of a connection above (exploration, reference
# tables, migration reconciliation). Name them <env>_<source>.
# foreign_catalogs = {
#   prod_synapse_dw = {
#     connection = "prod_synapse"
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
  "prod-bi" = {
    cluster_size     = "Medium"
    max_num_clusters = 4
    auto_stop_mins   = 10
    can_monitor      = ["grp-dbx-data-engineers"]
    can_use          = ["grp-dbx-sales-analysts"]
  }
  "prod-adhoc" = {
    cluster_size     = "X-Small"
    max_num_clusters = 2
    auto_stop_mins   = 5
    can_use          = ["grp-dbx-data-engineers", "grp-dbx-sales-engineers", "grp-dbx-sales-analysts"]
  }
  "prod-etl" = {
    cluster_size     = "Small"
    max_num_clusters = 2
    can_use          = ["grp-dbx-data-engineers"]
  }
}

workspace_settings = {
  disable_legacy_dbfs            = true
  disable_legacy_access          = true
  restrict_workspace_admins      = true
  default_catalog                = "prod_platform"
  disable_personal_access_tokens = true
  ip_access_lists                = {} # not needed: no public network access
}

# Metastore/account-wide objects are managed from prod only (exactly one environment).
manage_shared_objects = true

# Identities that query system tables directly. The run SP of this environment is added
# automatically. Grants are metastore-wide and made only here (manage_shared_objects), so list the
# identities of the other environments too: the test run SP owns the test observability views, the
# dev deploy SP deploys shared dev, and engineers developing platform-observability or the table
# maintenance report in dev run them as themselves.
system_table_readers = [
  "grp-dbx-platform-admins", # <<FILL_ME>> add FinOps / security groups
  "<<FILL_ME>>",             # test run SP (application ID)
  "<<FILL_ME>>",             # dev deploy SP (application ID), for the shared dev deployment
  "<<FILL_ME>>",             # group of the engineers who develop platform-observability in dev
]

# Governed tags: only these values can be assigned. ABAC policies and cost reports rely on them.
governed_tags = {
  data_classification = {
    description = "Data sensitivity (drives access policies and masking)."
    values      = ["public", "internal", "confidential", "restricted"]
  }
  domain = {
    description = "Owning data domain."
    # Account-wide: every domain of every environment (dev and test also have `reference`).
    values = ["platform", "reference", "sales"] # <<FILL_ME>> keep in sync with the domains maps
  }
}

# The Terraform SPs of dev and test tag their own catalogs, so they must be assigners too.
governed_tag_assigners = [
  "servicePrincipals/<<FILL_ME>>", # dev Terraform SP application ID
  "servicePrincipals/<<FILL_ME>>", # test Terraform SP application ID
]
governed_tag_managers = ["groups/grp-dbx-platform-admins"] # <<FILL_ME>> data governance group

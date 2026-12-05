# Layer 20 — workspace and account-level configuration (dev).

databricks_account_id = "<<FILL_ME>>" # account console > user menu (GUID)

workspace = {
  public_network_access_enabled          = false # front-end Private Link only; users reach it over the corporate network
  backend_private_link_enabled           = true
  create_browser_authentication_endpoint = true # exactly ONE workspace per region/DNS zone hosts it (decide which; usually dev or a dedicated "auth" workspace)
  default_storage_firewall_enabled       = true
}

metastore = {
  metastore_id      = null  # null = use the region's metastore (auto-created by Azure)
  manage_assignment = false # true only if the account has no automatic metastore assignment
}

# Layer 00 output service_principal_application_ids.dev (or IDs from your identity team).
service_principal_application_ids = {
  terraform = "<<FILL_ME>>"
  deploy    = "<<FILL_ME>>"
  run       = "<<FILL_ME>>"
}

additional_service_principals = {}

# Entra ID groups (synced to the account by automatic identity management) => workspace permission.
# <<FILL_ME>> your group names.
workspace_groups = {
  "grp-dbx-platform-admins" = "ADMIN"
  "grp-dbx-uc-owners-dev"   = "USER"
  "grp-dbx-data-engineers"  = "USER"
  "grp-dbx-sales-engineers" = "USER"
  "grp-dbx-sales-analysts"  = "USER"
}

platform_admin_group = "grp-dbx-platform-admins" # <<FILL_ME>>

# Serverless egress control. Start in DRY_RUN, read system.access.outbound_network for denials,
# add destinations, then switch to ENFORCED.
serverless_network_policy = {
  restriction_mode              = "RESTRICTED_ACCESS"
  enforcement_mode              = "DRY_RUN"
  allowed_internet_destinations = ["pypi.org", "files.pythonhosted.org"] # PyPI for serverless environments (or a private mirror)
}

# Private endpoints from serverless compute to sources, e.g. an Azure SQL Database:
# ncc_extra_private_endpoint_rules = {
#   erp_sql = { resource_id = "/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.Sql/servers/<server>", group_id = "sqlServer" }
# }
ncc_extra_private_endpoint_rules = {}

# [PUBLIC PREVIEW] serverless usage policies: tag serverless spend per team.
usage_policies = {
  enabled = true
  policies = {
    # user_groups: engineers deploy personal dev bundles, so they attach the policy themselves.
    "dev-platform" = { custom_tags = { cost_center = "<<FILL_ME>>", domain = "platform" }, user_groups = ["grp-dbx-data-engineers"] }
    "dev-sales"    = { custom_tags = { cost_center = "<<FILL_ME>>", domain = "sales" }, user_groups = ["grp-dbx-sales-engineers"] }
  }
  budget = {
    display_name      = "dev-monthly"
    monthly_limit_usd = 2000            # <<FILL_ME>>
    alert_emails      = ["<<FILL_ME>>"] # platform team distribution list
  }
}

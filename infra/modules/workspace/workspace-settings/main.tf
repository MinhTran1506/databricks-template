# Workspace security baseline. Each setting closes a legacy path that bypasses Unity Catalog
# governance (DBFS, Hive metastore, no-isolation clusters) or long-lived credentials (PATs).

resource "databricks_disable_legacy_dbfs_setting" "this" {
  disable_legacy_dbfs {
    value = var.disable_legacy_dbfs
  }
}

resource "databricks_disable_legacy_access_setting" "this" {
  disable_legacy_access {
    value = var.disable_legacy_access
  }
}

resource "databricks_restrict_workspace_admins_setting" "this" {
  restrict_workspace_admins {
    status = var.restrict_workspace_admins ? "RESTRICT_TOKENS_AND_JOB_RUN_AS" : "ALLOW_ALL"
  }
}

resource "databricks_default_namespace_setting" "this" {
  count = var.default_catalog == null ? 0 : 1

  namespace {
    value = var.default_catalog
  }
}

resource "databricks_workspace_conf" "this" {
  custom_config = merge(
    {
      enableTokensConfig  = tostring(!var.disable_personal_access_tokens)
      enableIpAccessLists = tostring(length(var.ip_access_lists) > 0)
    },
    var.extra_workspace_conf,
  )
}

resource "databricks_ip_access_list" "this" {
  for_each = var.ip_access_lists

  label        = each.key
  list_type    = each.value.list_type
  ip_addresses = each.value.ip_addresses
  enabled      = true

  # The feature flag must be on before lists can be created.
  depends_on = [databricks_workspace_conf.this]
}

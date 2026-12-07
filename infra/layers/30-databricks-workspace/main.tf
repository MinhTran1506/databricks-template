# Layer 30: everything inside the environment's workspace and its Unity Catalog objects.
# Products (jobs, pipelines, dashboards, tables) are NOT here: bundles own them (see the
# TF-vs-bundles ownership table in the design doc). This layer provides the governed frame they
# deploy into: catalogs/schemas/volumes, storage, connections, secrets, compute guardrails.

data "terraform_remote_state" "foundation" {
  backend = "azurerm"

  config = {
    resource_group_name  = var.state_backend.resource_group_name
    storage_account_name = var.state_backend.storage_account_name
    container_name       = var.state_backend.container_name
    key                  = "${var.environment}/10-azure-foundation.tfstate"
    use_azuread_auth     = true
  }
}

data "terraform_remote_state" "account" {
  backend = "azurerm"

  config = {
    resource_group_name  = var.state_backend.resource_group_name
    storage_account_name = var.state_backend.storage_account_name
    container_name       = var.state_backend.container_name
    key                  = "${var.environment}/20-databricks-account.tfstate"
    use_azuread_auth     = true
  }
}

locals {
  f = data.terraform_remote_state.foundation.outputs
  a = data.terraform_remote_state.account.outputs

  sp = {
    terraform = local.a.service_principal_application_ids.terraform
    deploy    = local.a.service_principal_application_ids.deploy
    run       = local.a.service_principal_application_ids.run
  }

  managed_root = local.f.storage_accounts.uc.container_urls["managed"]
  landing_root = local.f.storage_accounts.lake.container_urls["landing"]

  # Privilege bundles (Unity Catalog API names). Granted at catalog level and inherited below.
  # CREATE_VOLUME: a Lakeflow Connect gateway creates its staging volume in the ops schema.
  privileges = {
    run = [
      "USE_CATALOG", "USE_SCHEMA", "SELECT", "MODIFY", "CREATE_TABLE", "CREATE_MATERIALIZED_VIEW",
      "CREATE_FUNCTION", "CREATE_VOLUME", "EXECUTE", "READ_VOLUME", "WRITE_VOLUME",
    ]
    deploy = ["USE_CATALOG", "USE_SCHEMA", "BROWSE"]
    # Domains with ci_reads: the integration suite queries the tables as the deploy SP.
    ci_reads = ["SELECT", "EXECUTE", "READ_VOLUME"]
    engineer = {
      write = [
        "USE_CATALOG", "USE_SCHEMA", "SELECT", "MODIFY", "CREATE_SCHEMA", "CREATE_TABLE",
        "CREATE_MATERIALIZED_VIEW", "CREATE_FUNCTION", "CREATE_VOLUME", "EXECUTE", "READ_VOLUME", "WRITE_VOLUME",
        "BROWSE",
      ]
      read = ["USE_CATALOG", "USE_SCHEMA", "SELECT", "EXECUTE", "READ_VOLUME", "BROWSE"]
    }
    analyst_catalog = ["USE_CATALOG", "BROWSE"]
    analyst_gold    = ["USE_SCHEMA", "SELECT", "EXECUTE"]
  }

  domains = {
    for d, cfg in var.domains : d => {
      catalog_grants = merge(
        {
          (local.sp.run) = local.privileges.run
          (local.sp.deploy) = distinct(concat(
            var.deploy_access == "write" ? local.privileges.engineer.write : local.privileges.deploy,
            cfg.ci_reads ? local.privileges.ci_reads : [],
          ))
          (cfg.engineers_group) = local.privileges.engineer[var.engineer_access]
        },
        # for-expressions (not cond ? {...} : {}) keep one result type whatever the input.
        { for g in [cfg.analysts_group] : g => local.privileges.analyst_catalog if g != null },
        cfg.extra_catalog_grants,
      )

      schemas = merge(
        { for s in cfg.sources : "bronze_${s}" => { comment = "Raw data from ${s} (bronze).", grants = {} } },
        { for s in(length(cfg.sources) > 0 ? ["landing"] : []) : s => { comment = "External volumes where source files land.", grants = {} } },
        {
          silver = { comment = "Cleansed, conformed data (silver).", grants = {} }
          gold = {
            comment = "Business-level data products (gold)."
            # Schema-level grants are authoritative: declare only the extra reader here.
            grants = { for g in [cfg.analysts_group] : g => local.privileges.analyst_gold if g != null }
          }
        },
        {
          # Every product publishes its pipeline event logs here (queried by platform-observability)
          # and keeps its run-audit tables next to them, inside the domain's own access boundary.
          ops = { comment = "Operational tables: pipeline event logs, run audit, data quality results.", grants = {} }
        },
        cfg.extra_schemas,
      )

      volumes = merge(
        { for s in cfg.sources : s => { schema = "landing", volume_type = "EXTERNAL", comment = "Landing files from ${s}.", grants = {} } },
        cfg.extra_volumes,
      )
    }
  }
}

# ---------------------------------------------------------------------------------------------
# Storage: credential + external locations
# ---------------------------------------------------------------------------------------------

module "uc_storage" {
  source = "../../modules/workspace/uc-storage"

  storage_credential_name = "${var.environment}_access_connector"
  access_connector_id     = local.f.access_connector.id
  owner                   = var.groups.uc_owner
  workspace_id            = local.a.workspace_id

  file_events = {
    resource_group  = local.f.resource_group_name
    subscription_id = local.f.subscription_id
  }

  external_locations = merge(
    {
      "${var.environment}_uc_managed" = {
        url                = local.managed_root
        comment            = "Managed storage of the ${var.environment} catalogs."
        enable_file_events = false
      }
      "${var.environment}_landing" = {
        url                = local.landing_root
        comment            = "Landing zone for source files (${var.environment})."
        enable_file_events = true
      }
    },
    var.additional_external_locations,
  )
}

# ---------------------------------------------------------------------------------------------
# Catalogs, schemas, volumes, grants
# ---------------------------------------------------------------------------------------------

module "uc_domain" {
  source   = "../../modules/workspace/uc-domain"
  for_each = var.domains

  environment                   = var.environment
  domain                        = each.key
  comment                       = each.value.comment
  owner                         = var.groups.uc_owner
  managed_storage_root          = local.managed_root
  landing_storage_root          = local.landing_root
  workspace_id                  = local.a.workspace_id
  additional_workspace_bindings = each.value.additional_workspace_bindings
  catalog_grants                = local.domains[each.key].catalog_grants
  schemas                       = local.domains[each.key].schemas
  volumes                       = local.domains[each.key].volumes
  tags                          = merge({ domain = each.key }, each.value.tags)

  # Catalog storage roots sit under the managed external location: it must exist first.
  depends_on = [module.uc_storage, module.governed_tags]
}

# ---------------------------------------------------------------------------------------------
# Connections and service credentials
# ---------------------------------------------------------------------------------------------

module "uc_connections" {
  source = "../../modules/workspace/uc-connections"

  owner        = var.groups.uc_owner
  workspace_id = local.a.workspace_id
  key_vault_id = local.f.key_vault.id
  connections  = var.connections

  foreign_catalogs = var.foreign_catalogs

  service_credentials = {
    for k, v in var.service_credentials : k => {
      access_connector_id = coalesce(v.access_connector_id, local.f.access_connector.id)
      comment             = v.comment
      grants              = v.grants
    }
  }
}

# ---------------------------------------------------------------------------------------------
# Secrets
# ---------------------------------------------------------------------------------------------

module "secret_scopes" {
  source = "../../modules/workspace/secret-scopes"

  scopes = {
    (var.secret_scope.name) = {
      key_vault_id  = local.f.key_vault.id
      key_vault_uri = local.f.key_vault.vault_uri
      acls          = merge({ for r in var.secret_scope.readers : r => "READ" }, { (local.sp.run) = "READ" })
    }
  }
}

# ---------------------------------------------------------------------------------------------
# Compute guardrails
# ---------------------------------------------------------------------------------------------

module "cluster_policies" {
  source = "../../modules/workspace/cluster-policies"

  policies = {
    for k, p in var.cluster_policies : k => {
      kind                       = p.kind
      description                = p.description
      node_type_ids              = p.node_type_ids
      max_workers                = p.max_workers
      autotermination_max_mins   = p.autotermination_max_mins
      max_clusters_per_user      = p.max_clusters_per_user
      tags                       = merge({ cost_center = var.tags.cost_center, domain = "platform" }, p.tags)
      can_use_groups             = p.can_use_groups
      can_use_service_principals = contains(["job", "dlt"], p.kind) ? [local.sp.deploy, local.sp.run] : []
    }
  }
}

module "sql_warehouses" {
  source = "../../modules/workspace/sql-warehouses"

  warehouses = {
    for k, w in var.sql_warehouses : k => {
      cluster_size     = w.cluster_size
      min_num_clusters = w.min_num_clusters
      max_num_clusters = w.max_num_clusters
      auto_stop_mins   = w.auto_stop_mins
      channel          = w.channel
      tags             = merge({ cost_center = var.tags.cost_center, environment = var.environment }, w.tags)
      can_use          = distinct(concat(w.can_use, ["sp:${local.sp.run}", "sp:${local.sp.deploy}"]))
      can_monitor      = w.can_monitor
      can_manage       = [var.groups.platform_admins]
    }
  }
}

module "workspace_settings" {
  source = "../../modules/workspace/workspace-settings"

  # default_catalog must exist before it becomes the workspace default.
  depends_on = [module.uc_domain]

  disable_legacy_dbfs            = var.workspace_settings.disable_legacy_dbfs
  disable_legacy_access          = var.workspace_settings.disable_legacy_access
  restrict_workspace_admins      = var.workspace_settings.restrict_workspace_admins
  default_catalog                = var.workspace_settings.default_catalog
  disable_personal_access_tokens = var.workspace_settings.disable_personal_access_tokens
  ip_access_lists                = var.workspace_settings.ip_access_lists
  extra_workspace_conf           = var.workspace_settings.extra_workspace_conf
}

# ---------------------------------------------------------------------------------------------
# Metastore/account-wide objects: exactly one environment (manage_shared_objects = true)
# ---------------------------------------------------------------------------------------------

module "system_schemas" {
  source = "../../modules/workspace/system-schemas"
  count  = var.manage_shared_objects ? 1 : 0

  # The run SP owns the platform-observability views; a view is evaluated with its owner's rights,
  # so readers of the views need no access to system tables themselves.
  readers = distinct(concat([local.sp.run], var.system_table_readers))
}

module "governed_tags" {
  source = "../../modules/workspace/governed-tags"
  count  = var.manage_shared_objects ? 1 : 0

  account_id   = var.databricks_account_id
  tag_policies = var.governed_tags
  assigners    = distinct(concat(["servicePrincipals/${local.sp.terraform}"], var.governed_tag_assigners))
  managers     = var.governed_tag_managers
}

# Warn (not fail) when the owner group does not look environment-specific: one owner group for
# every environment would make the dev Terraform SP an owner of prod objects.
check "uc_owner_is_environment_specific" {
  assert {
    condition     = strcontains(lower(var.groups.uc_owner), lower(var.environment))
    error_message = "groups.uc_owner (${var.groups.uc_owner}) does not contain \"${var.environment}\". Use one owner group per environment (e.g. grp-dbx-uc-owners-${var.environment}) holding only that environment's Terraform SP."
  }
}

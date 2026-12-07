# ---------------------------------------------------------------------------------------------
# Common variables (values in infra/envs/<env>/common.tfvars)
# ---------------------------------------------------------------------------------------------

variable "subscription_id" {
  description = "Azure subscription of this environment. <<FILL_ME>>"
  type        = string
}

# tflint-ignore: terraform_unused_declarations
variable "prefix" {
  description = "Naming prefix (names come from layer 10 outputs; declared for the shared common.tfvars)."
  type        = string
}

# tflint-ignore: terraform_unused_declarations
variable "business_unit" {
  description = "Optional business unit code (names come from layer 10 outputs; declared for the shared common.tfvars)."
  type        = string
  default     = null
}

variable "environment" {
  description = "Environment code."
  type        = string
}

# tflint-ignore: terraform_unused_declarations
variable "location" {
  description = "Azure region (taken from layer 10 outputs; declared for the shared common.tfvars)."
  type        = string
}

# tflint-ignore: terraform_unused_declarations
variable "location_short" {
  description = "Short region code (declared for the shared common.tfvars)."
  type        = string
}

# tflint-ignore: terraform_unused_declarations
variable "instance" {
  description = "Instance number (declared for the shared common.tfvars)."
  type        = string
  default     = "001"
}

variable "tags" {
  description = "Company tags (must include cost_center and owner)."
  type        = map(string)

  validation {
    condition     = alltrue([for k in ["cost_center", "owner"] : contains(keys(var.tags), k)])
    error_message = "tags must include cost_center and owner."
  }
}

# tflint-ignore: terraform_unused_declarations
variable "data_classification" {
  description = "Default data classification tag for platform resources."
  type        = string
  default     = "internal"
}

variable "state_backend" {
  description = "Where the remote state of the other layers lives (same values as backend.hcl)."
  type = object({
    resource_group_name  = string
    storage_account_name = string
    container_name       = string
  })
}


# ---------------------------------------------------------------------------------------------
# Layer 30 variables (values in infra/envs/<env>/30-databricks-workspace.tfvars)
# ---------------------------------------------------------------------------------------------

variable "databricks_account_id" {
  description = "Databricks account ID (used in tag-policy rule set names). <<FILL_ME>>"
  type        = string
}

variable "groups" {
  description = <<-EOT
    Account groups (synced from Entra ID by automatic identity management) used by this layer.
    uc_owner: owns every catalog, schema, volume, location and connection OF THIS ENVIRONMENT. Use a
    separate group per environment (grp-dbx-uc-owners-<env>) whose only members are this
    environment's Terraform SP and break-glass admins: the SP must be a member, otherwise it loses
    its rights on an object right after handing over ownership.
    platform_admins: CAN_MANAGE on warehouses.
  EOT
  type = object({
    uc_owner        = string
    platform_admins = string
  })
}

variable "engineer_access" {
  description = "Privileges of domain engineer groups on their catalog: write (dev: build and test, including per-developer schemas) or read (test/prod: only the run SP writes)."
  type        = string

  validation {
    condition     = contains(["write", "read"], var.engineer_access)
    error_message = "engineer_access must be write or read."
  }
}

variable "deploy_access" {
  description = <<-EOT
    What the deploy SP may do in the domain catalogs. "names" (test, prod): it deploys bundles whose
    jobs run as the run SP, so it sees names only (plus domains.<d>.ci_reads). "write" (dev only):
    the manual CD run deploys development-mode bundles to the shared dev workspace (design 8.4 Dev);
    they run as the deployer and create their own schemas, so the deploy SP gets the engineer write
    privileges.
  EOT
  type        = string
  default     = "names"

  validation {
    condition     = contains(["names", "write"], var.deploy_access)
    error_message = "deploy_access must be names or write."
  }

  validation {
    condition     = var.deploy_access == "names" || var.environment == "dev"
    error_message = "deploy_access = \"write\" is for dev only: elsewhere jobs run as the run SP."
  }
}

variable "domains" {
  description = <<-EOT
    Domain catalogs (<env>_<domain>). A "platform" entry is mandatory: <env>_platform holds
    platform operations (observability views), migration reconciliation results and shared utilities.
    sources: source systems feeding the domain. Each one gets a bronze_<source> schema and an
    external volume landing.<source> on the landing container (target of file drops / ADF copies).
    Every domain also gets silver, gold and ops (pipeline event logs, run audit) schemas.
    engineers_group: builds the domain data products. analysts_group: reads gold only.
    extra_schemas / extra_volumes / extra_catalog_grants: anything beyond the convention.
    ci_reads: the deploy SP may also read the catalog (SELECT, EXECUTE, READ_VOLUME), because the
    integration suite checks the tables CI's jobs wrote as that identity (tests/integration). Dev and
    test only; elsewhere the deploy SP sees names only.
    tags: Unity Catalog tags on the catalog (domain is added automatically).
  EOT
  type = map(object({
    comment         = optional(string)
    sources         = optional(list(string), [])
    engineers_group = string
    analysts_group  = optional(string)
    extra_schemas = optional(map(object({
      comment = optional(string)
      grants  = optional(map(list(string)), {})
    })), {})
    extra_volumes = optional(map(object({
      schema      = string
      volume_type = string
      comment     = optional(string)
      grants      = optional(map(list(string)), {})
    })), {})
    extra_catalog_grants          = optional(map(list(string)), {})
    ci_reads                      = optional(bool, false)
    tags                          = optional(map(string), {})
    additional_workspace_bindings = optional(map(string), {})
  }))

  validation {
    condition     = contains(keys(var.domains), "platform")
    error_message = "domains must contain a \"platform\" entry (the <env>_platform catalog)."
  }

  validation {
    condition     = alltrue(flatten([for d in values(var.domains) : [for s in d.sources : can(regex("^[a-z][a-z0-9_]{1,30}$", s))]]))
    error_message = "Source names must be lowercase snake_case (they become schema and volume names)."
  }

  # merge() would silently let an extra_* entry replace a convention object (and its grants).
  validation {
    condition = alltrue([for d in values(var.domains) : length(setintersection(
      keys(d.extra_schemas), concat(["landing", "silver", "gold", "ops"], [for s in d.sources : "bronze_${s}"])
    )) == 0])
    error_message = "extra_schemas must not redefine landing, silver, gold, ops or bronze_<source> schemas."
  }

  validation {
    condition     = alltrue([for d in values(var.domains) : length(setintersection(keys(d.extra_volumes), d.sources)) == 0])
    error_message = "extra_volumes must not reuse a source name (each source already has a landing volume)."
  }

  validation {
    condition     = alltrue([for d in values(var.domains) : d.analysts_group != d.engineers_group])
    error_message = "analysts_group and engineers_group must differ (the analyst grant would replace the engineer grant)."
  }

  # Integration tests run in dev and test only; prod data stays unreadable to the CI identity.
  validation {
    condition     = var.environment != "prod" || alltrue([for d in values(var.domains) : !d.ci_reads])
    error_message = "ci_reads is for dev and test domains: the prod deploy SP must not read data."
  }
}

variable "additional_external_locations" {
  description = "Extra external locations through the environment's storage credential, e.g. the legacy Synapse/ADF ADLS Gen2 containers as read_only during migration. The access connector needs Storage Blob Data Reader on those accounts (granted outside this template)."
  type = map(object({
    url                = string
    comment            = optional(string)
    read_only          = optional(bool, true)
    enable_file_events = optional(bool, false)
    grants             = optional(map(list(string)), {})
  }))
  default = {}
}

variable "connections" {
  description = "Unity Catalog connections (federation / Lakeflow Connect), see modules/workspace/uc-connections. secret_options reference secret names in the environment's Key Vault."
  type = map(object({
    connection_type = string
    comment         = optional(string)
    options         = optional(map(string), {})
    secret_options  = optional(map(string), {})
    secret_version  = optional(number, 1)
    grants          = optional(map(list(string)), {})
  }))
  default = {}
}

variable "foreign_catalogs" {
  description = "Foreign catalogs (Lakehouse Federation) on top of `connections`, see modules/workspace/uc-connections. Name them <env>_<source>, e.g. dev_synapse_dw."
  type = map(object({
    connection = string
    database   = string
    comment    = optional(string)
    grants     = optional(map(list(string)), {})
  }))
  default = {}

  # Checked here too (not only in the module), so the error names this variable in the plan.
  validation {
    condition     = alltrue([for c in values(var.foreign_catalogs) : contains(keys(var.connections), c.connection)])
    error_message = "Every foreign catalog must name a connection defined in `connections`."
  }
}

variable "service_credentials" {
  description = "UC service credentials. access_connector_id defaults to the environment's access connector."
  type = map(object({
    access_connector_id = optional(string)
    comment             = optional(string)
    grants              = optional(map(list(string)), {})
  }))
  default = {}
}

variable "secret_scope" {
  description = "The environment's Key Vault-backed secret scope. The name is the same in every environment, so code references {{secrets/<name>/<key>}} without environment logic. The run SP always gets READ."
  type = object({
    name    = optional(string, "keyvault")
    readers = optional(list(string), [])
  })
  default = {}
}

variable "cluster_policies" {
  description = "Classic compute policies, see modules/workspace/cluster-policies. cost_center (from var.tags) and domain = platform are added unless set; the deploy and run SPs get CAN_USE on job and dlt policies."
  type = map(object({
    kind                     = string
    description              = optional(string)
    node_type_ids            = list(string)
    max_workers              = optional(number, 8)
    autotermination_max_mins = optional(number, 120)
    max_clusters_per_user    = optional(number)
    tags                     = optional(map(string), {})
    can_use_groups           = optional(list(string), [])
  }))
  default = {}
}

variable "sql_warehouses" {
  description = "Serverless SQL warehouses, see modules/workspace/sql-warehouses. cost_center is added unless set; the run and deploy SPs get CAN_USE; platform_admins CAN_MANAGE."
  type = map(object({
    cluster_size     = optional(string, "Small")
    min_num_clusters = optional(number, 1)
    max_num_clusters = optional(number, 2)
    auto_stop_mins   = optional(number, 10)
    channel          = optional(string, "CHANNEL_NAME_CURRENT")
    tags             = optional(map(string), {})
    can_use          = optional(list(string), [])
    can_monitor      = optional(list(string), [])
  }))
  default = {}
}

variable "workspace_settings" {
  description = "Workspace security baseline, see modules/workspace/workspace-settings."
  type = object({
    disable_legacy_dbfs            = optional(bool, true)
    disable_legacy_access          = optional(bool, true)
    restrict_workspace_admins      = optional(bool, true)
    default_catalog                = optional(string)
    disable_personal_access_tokens = optional(bool, true)
    ip_access_lists = optional(map(object({
      list_type    = string
      ip_addresses = list(string)
    })), {})
    extra_workspace_conf = optional(map(string), {})
  })
  default = {}
}

variable "manage_shared_objects" {
  description = "true in exactly ONE environment (recommended: prod): manage metastore/account-wide objects (system schemas and their grants, governed tags). Every other environment leaves them alone."
  type        = bool
  default     = false
}

variable "system_table_readers" {
  description = "Groups (names) or service principals (application IDs) that may query system tables. Applied only where manage_shared_objects = true, so list the other environments' identities too (test run SP, dev deploy SP, engineers developing in dev)."
  type        = list(string)
  default     = []
}

variable "governed_tags" {
  description = "Governed tags (applied only when manage_shared_objects = true): tag key => allowed values."
  type = map(object({
    description = optional(string)
    values      = optional(list(string), [])
  }))
  default = {}
}

variable "governed_tag_assigners" {
  description = "ACL principal IDs allowed to assign governed tags, in addition to this environment's Terraform SP: the Terraform SPs of the other environments (servicePrincipals/<application id>) and data steward groups (groups/<name>)."
  type        = list(string)
  default     = []
}

variable "governed_tag_managers" {
  description = "ACL principal IDs allowed to edit governed tags (e.g. groups/<data governance group>)."
  type        = list(string)
  default     = []
}

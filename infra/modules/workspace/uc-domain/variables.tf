variable "environment" {
  description = "Environment code (dev, test, prod, ...). Part of the catalog name."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,5}$", var.environment))
    error_message = "environment must be 2-6 lowercase alphanumerics."
  }
}

variable "domain" {
  description = "Domain / data product area (e.g. sales, supply_chain, finance, platform). Lowercase snake_case."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9_]{1,29}$", var.domain))
    error_message = "domain must be lowercase snake_case (letters, digits, underscores), 2-30 characters."
  }
}

variable "catalog_name" {
  description = "Override the catalog name. Default \"<environment>_<domain>\" (catalog strategy option A). Use the override only for strategy B/C (see docs/decisions/catalog-strategy.md)."
  type        = string
  default     = null
}

variable "comment" {
  description = "Catalog description shown in Catalog Explorer."
  type        = string
  default     = null
}

variable "owner" {
  description = "Owner of the catalog and its schemas/volumes: a group, never a person (ownership survives staff changes)."
  type        = string
}

variable "managed_storage_root" {
  description = "abfss:// root under a Unity Catalog external location for managed storage. The catalog stores its managed tables and volumes under <root>/<catalog_name>."
  type        = string

  validation {
    condition     = startswith(var.managed_storage_root, "abfss://")
    error_message = "managed_storage_root must be an abfss:// URL."
  }
}

variable "landing_storage_root" {
  description = "abfss:// root under the landing external location. EXTERNAL volumes without an explicit storage_location are placed at <root>/<catalog_name>/<volume>. null = external volumes must set storage_location."
  type        = string
  default     = null
}

variable "workspace_id" {
  description = "Workspace bound read-write to the catalog (the environment's workspace)."
  type        = number
}

variable "additional_workspace_bindings" {
  description = "Other workspaces allowed to use the catalog: workspace ID (as string) => BINDING_TYPE_READ_ONLY | BINDING_TYPE_READ_WRITE. Example: let the prod analytics workspace read prod_sales."
  type        = map(string)
  default     = {}

  validation {
    condition     = alltrue([for b in values(var.additional_workspace_bindings) : contains(["BINDING_TYPE_READ_ONLY", "BINDING_TYPE_READ_WRITE"], b)])
    error_message = "Binding type must be BINDING_TYPE_READ_ONLY or BINDING_TYPE_READ_WRITE."
  }
}

variable "catalog_grants" {
  description = "Catalog-level grants: principal => privileges (API names, e.g. USE_CATALOG, BROWSE, CREATE_SCHEMA). Authoritative: anything not listed is revoked."
  type        = map(list(string))
  default     = {}
}

variable "schemas" {
  description = "Schemas to create, keyed by name (e.g. bronze_sap, silver, gold, landing, ops). grants are authoritative per schema; omit grants to leave the schema's grants unmanaged."
  type = map(object({
    comment    = optional(string)
    properties = optional(map(string), {})
    grants     = optional(map(list(string)), {})
  }))
  default = {}

  validation {
    condition     = alltrue([for s in keys(var.schemas) : can(regex("^[a-z][a-z0-9_]{0,62}$", s))])
    error_message = "Schema names must be lowercase snake_case."
  }
}

variable "volumes" {
  description = "Volumes keyed by name. MANAGED = files in the catalog's managed storage (checkpoints, exports). EXTERNAL = files that land from outside (source extracts, ADF copies) under the landing location."
  type = map(object({
    schema           = string
    volume_type      = string
    storage_location = optional(string)
    comment          = optional(string)
    grants           = optional(map(list(string)), {})
  }))
  default = {}

  validation {
    condition     = alltrue([for v in values(var.volumes) : contains(["MANAGED", "EXTERNAL"], v.volume_type)])
    error_message = "volume_type must be MANAGED or EXTERNAL."
  }

  validation {
    condition     = alltrue([for v in values(var.volumes) : contains(keys(var.schemas), v.schema)])
    error_message = "Every volume's schema must be declared in var.schemas."
  }
}

variable "tags" {
  description = "Unity Catalog tags set on the catalog (e.g. domain, data_classification, cost_center). Keys governed by tag policies must use allowed values."
  type        = map(string)
  default     = {}
}

variable "predictive_optimization" {
  description = "Predictive optimization for managed tables in this catalog: ENABLE (default; runs OPTIMIZE/VACUUM/ANALYZE and powers CLUSTER BY AUTO), DISABLE or INHERIT."
  type        = string
  default     = "ENABLE"

  validation {
    condition     = contains(["ENABLE", "DISABLE", "INHERIT"], var.predictive_optimization)
    error_message = "predictive_optimization must be ENABLE, DISABLE or INHERIT."
  }
}

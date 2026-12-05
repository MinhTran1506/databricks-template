variable "storage_credential_name" {
  description = "Name of the Unity Catalog storage credential backed by the environment's access connector (e.g. dev_lake_credential)."
  type        = string
}

variable "access_connector_id" {
  description = "Azure resource ID of the Databricks access connector (layer 10 output access_connector.id)."
  type        = string
}

variable "owner" {
  description = "Owner (group) of the credential and external locations."
  type        = string
}

variable "workspace_id" {
  description = "Workspace bound to the credential and every external location (ISOLATED securables)."
  type        = number
}

variable "credential_grants" {
  description = "Grants on the storage credential: principal => privileges. Normally empty: only admins create external locations, and they do it here."
  type        = map(list(string))
  default     = {}
}

variable "file_events" {
  description = "Azure resource group and subscription where Databricks creates the managed file-event queue (Event Grid + Storage Queue). Required when any external location enables file events. The access connector needs the roles granted by layer 10 (file_events_automatic_setup = true)."
  type = object({
    resource_group  = string
    subscription_id = string
  })
  default = null
}

variable "external_locations" {
  description = <<-EOT
    External locations keyed by UC name. url is an abfss:// container (or path) URL.
    enable_file_events = true (recommended for Auto Loader / file-arrival triggers): scalable, cheap
    change detection without directory listing.
    read_only = true for locations that UC must never write to (e.g. a source system's export area).
    grants: principal => privileges (READ_FILES, WRITE_FILES, CREATE_EXTERNAL_VOLUME,
    CREATE_EXTERNAL_TABLE, CREATE_MANAGED_STORAGE, BROWSE). Authoritative when set.
  EOT
  type = map(object({
    url                = string
    comment            = optional(string)
    read_only          = optional(bool, false)
    enable_file_events = optional(bool, true)
    grants             = optional(map(list(string)), {})
  }))

  validation {
    condition     = alltrue([for l in values(var.external_locations) : startswith(l.url, "abfss://")])
    error_message = "External location URLs must start with abfss:// (ADLS Gen2)."
  }
}

variable "owner" {
  description = "Owner (group) of connections and service credentials."
  type        = string
}

variable "workspace_id" {
  description = "Workspace bound to the service credentials (ISOLATED)."
  type        = number
}

variable "key_vault_id" {
  description = "Azure Key Vault holding connection secrets (layer 10 output key_vault.id). Terraform reads them ephemerally: secret values never reach the state or the plan."
  type        = string
  default     = null
}

variable "connections" {
  description = <<-EOT
    Unity Catalog connections keyed by name, used by Lakehouse Federation (foreign catalogs) and
    Lakeflow Connect (ingestion gateways).
    connection_type: SQLSERVER, SQLDW (Azure Synapse dedicated/serverless SQL), POSTGRESQL, ORACLE, MYSQL, SNOWFLAKE, ...
    options: non-secret options (host, port, trustServerCertificate, ...).
    secret_options: option key => Key Vault secret NAME (e.g. { user = "sqlsrv-erp-user", password = "sqlsrv-erp-password" }).
    secret_version: increment after rotating a secret in Key Vault to push the new value
    (write-only options are not compared, so Terraform cannot detect the change itself).
    grants: principal => privileges (USE_CONNECTION, CREATE_FOREIGN_CATALOG, MANAGE).
  EOT
  type = map(object({
    connection_type = string
    comment         = optional(string)
    options         = optional(map(string), {})
    secret_options  = optional(map(string), {})
    secret_version  = optional(number, 1)
    grants          = optional(map(list(string)), {})
  }))
  default = {}

  validation {
    condition     = alltrue([for c in values(var.connections) : c.connection_type == upper(c.connection_type)])
    error_message = "connection_type must be an upper-case API value such as SQLSERVER or SQLDW."
  }
}

variable "service_credentials" {
  description = <<-EOT
    UC service credentials keyed by name (purpose SERVICE): let code reach Azure services
    (Key Vault, Event Hubs, Service Bus, Azure OpenAI...) with a managed identity through
    dbutils.credentials.getServiceCredentialsProvider(<name>), without secrets.
    access_connector_id: an access connector whose identity holds the needed Azure roles.
    grants: principal => privileges (ACCESS, MANAGE).
  EOT
  type = map(object({
    access_connector_id = string
    comment             = optional(string)
    grants              = optional(map(list(string)), {})
  }))
  default = {}
}

variable "foreign_catalogs" {
  description = <<-EOT
    Foreign catalogs (Lakehouse Federation) keyed by catalog name, e.g. dev_synapse_dw.
    connection: key of `connections` (must exist in the same map).
    database: database on the source server.
    grants: principal => privileges (USE_CATALOG, USE_SCHEMA, SELECT, BROWSE).
  EOT
  type = map(object({
    connection = string
    database   = string
    comment    = optional(string)
    grants     = optional(map(list(string)), {})
  }))
  default = {}

  validation {
    condition     = alltrue([for c in values(var.foreign_catalogs) : contains(keys(var.connections), c.connection)])
    error_message = "Every foreign catalog must name a connection defined in `connections`."
  }
}

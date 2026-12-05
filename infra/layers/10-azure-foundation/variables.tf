# ---------------------------------------------------------------------------------------------
# Common variables (same declaration in every layer; values in infra/envs/<env>/common.tfvars)
# ---------------------------------------------------------------------------------------------

variable "subscription_id" {
  description = "Azure subscription that hosts this environment. <<FILL_ME>>"
  type        = string

  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.subscription_id))
    error_message = "subscription_id must be a GUID."
  }
}

variable "prefix" {
  description = "Naming prefix (2-5 lowercase alphanumerics). <<FILL_ME>>"
  type        = string
}

variable "business_unit" {
  description = "Optional business unit code included in names when one environment hosts several business units' Azure resources."
  type        = string
  default     = null
}

variable "environment" {
  description = "Environment code: dev, test, uat, prod, ..."
  type        = string
}

variable "location" {
  description = "Azure region, e.g. westeurope. <<FILL_ME>>"
  type        = string
}

variable "location_short" {
  description = "Short region code used in names, e.g. weu. <<FILL_ME>>"
  type        = string
}

variable "instance" {
  description = "Instance number for side-by-side copies of an environment."
  type        = string
  default     = "001"
}

variable "tags" {
  description = "Company tags. Must contain cost_center and owner; environment, domain, data_classification, managed_by and layer are added automatically."
  type        = map(string)

  validation {
    condition     = alltrue([for k in ["cost_center", "owner"] : contains(keys(var.tags), k) && length(trimspace(lookup(var.tags, k, ""))) > 0])
    error_message = "tags must include non-empty cost_center and owner."
  }
}

variable "data_classification" {
  description = "Default data classification tag for platform resources (public, internal, confidential, restricted)."
  type        = string
  default     = "internal"

  validation {
    condition     = contains(["public", "internal", "confidential", "restricted"], var.data_classification)
    error_message = "data_classification must be public, internal, confidential or restricted."
  }
}

# tflint-ignore: terraform_unused_declarations
variable "state_backend" {
  description = "Remote state location (declared so common.tfvars can be shared by all layers; layer 10 reads no other state)."
  type = object({
    resource_group_name  = string
    storage_account_name = string
    container_name       = string
  })
  default = null
}

# ---------------------------------------------------------------------------------------------
# Layer 10 variables
# ---------------------------------------------------------------------------------------------

variable "network" {
  description = "Spoke network settings. See modules/azure/network for sizing guidance."
  type = object({
    address_space = list(string)
    subnet_cidrs = object({
      host              = string
      container         = string
      private_endpoints = string
    })
    egress_mode             = optional(string, "nat_gateway")
    hub_firewall_private_ip = optional(string)
    dns_servers             = optional(list(string), [])
    nat_gateway_zones       = optional(list(string), [])
  })
}

variable "private_dns" {
  description = "Private DNS: create zones here (\"create\") or reuse hub zones (\"existing\" + zone IDs)."
  type = object({
    mode              = optional(string, "create")
    existing_zone_ids = optional(map(string), {})
  })
  default = {}
}

variable "storage" {
  description = "ADLS Gen2 settings. lake = landing/raw files (external volumes); uc = Unity Catalog managed storage for catalogs."
  type = object({
    replication_type      = optional(string, "ZRS")
    public_network_access = optional(string, "Disabled")
    allowed_ip_ranges     = optional(list(string), [])
    lake_containers       = optional(list(string), ["landing"])
    uc_containers         = optional(list(string), ["managed"])
    soft_delete_days      = optional(number, 14)
  })
  default = {}

  validation {
    # Layer 30 builds external locations on these two containers.
    condition     = contains(var.storage.lake_containers, "landing") && contains(var.storage.uc_containers, "managed")
    error_message = "storage.lake_containers must include \"landing\" and storage.uc_containers must include \"managed\" (used by layer 30)."
  }
}

variable "key_vault" {
  description = "Key Vault backing Databricks secret scopes."
  type = object({
    sku_name                = optional(string, "standard")
    secret_admin_object_ids = optional(list(string), [])
    allowed_ip_ranges       = optional(list(string), [])
  })
  default = {}
}

variable "azure_databricks_enterprise_app_object_id" {
  description = "Object ID of the first-party \"AzureDatabricks\" enterprise application in YOUR tenant (app ID 2ff814a6-3304-4ab8-85cb-cd0e6f879c1d). Get it with: az ad sp show --id 2ff814a6-3304-4ab8-85cb-cd0e6f879c1d --query id -o tsv. Needed so Key Vault-backed secret scopes can read secrets. <<FILL_ME>>"
  type        = string

  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.azure_databricks_enterprise_app_object_id))
    error_message = "azure_databricks_enterprise_app_object_id must be a GUID."
  }
}

variable "terraform_principal_object_id" {
  description = "Object ID of this environment's Terraform service principal (layer 00 creates it). Gets the Key Vault access policy for connection secrets. null = whoever runs Terraform (only for the very first run)."
  type        = string
  default     = null
}

variable "log_analytics" {
  description = "Log Analytics settings."
  type = object({
    retention_in_days = optional(number, 90)
    daily_quota_gb    = optional(number, -1)
  })
  default = {}
}

variable "file_events_automatic_setup" {
  description = "Grant the access connector the roles Databricks needs to create file-event queues/subscriptions itself (recommended). false = you create them (\"Provided\" mode)."
  type        = bool
  default     = true
}

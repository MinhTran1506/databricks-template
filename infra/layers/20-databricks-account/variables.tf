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
# Layer 20 variables
# ---------------------------------------------------------------------------------------------

variable "databricks_account_id" {
  description = "Databricks account ID. <<FILL_ME>>"
  type        = string
}

variable "workspace" {
  description = "Workspace hardening options. See modules/azure/databricks-workspace for details."
  type = object({
    public_network_access_enabled          = optional(bool, false)
    backend_private_link_enabled           = optional(bool, true)
    create_browser_authentication_endpoint = optional(bool, false)
    default_storage_firewall_enabled       = optional(bool, true)
    customer_managed_keys = optional(object({
      managed_services_key_id    = optional(string)
      managed_disk_key_id        = optional(string)
      managed_disk_auto_rotation = optional(bool, true)
      dbfs_cmk_enabled           = optional(bool, false)
    }), {})
    enhanced_security_compliance = optional(object({
      automatic_cluster_update_enabled      = optional(bool, false)
      compliance_security_profile_enabled   = optional(bool, false)
      compliance_security_profile_standards = optional(list(string), [])
      enhanced_security_monitoring_enabled  = optional(bool, false)
    }), {})
  })
  default = {}
}

variable "metastore" {
  description = "Metastore attachment. metastore_id = null looks up the region's metastore; manage_assignment = true creates the assignment (only for accounts without automatic enablement)."
  type = object({
    metastore_id      = optional(string)
    manage_assignment = optional(bool, false)
  })
  default = {}
}

variable "service_principal_application_ids" {
  description = "Entra application (client) IDs of this environment's service principals (created by layer 00 or your identity team). terraform = runs layers 20/30 (workspace admin), deploy = CI bundle deployments, run = run_as identity of production jobs/pipelines. <<FILL_ME>>"
  type = object({
    terraform = string
    deploy    = string
    run       = string
  })
}

variable "additional_service_principals" {
  description = "Extra Entra service principals to register (e.g. an ADF managed identity that triggers jobs during migration), keyed by label."
  type = map(object({
    application_id       = string
    display_name         = string
    workspace_permission = optional(string)
  }))
  default = {}
}

variable "workspace_groups" {
  description = "Entra ID groups assigned to the workspace: display name => ADMIN | USER. <<FILL_ME>> with your group names."
  type        = map(string)
  default     = {}
}

variable "platform_admin_group" {
  description = "Account group that manages the environment's service principals (roles/servicePrincipal.manager). <<FILL_ME>>"
  type        = string
}

variable "serverless_network_policy" {
  description = "Serverless egress policy (null = full access). Start in DRY_RUN, then ENFORCED."
  type = object({
    restriction_mode              = optional(string, "RESTRICTED_ACCESS")
    enforcement_mode              = optional(string, "DRY_RUN")
    allowed_internet_destinations = optional(list(string), [])
  })
  default = {}
}

variable "ncc_extra_private_endpoint_rules" {
  description = "Extra NCC private endpoints for serverless (e.g. an Azure SQL source: { resource_id = ..., group_id = \"sqlServer\" })."
  type = map(object({
    resource_id = string
    group_id    = string
  }))
  default = {}
}

variable "usage_policies" {
  description = "Serverless usage policies [PUBLIC PREVIEW]: enabled flag, policies keyed by name with their cost tags, optional monthly budget alert."
  type = object({
    enabled = optional(bool, false)
    policies = optional(map(object({
      custom_tags = map(string)
      user_groups = optional(list(string), [])
    })), {})
    budget = optional(object({
      display_name      = string
      monthly_limit_usd = number
      alert_emails      = list(string)
    }))
  })
  default = {}
}

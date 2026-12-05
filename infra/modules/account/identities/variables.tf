variable "account_id" {
  description = "Databricks account ID (used in access-control rule set names)."
  type        = string
}

variable "workspace_id" {
  description = "Numeric workspace ID that principals are assigned to."
  type        = number
}

variable "service_principals" {
  description = <<-EOT
    Entra ID-managed service principals to register in the Databricks account, keyed by a role label
    (e.g. terraform, deploy, run). application_id is the Entra app (client) ID. workspace_permission:
    "ADMIN", "USER" or null (registered in the account but not assigned to this workspace).
  EOT
  type = map(object({
    application_id       = string
    display_name         = string
    workspace_permission = optional(string)
  }))

  validation {
    condition     = alltrue([for sp in values(var.service_principals) : sp.workspace_permission == null || contains(["ADMIN", "USER"], coalesce(sp.workspace_permission, "USER"))])
    error_message = "workspace_permission must be \"ADMIN\", \"USER\" or null."
  }

  validation {
    condition     = alltrue([for sp in values(var.service_principals) : can(regex("^[0-9a-fA-F-]{36}$", sp.application_id))])
    error_message = "application_id must be an Entra ID application (client) ID GUID."
  }
}

variable "workspace_groups" {
  description = <<-EOT
    Entra ID groups (by display name) to assign to the workspace. With automatic identity management the
    group must already exist in the Databricks account: it appears after it is first added from the
    account console or referenced via the external identities API (see docs/how-to/onboard-user-or-group.md).
  EOT
  type = map(object({
    permission = string
  }))
  default = {}

  validation {
    condition     = alltrue([for g in values(var.workspace_groups) : contains(["ADMIN", "USER"], g.permission)])
    error_message = "Group permission must be \"ADMIN\" or \"USER\"."
  }
}

variable "service_principal_users" {
  description = <<-EOT
    Who may act as (run as) a service principal: map of target SP key => principals that get
    roles/servicePrincipal.user on it. Bundles need this so the deploy SP can set run_as to the run SP.
    Group names are Databricks account group display names.
  EOT
  type = map(object({
    service_principals = optional(list(string), [])
    groups             = optional(list(string), [])
  }))
  default = {}

  validation {
    condition = alltrue(flatten([
      for target, cfg in var.service_principal_users : concat(
        [contains(keys(var.service_principals), target)],
        [for sp in cfg.service_principals : contains(keys(var.service_principals), sp)]
      )
    ]))
    error_message = "service_principal_users keys and service_principals entries must be keys of var.service_principals."
  }
}

variable "service_principal_managers" {
  description = "Account group display names that get roles/servicePrincipal.manager on every SP in this module (e.g. the platform admin group). Rule sets are authoritative, so list every intended manager."
  type        = list(string)
  default     = []
}

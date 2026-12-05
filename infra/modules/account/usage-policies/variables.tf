variable "account_id" {
  description = "Databricks account ID (rule-set names)."
  type        = string
}

variable "default_users" {
  description = "Principals (servicePrincipals/<application id>, groups/<name>) that may use every policy, e.g. the deploy and run SPs."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for p in var.default_users : can(regex("^(servicePrincipals|groups|users)/.+$", p))])
    error_message = "default_users entries must look like servicePrincipals/<id>, groups/<name> or users/<email>."
  }
}

variable "workspace_id" {
  description = "Numeric workspace ID the policies are bound to and the budget filters on."
  type        = number
}

variable "policies" {
  description = <<-EOT
    Serverless usage policies (formerly "serverless budget policies") [PUBLIC PREVIEW], keyed by policy name.
    custom_tags are stamped on every serverless usage record of jobs/pipelines/notebooks that use the policy,
    so cost lands on the right cost center in system.billing.usage. Bundles reference a policy with budget_policy_id.
    user_groups: extra groups that may attach the policy (e.g. engineers deploying personal dev bundles).
  EOT
  type = map(object({
    custom_tags = map(string)
    user_groups = optional(list(string), [])
  }))
  default = {}
}

variable "budget" {
  description = "Optional monthly account budget alert for this workspace [PUBLIC PREVIEW]. Alerts only; budgets never stop workloads."
  type = object({
    display_name      = string
    monthly_limit_usd = number
    alert_emails      = list(string)
  })
  default = null

  validation {
    condition     = var.budget == null || try(var.budget.monthly_limit_usd > 0, false)
    error_message = "budget.monthly_limit_usd must be greater than 0."
  }
}

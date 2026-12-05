variable "workspace_id" {
  description = "Numeric workspace ID the policies are bound to and the budget filters on."
  type        = number
}

variable "policies" {
  description = <<-EOT
    Serverless usage policies (formerly "serverless budget policies") [PUBLIC PREVIEW], keyed by policy name.
    custom_tags are stamped on every serverless usage record of jobs/pipelines/notebooks that use the policy,
    so cost lands on the right cost center in system.billing.usage. Bundles reference a policy with usage_policy_id.
  EOT
  type = map(object({
    custom_tags = map(string)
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

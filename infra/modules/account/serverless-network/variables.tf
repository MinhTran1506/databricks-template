variable "name" {
  description = "Network connectivity configuration (NCC) name."
  type        = string
}

variable "region" {
  description = "Azure region; must match the workspace region."
  type        = string
}

variable "workspace_id" {
  description = "Numeric workspace ID bound to the NCC and network policy."
  type        = number
}

variable "private_endpoint_rules" {
  description = <<-EOT
    Private endpoints from Databricks serverless compute to your Azure resources, keyed by a stable
    label (e.g. uc_dfs). group_id is the Private Link sub-resource (dfs, blob, sqlServer, vault, ...).
    Every new endpoint is created PENDING and must be approved on the target resource within 14 days
    (output pending_approvals lists the command).
  EOT
  type = map(object({
    resource_id = string
    group_id    = string
  }))
  default = {}
}

variable "network_policy" {
  description = <<-EOT
    Serverless egress control. null = keep the account default (full internet access).
    restriction_mode RESTRICTED_ACCESS blocks everything except Unity Catalog-governed storage and the
    allow-lists. Start with enforcement_mode = "DRY_RUN" (logs violations to system.access.outbound_network)
    and switch to "ENFORCED" once the logs are clean.
  EOT
  type = object({
    name                          = string
    restriction_mode              = optional(string, "RESTRICTED_ACCESS")
    enforcement_mode              = optional(string, "DRY_RUN")
    allowed_internet_destinations = optional(list(string), [])
    allowed_storage_destinations = optional(list(object({
      account = string
      service = string
    })), [])
  })
  default = null

  validation {
    condition     = var.network_policy == null || contains(["FULL_ACCESS", "RESTRICTED_ACCESS"], try(var.network_policy.restriction_mode, ""))
    error_message = "network_policy.restriction_mode must be FULL_ACCESS or RESTRICTED_ACCESS."
  }

  validation {
    condition     = var.network_policy == null || contains(["DRY_RUN", "ENFORCED"], try(var.network_policy.enforcement_mode, ""))
    error_message = "network_policy.enforcement_mode must be DRY_RUN or ENFORCED."
  }
}

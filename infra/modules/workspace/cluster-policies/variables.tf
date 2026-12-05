variable "policies" {
  description = <<-EOT
    Cluster policies keyed by policy name. Serverless is the default compute; these policies only
    govern the classic compute that is still needed:
      kind = "job"         classic job clusters (workloads serverless cannot run: custom JARs with
                           native libs, GPUs, specific Spark configs, private network to on-prem
                           without NCC coverage).
      kind = "interactive" dedicated all-purpose clusters (ML/R/Scala RDD work); auto-terminating.
      kind = "dlt"         classic pipeline compute, mainly the Lakeflow Connect ingestion gateway
                           (gateways run on classic compute in the workspace VNet to reach sources).
    tags: mandatory custom tags fixed on every cluster (cost attribution in system.billing).
    node_type_ids: allowed VM sizes; the first one is the default.
    can_use_groups / can_use_service_principals (application IDs): who may use the policy.
  EOT
  type = map(object({
    kind                       = string
    description                = optional(string)
    node_type_ids              = list(string)
    max_workers                = optional(number, 8)
    autotermination_max_mins   = optional(number, 120)
    max_clusters_per_user      = optional(number)
    tags                       = map(string)
    can_use_groups             = optional(list(string), [])
    can_use_service_principals = optional(list(string), [])
  }))

  validation {
    condition     = alltrue([for p in values(var.policies) : contains(["job", "interactive", "dlt"], p.kind)])
    error_message = "kind must be job, interactive or dlt."
  }

  validation {
    condition     = alltrue([for p in values(var.policies) : length(p.node_type_ids) > 0])
    error_message = "Every policy needs at least one node type."
  }

  validation {
    condition     = alltrue([for p in values(var.policies) : alltrue([for k in ["cost_center", "domain"] : contains(keys(p.tags), k)])])
    error_message = "Every policy must fix at least the cost_center and domain tags."
  }
}

variable "warehouses" {
  description = <<-EOT
    Serverless SQL warehouses keyed by name. Typical set per environment:
      <env>-bi   Power BI / AI-BI dashboards (larger, scales out for concurrency)
      <env>-etl  dbt / SQL tasks in jobs
      <env>-adhoc analysts and the SQL editor (small, short auto-stop)
    Serverless starts in seconds, so short auto_stop_mins cost nothing in latency.
    can_use: principals that may run queries; can_monitor: may see query history;
    can_manage: may edit the warehouse (keep to the platform team).
    Principals are group names, or service principal application IDs prefixed with "sp:".
  EOT
  type = map(object({
    cluster_size     = optional(string, "Small")
    min_num_clusters = optional(number, 1)
    max_num_clusters = optional(number, 2)
    auto_stop_mins   = optional(number, 10)
    channel          = optional(string, "CHANNEL_NAME_CURRENT")
    tags             = map(string)
    can_use          = optional(list(string), [])
    can_monitor      = optional(list(string), [])
    can_manage       = optional(list(string), [])
  }))

  validation {
    condition = alltrue([for w in values(var.warehouses) : contains(
      ["2X-Small", "X-Small", "Small", "Medium", "Large", "X-Large", "2X-Large", "3X-Large", "4X-Large"], w.cluster_size
    )])
    error_message = "cluster_size must be a valid SQL warehouse size (2X-Small ... 4X-Large)."
  }

  validation {
    condition     = alltrue([for w in values(var.warehouses) : w.auto_stop_mins >= 5])
    error_message = "auto_stop_mins must be at least 5 (0 = never stop is not allowed by this template)."
  }

  validation {
    condition     = alltrue([for w in values(var.warehouses) : contains(["CHANNEL_NAME_CURRENT", "CHANNEL_NAME_PREVIEW"], w.channel)])
    error_message = "channel must be CHANNEL_NAME_CURRENT or CHANNEL_NAME_PREVIEW."
  }

  validation {
    condition     = alltrue([for w in values(var.warehouses) : contains(keys(w.tags), "cost_center")])
    error_message = "Every warehouse must carry a cost_center tag."
  }
}

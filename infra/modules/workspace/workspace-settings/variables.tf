variable "disable_legacy_dbfs" {
  description = "Disable DBFS root and mounts access (legacy; data lives in Unity Catalog volumes/tables)."
  type        = bool
  default     = true
}

variable "disable_legacy_access" {
  description = "Disable legacy access: Hive metastore, no-isolation clusters, DBFS mounts and credential passthrough. Unity Catalog only."
  type        = bool
  default     = true
}

variable "restrict_workspace_admins" {
  description = "RESTRICT_TOKENS_AND_JOB_RUN_AS: workspace admins cannot create tokens for other principals or set a job's run_as to a principal they do not hold the servicePrincipal.user role on. Requires an account admin to apply."
  type        = bool
  default     = true
}

variable "default_catalog" {
  description = "Default catalog for unqualified names in SQL and notebooks (e.g. dev_sandbox). null = leave the workspace default. Code in this template always uses fully qualified names, so this only helps ad-hoc work."
  type        = string
  default     = null
}

variable "disable_personal_access_tokens" {
  description = "Turn off PAT creation (enableTokensConfig=false). Every client uses OAuth (users: U2M; automation: SP with workload identity federation). Set false only while migrating a tool that cannot do OAuth yet, and document it."
  type        = bool
  default     = true
}

variable "ip_access_lists" {
  description = "Workspace IP access lists (front-end restriction when the workspace keeps public access). label => { list_type = ALLOW|BLOCK, ip_addresses = [CIDRs] }. Empty = feature not enabled. Not needed when public network access is disabled (Private Link only)."
  type = map(object({
    list_type    = string
    ip_addresses = list(string)
  }))
  default = {}

  validation {
    condition     = alltrue([for l in values(var.ip_access_lists) : contains(["ALLOW", "BLOCK"], l.list_type)])
    error_message = "list_type must be ALLOW or BLOCK."
  }
}

variable "extra_workspace_conf" {
  description = "Additional workspace_conf keys (string values \"true\"/\"false\"), e.g. { enableResultsDownloading = \"false\" } for highly confidential workspaces."
  type        = map(string)
  default     = {}
}

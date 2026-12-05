variable "region" {
  description = "Azure region of the workspace; the regional Unity Catalog metastore is looked up by it."
  type        = string
}

variable "metastore_id" {
  description = "Explicit metastore ID (e.g. from layer 15 when it created the metastore). null = look up the region's metastore."
  type        = string
  default     = null
}

variable "workspace_id" {
  description = "Numeric workspace ID."
  type        = number
}

variable "manage_assignment" {
  description = <<-EOT
    false (default): new Azure workspaces are attached to the regional metastore automatically, so this
    module only reads it. true: create the metastore assignment (accounts without automatic enablement).
    If the assignment already exists, import it instead:
      terraform import 'module.metastore.databricks_metastore_assignment.this[0]' '<workspace_id>|<metastore_id>'
  EOT
  type        = bool
  default     = false
}

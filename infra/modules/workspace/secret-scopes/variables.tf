variable "scopes" {
  description = <<-EOT
    Azure Key Vault-backed secret scopes keyed by scope name. Secrets stay in Key Vault (rotation,
    audit, RBAC there); the scope only exposes them to dbutils.secrets / {{secrets/<scope>/<key>}}.
    key_vault_id / key_vault_uri: layer 10 outputs key_vault.id / key_vault.vault_uri.
    acls: principal (group name or SP application ID) => READ | WRITE | MANAGE.
    Key Vault-backed scopes are read-only from Databricks: WRITE/MANAGE only matter for ACL changes.
  EOT
  type = map(object({
    key_vault_id  = string
    key_vault_uri = string
    acls          = optional(map(string), {})
  }))

  validation {
    condition     = alltrue(flatten([for s in values(var.scopes) : [for p in values(s.acls) : contains(["READ", "WRITE", "MANAGE"], p)]]))
    error_message = "Secret ACL permission must be READ, WRITE or MANAGE."
  }

  validation {
    condition     = alltrue([for k in keys(var.scopes) : can(regex("^[A-Za-z0-9_.-]{1,128}$", k))])
    error_message = "Scope names may contain letters, digits, '_', '-' and '.', up to 128 characters."
  }
}

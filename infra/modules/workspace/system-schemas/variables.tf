variable "schemas" {
  description = "System schemas to enable on the metastore. billing is always on and must not be declared. access = audit/lineage, compute = clusters/warehouses, lakeflow = jobs/pipelines, query = query history, storage = predictive optimization."
  type        = set(string)
  default     = ["access", "compute", "lakeflow", "query", "storage"]

  validation {
    condition     = !contains(var.schemas, "billing")
    error_message = "billing is auto-enabled; do not manage it in Terraform."
  }
}

variable "readers" {
  description = "Groups (names) or service principals (application IDs) allowed to query system tables (platform team, FinOps, security, the run SPs of other environments). They get USE CATALOG on system and USE SCHEMA + SELECT on billing and every enabled schema. Grants are additive (other grants on system tables are left alone)."
  type        = list(string)
  default     = []
}

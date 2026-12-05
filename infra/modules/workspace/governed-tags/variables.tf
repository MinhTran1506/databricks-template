variable "account_id" {
  description = "Databricks account ID (tag policy permissions are account-level rule sets)."
  type        = string
}

variable "tag_policies" {
  description = "Governed tags keyed by tag key: only the listed values can be assigned (e.g. data_classification = public|internal|confidential|restricted). An empty values list allows any value but still restricts who may assign the tag."
  type = map(object({
    description = optional(string)
    values      = optional(list(string), [])
  }))
  default = {}
}

variable "assigners" {
  description = "ACL principal IDs allowed to assign every governed tag: \"servicePrincipals/<application id>\" (the Terraform SP of EVERY environment, since each environment tags its own catalogs) and \"groups/<name>\" (data stewards)."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for p in var.assigners : can(regex("^(servicePrincipals|groups|users)/.+$", p))])
    error_message = "Assigners must look like servicePrincipals/<application id>, groups/<name> or users/<email>."
  }
}

variable "managers" {
  description = "ACL principal IDs allowed to change the tag policies themselves (normally the data governance group)."
  type        = list(string)
  default     = []
}

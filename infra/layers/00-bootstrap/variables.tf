variable "subscription_id" {
  description = "Subscription that holds the Terraform state: a platform/management subscription that is NOT one of the environment subscriptions. <<FILL_ME>>"
  type        = string
}

variable "prefix" {
  description = "Naming prefix, same as in common.tfvars. <<FILL_ME>>"
  type        = string
}

variable "business_unit" {
  description = "Optional business unit code, same as in common.tfvars."
  type        = string
  default     = null
}

variable "location" {
  description = "Azure region of the state storage account. <<FILL_ME>>"
  type        = string
}

variable "location_short" {
  description = "Short region code used in names (e.g. weu). <<FILL_ME>>"
  type        = string
}

variable "instance" {
  description = "Instance number used in names."
  type        = string
  default     = "001"
}

variable "tags" {
  description = "Company tags (must include cost_center and owner)."
  type        = map(string)

  validation {
    condition     = alltrue([for k in ["cost_center", "owner"] : contains(keys(var.tags), k)])
    error_message = "tags must include cost_center and owner."
  }
}

variable "state_storage" {
  description = <<-EOT
    State storage account settings. Access is Entra ID only (no account keys, no SAS).
    The firewall always denies by default: only allowed_ip_ranges (admin workstations,
    self-hosted runner egress) and allowed_subnet_ids (self-hosted runner subnets) reach it.
    Microsoft-hosted runners have changing IPs: use self-hosted runners in the hub/landing-zone VNet,
    which a private workspace needs anyway.
  EOT
  type = object({
    replication_type   = optional(string, "GRS")
    allowed_ip_ranges  = optional(list(string), [])
    allowed_subnet_ids = optional(list(string), [])
    retention_days     = optional(number, 30)
  })
  default = {}

  validation {
    condition     = contains(["LRS", "ZRS", "GRS", "GZRS", "RAGRS", "RAGZRS"], var.state_storage.replication_type)
    error_message = "replication_type must be LRS, ZRS, GRS, GZRS, RAGRS or RAGZRS."
  }
}

variable "environments" {
  description = "Environments keyed by code (dev, test, prod). Each gets its own state container and, when create_identities = true, its Entra service principals (terraform, deploy, run)."
  type = map(object({
    subscription_id = string
  }))

  validation {
    condition     = alltrue([for e in keys(var.environments) : can(regex("^[a-z][a-z0-9]{1,5}$", e))])
    error_message = "Environment codes must be 2-6 lowercase alphanumerics."
  }

  validation {
    # An environment's Terraform SP is Contributor on its subscription: if the state lived there, it
    # could re-enable shared keys on the state account and read every environment's state.
    condition     = !contains([for e in values(var.environments) : e.subscription_id], var.subscription_id)
    error_message = "The state subscription must not be one of the environment subscriptions."
  }
}

variable "global_state_environment" {
  description = "Environment whose Terraform SP also writes the _global state (layer 15, account-wide singletons). Usually prod: account-wide changes go through the strictest approval."
  type        = string
  default     = "prod"
}

variable "create_identities" {
  description = "Create the Entra app registrations + service principals per environment. false = the identity team creates them; fill the application IDs into the tfvars by hand."
  type        = bool
  default     = true
}

variable "identity_owners" {
  description = "Object IDs of users/groups that own the app registrations (break-glass management). The caller is always added."
  type        = list(string)
  default     = []
}

variable "ci" {
  description = <<-EOT
    CI system trusted through workload identity federation (no client secrets).
    Two identities per environment get a federated credential: terraform (infra pipelines) and
    deploy (bundle pipelines). The run SP never gets one.

    platform = "github" (GitHub.com):
      subject_format = "immutable" (default; GitHub's format for repositories created, renamed or
        transferred since 2026-07-15, or opted in): repo:<org>@<owner_id>/<repo>@<repo_id>:environment:<env>.
        owner_id / repository_id are the numeric IDs (GitHub REST API: GET /repos/<org>/<repo> ->
        owner.id and id). Immutable IDs stop a renamed or re-created repository from inheriting trust.
      subject_format = "name": legacy repo:<org>/<repo>:environment:<env> (existing repositories
        that have not opted in).
      Terraform uses the GitHub environment infra-<env>, bundles use <env>. Protect test/prod
      environments with required reviewers.

    platform = "azure_devops": Azure DevOps generates issuer and subject per service connection
      (Microsoft Entra issuer https://login.microsoftonline.com/<tenant>/v2.0; the legacy
      vstoken.dev.azure.com issuer retires 2027-07-01). Two steps: apply once without
      federated_credentials, create each service connection as a draft with the app's client ID
      ("App registration or Managed identity (manual)" + workload identity federation), copy its
      Issuer and Subject identifier into federated_credentials, apply again, then finish the
      service connection. Keys: "<env>/terraform" and "<env>/deploy".

    platform = "none": no federated credentials (created by the identity team).
  EOT
  type = object({
    platform = string
    github = optional(object({
      organization   = string
      repository     = string
      subject_format = optional(string, "immutable")
      owner_id       = optional(string)
      repository_id  = optional(string)
    }))
    azure_devops = optional(object({
      federated_credentials = optional(map(object({
        issuer  = string
        subject = string
      })), {})
    }))
  })
  default = { platform = "none" }

  validation {
    condition     = contains(["github", "azure_devops", "none"], var.ci.platform)
    error_message = "ci.platform must be github, azure_devops or none."
  }

  validation {
    condition     = var.ci.platform != "github" || var.ci.github != null
    error_message = "ci.github is required when ci.platform = github."
  }

  validation {
    condition = var.ci.platform != "github" || try(
      var.ci.github.subject_format == "name" || (
        var.ci.github.subject_format == "immutable" &&
        can(regex("^[0-9]+$", var.ci.github.owner_id)) &&
        can(regex("^[0-9]+$", var.ci.github.repository_id))
      ), false
    )
    error_message = "ci.github.subject_format must be immutable (with numeric owner_id and repository_id) or name."
  }

  validation {
    condition     = var.ci.platform != "azure_devops" || var.ci.azure_devops != null
    error_message = "ci.azure_devops is required when ci.platform = azure_devops."
  }

  validation {
    condition = alltrue([
      for k, fc in try(var.ci.azure_devops.federated_credentials, {}) :
      can(regex("^[a-z][a-z0-9]{1,5}/(terraform|deploy)$", k)) && startswith(fc.issuer, "https://")
    ])
    error_message = "ci.azure_devops.federated_credentials keys must be \"<env>/terraform\" or \"<env>/deploy\" and issuers https URLs."
  }
}

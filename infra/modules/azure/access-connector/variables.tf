variable "name" {
  description = "Access Connector for Azure Databricks name."
  type        = string
}

variable "location" {
  description = "Azure region (same region as the workspace)."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group."
  type        = string
}

variable "storage_account_ids" {
  description = "Storage accounts Unity Catalog reaches through this connector (key => resource ID)."
  type        = map(string)
}

variable "file_events" {
  description = <<-EOT
    Role assignments for Unity Catalog managed file events (Auto Loader file discovery, file-arrival triggers).
    automatic_setup = true grants Storage Account Contributor (storage) and EventGrid EventSubscription Contributor
    (resource group) so Databricks can create the queue and Event Grid subscription itself (the recommended
    "Automatic" mode). With false, only Storage Queue Data Contributor is granted and you must create the
    queue/subscription yourself ("Provided" mode).
  EOT
  type = object({
    enabled         = bool
    automatic_setup = bool
    # label => resource group ID. A map (static keys) because the IDs are unknown until the
    # resource groups exist, and for_each keys must be known at plan time.
    storage_resource_group_ids = map(string)
  })
  default = {
    enabled                    = true
    automatic_setup            = true
    storage_resource_group_ids = {}
  }
}

variable "tags" {
  description = "Tags applied to the connector."
  type        = map(string)
}

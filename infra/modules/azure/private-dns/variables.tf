variable "mode" {
  description = "\"create\" = create the private DNS zones in this resource group and link them to the VNet. \"existing\" = use zones owned by a hub (pass their IDs; the hub team links them to this VNet)."
  type        = string
  default     = "create"

  validation {
    condition     = contains(["create", "existing"], var.mode)
    error_message = "mode must be \"create\" or \"existing\"."
  }
}

variable "zone_names" {
  description = "Private DNS zones this platform needs: Databricks front-end/back-end, ADLS dfs + blob, Key Vault."
  type        = list(string)
  default = [
    "privatelink.azuredatabricks.net",
    "privatelink.dfs.core.windows.net",
    "privatelink.blob.core.windows.net",
    "privatelink.vaultcore.azure.net",
  ]
}

variable "existing_zone_ids" {
  description = "Map of zone name => private DNS zone resource ID. Used when mode = \"existing\"."
  type        = map(string)
  default     = {}
}

variable "resource_group_name" {
  description = "Resource group for the zones (mode = \"create\")."
  type        = string
}

variable "virtual_network_id" {
  description = "VNet the zones are linked to (mode = \"create\")."
  type        = string
}

variable "link_name_prefix" {
  description = "Prefix for the VNet link names (e.g. the VNet name)."
  type        = string
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
}

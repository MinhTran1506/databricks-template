variable "name" {
  description = "Private endpoint name."
  type        = string
}

variable "location" {
  description = "Azure region of the private endpoint (the VNet's region)."
  type        = string
}

variable "resource_group_name" {
  description = "Resource group for the private endpoint."
  type        = string
}

variable "subnet_id" {
  description = "Subnet the private endpoint NIC is placed in."
  type        = string
}

variable "target_resource_id" {
  description = "Resource ID of the service the endpoint connects to."
  type        = string
}

variable "subresource_name" {
  description = "Private Link sub-resource (group ID), e.g. dfs, blob, vault, databricks_ui_api, browser_authentication."
  type        = string
}

variable "private_dns_zone_ids" {
  description = "Private DNS zones that receive the endpoint's A record."
  type        = list(string)
}

variable "tags" {
  description = "Tags applied to the private endpoint."
  type        = map(string)
}

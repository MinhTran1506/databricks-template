output "zone_ids" {
  description = "Map of zone name => private DNS zone ID."
  value       = var.mode == "create" ? { for k, z in azurerm_private_dns_zone.this : k => z.id } : var.existing_zone_ids

  precondition {
    condition     = var.mode == "create" || alltrue([for z in var.zone_names : contains(keys(var.existing_zone_ids), z)])
    error_message = "mode = \"existing\" requires existing_zone_ids to contain every zone listed in zone_names."
  }
}

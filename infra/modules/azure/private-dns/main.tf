# Private DNS for Private Link.
# In hub-and-spoke landing zones the privatelink zones normally live in the hub (one zone per name,
# centrally linked to every spoke); use mode = "existing" there to avoid split-brain DNS.
# mode = "create" suits self-contained environments and proofs of concept.

resource "azurerm_private_dns_zone" "this" {
  for_each = var.mode == "create" ? toset(var.zone_names) : toset([])

  name                = each.value
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "this" {
  for_each = azurerm_private_dns_zone.this

  name                 = "${var.link_name_prefix}-${replace(each.key, ".", "-")}"
  private_dns_zone_id  = each.value.id
  virtual_network_id   = var.virtual_network_id
  registration_enabled = false
  tags                 = var.tags
}

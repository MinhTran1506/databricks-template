output "vnet_id" {
  description = "Virtual network resource ID."
  value       = azurerm_virtual_network.this.id
}

output "vnet_name" {
  description = "Virtual network name."
  value       = azurerm_virtual_network.this.name
}

output "subnet_ids" {
  description = "Subnet IDs: host, container, private_endpoints."
  value = {
    host              = azurerm_subnet.databricks["host"].id
    container         = azurerm_subnet.databricks["container"].id
    private_endpoints = azurerm_subnet.private_endpoints.id
  }
}

output "subnet_names" {
  description = "Databricks subnet names: host, container."
  value = {
    host      = azurerm_subnet.databricks["host"].name
    container = azurerm_subnet.databricks["container"].name
  }
}

output "nsg_association_ids" {
  description = "NSG association IDs of the Databricks subnets (required by azurerm_databricks_workspace)."
  value = {
    host      = azurerm_subnet_network_security_group_association.databricks["host"].id
    container = azurerm_subnet_network_security_group_association.databricks["container"].id
  }
}

output "nat_gateway_public_ip" {
  description = "Outbound public IP of the NAT gateway (allow-list it at SaaS/API sources), or null in hub_firewall mode."
  value       = local.use_nat ? azurerm_public_ip.nat[0].ip_address : null
}

# Spoke network for a VNet-injected Azure Databricks workspace.
#
# - Two subnets delegated to Microsoft.Databricks/workspaces ("host" = Azure's "public" subnet,
#   "container" = Azure's "private" subnet; with secure cluster connectivity neither has public IPs).
# - One subnet for private endpoints (workspace front-end/back-end, storage, Key Vault).
# - Explicit egress (NAT gateway or hub firewall) because Azure is retiring default outbound
#   access; the subnets therefore set default_outbound_access_enabled = false.
# - The NSGs start empty. With back-end Private Link the workspace uses
#   network_security_group_rules_required = "NoAzureDatabricksRules", and the default NSG rules
#   (VNet-internal plus outbound) are all Databricks needs. With "AllRules", Azure adds its own
#   rules through a network intent policy, which Terraform must not fight (see ignore_changes).

locals {
  databricks_delegation_actions = [
    "Microsoft.Network/virtualNetworks/subnets/join/action",
    "Microsoft.Network/virtualNetworks/subnets/prepareNetworkPolicies/action",
    "Microsoft.Network/virtualNetworks/subnets/unprepareNetworkPolicies/action",
  ]

  databricks_subnets = {
    host      = { name = var.names.subnet_host, cidr = var.subnet_cidrs.host }
    container = { name = var.names.subnet_container, cidr = var.subnet_cidrs.container }
  }

  use_nat = var.egress_mode == "nat_gateway"
  use_hub = var.egress_mode == "hub_firewall"
}

resource "azurerm_virtual_network" "this" {
  #checkov:skip=CKV_AZURE_183:Azure-provided DNS is correct for a standalone VNet; hub DNS resolvers are set through var.network.dns_servers
  name                = var.names.virtual_network
  location            = var.location
  resource_group_name = var.resource_group_name
  address_space       = var.address_space
  dns_servers         = var.dns_servers
  tags                = var.tags
}

resource "azurerm_network_security_group" "databricks" {
  name                = var.names.nsg_databricks
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  lifecycle {
    # Azure Databricks manages rules through its network intent policy in "AllRules" mode.
    ignore_changes = [security_rule]
  }
}

resource "azurerm_network_security_group" "private_endpoints" {
  name                = var.names.nsg_private_endpoints
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_subnet" "databricks" {
  for_each = local.databricks_subnets

  name                            = each.value.name
  resource_group_name             = var.resource_group_name
  virtual_network_name            = azurerm_virtual_network.this.name
  address_prefixes                = [each.value.cidr]
  default_outbound_access_enabled = false

  delegation {
    name = "databricks"

    service_delegation {
      name    = "Microsoft.Databricks/workspaces"
      actions = local.databricks_delegation_actions
    }
  }
}

resource "azurerm_subnet" "private_endpoints" {
  name                              = var.names.subnet_private_endpoints
  resource_group_name               = var.resource_group_name
  virtual_network_name              = azurerm_virtual_network.this.name
  address_prefixes                  = [var.subnet_cidrs.private_endpoints]
  default_outbound_access_enabled   = false
  private_endpoint_network_policies = "Enabled" # lets the NSG filter private endpoint traffic
}

resource "azurerm_subnet_network_security_group_association" "databricks" {
  for_each = azurerm_subnet.databricks

  subnet_id                 = each.value.id
  network_security_group_id = azurerm_network_security_group.databricks.id
}

resource "azurerm_subnet_network_security_group_association" "private_endpoints" {
  subnet_id                 = azurerm_subnet.private_endpoints.id
  network_security_group_id = azurerm_network_security_group.private_endpoints.id
}

# ---- Egress option 1: NAT gateway (stable outbound IP to allow-list at SaaS sources) ----
resource "azurerm_public_ip" "nat" {
  count = local.use_nat ? 1 : 0

  name                = var.names.public_ip_nat_gateway
  location            = var.location
  resource_group_name = var.resource_group_name
  allocation_method   = "Static"
  sku                 = "Standard"
  zones               = var.nat_gateway_zones
  tags                = var.tags
}

resource "azurerm_nat_gateway" "this" {
  count = local.use_nat ? 1 : 0

  name                    = var.names.nat_gateway
  location                = var.location
  resource_group_name     = var.resource_group_name
  sku_name                = "Standard"
  idle_timeout_in_minutes = 10
  zones                   = var.nat_gateway_zones
  tags                    = var.tags
}

resource "azurerm_nat_gateway_public_ip_association" "this" {
  count = local.use_nat ? 1 : 0

  nat_gateway_id       = azurerm_nat_gateway.this[0].id
  public_ip_address_id = azurerm_public_ip.nat[0].id
}

resource "azurerm_subnet_nat_gateway_association" "databricks" {
  for_each = local.use_nat ? local.databricks_subnets : {}

  subnet_id      = azurerm_subnet.databricks[each.key].id
  nat_gateway_id = azurerm_nat_gateway.this[0].id
}

# ---- Egress option 2: hub firewall via UDR (the firewall must allow the Databricks FQDNs) ----
resource "azurerm_route_table" "hub" {
  count = local.use_hub ? 1 : 0

  name                          = var.names.route_table
  location                      = var.location
  resource_group_name           = var.resource_group_name
  bgp_route_propagation_enabled = false
  tags                          = var.tags

  route {
    name                   = "default-to-hub-firewall"
    address_prefix         = "0.0.0.0/0"
    next_hop_type          = "VirtualAppliance"
    next_hop_in_ip_address = var.hub_firewall_private_ip
  }

  lifecycle {
    precondition {
      condition     = var.hub_firewall_private_ip != null
      error_message = "hub_firewall_private_ip is required when egress_mode = \"hub_firewall\"."
    }
  }
}

resource "azurerm_subnet_route_table_association" "databricks" {
  for_each = local.use_hub ? local.databricks_subnets : {}

  subnet_id      = azurerm_subnet.databricks[each.key].id
  route_table_id = azurerm_route_table.hub[0].id
}

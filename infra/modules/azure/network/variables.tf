variable "resource_group_name" {
  description = "Resource group for the network resources."
  type        = string
}

variable "location" {
  description = "Azure region (e.g. westeurope)."
  type        = string
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
}

variable "names" {
  description = "Resource names (pass module.naming.names)."
  type = object({
    virtual_network          = string
    subnet_host              = string
    subnet_container         = string
    subnet_private_endpoints = string
    nsg_databricks           = string
    nsg_private_endpoints    = string
    nat_gateway              = string
    public_ip_nat_gateway    = string
    route_table              = string
  })
}

variable "address_space" {
  description = "VNet address space. Use a /22 or larger: each Databricks subnet needs at least a /26, and real workloads need a /24 or larger (each cluster node uses one IP in each of the two subnets)."
  type        = list(string)

  validation {
    condition     = length(var.address_space) > 0 && alltrue([for c in var.address_space : can(cidrhost(c, 0))])
    error_message = "address_space must contain at least one valid CIDR."
  }
}

variable "subnet_cidrs" {
  description = "CIDRs for the Databricks host (\"public\") subnet, container (\"private\") subnet and the private endpoint subnet."
  type = object({
    host              = string
    container         = string
    private_endpoints = string
  })

  validation {
    condition = alltrue([
      for c in [var.subnet_cidrs.host, var.subnet_cidrs.container] : can(cidrhost(c, 0)) && tonumber(split("/", c)[1]) <= 26
    ])
    error_message = "Databricks host/container subnets must be valid CIDRs of /26 or larger (Azure Databricks requirement)."
  }
}

variable "egress_mode" {
  description = "How classic compute reaches the internet: \"nat_gateway\" (self-contained spoke, default) or \"hub_firewall\" (UDR 0.0.0.0/0 to a hub firewall you already operate)."
  type        = string
  default     = "nat_gateway"

  validation {
    condition     = contains(["nat_gateway", "hub_firewall"], var.egress_mode)
    error_message = "egress_mode must be \"nat_gateway\" or \"hub_firewall\"."
  }
}

variable "hub_firewall_private_ip" {
  description = "Private IP of the hub firewall/NVA. Required when egress_mode = \"hub_firewall\"."
  type        = string
  default     = null

  validation {
    condition     = var.hub_firewall_private_ip == null || can(cidrhost("${coalesce(var.hub_firewall_private_ip, "0.0.0.0")}/32", 0))
    error_message = "hub_firewall_private_ip must be a valid IPv4 address."
  }
}

variable "dns_servers" {
  description = "Custom DNS servers for the VNet (e.g. hub DNS or Azure Private DNS Resolver inbound IPs). Empty = Azure-provided DNS."
  type        = list(string)
  default     = []
}

variable "nat_gateway_zones" {
  description = "Availability zone(s) for the NAT gateway and its public IP. Empty = regional (no zone pinning)."
  type        = list(string)
  default     = []
}

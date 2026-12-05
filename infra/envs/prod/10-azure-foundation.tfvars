# Layer 10 — Azure foundation (prod).

network = {
  # <<FILL_ME>> Non-overlapping with the hub and the other environments (IPAM). Example sizing:
  # /23 host + /23 container subnets = up to ~500 classic cluster nodes; /26 for private endpoints.
  address_space = ["10.102.0.0/21"]
  subnet_cidrs = {
    host              = "10.102.0.0/23"
    container         = "10.102.2.0/23"
    private_endpoints = "10.102.4.0/26"
  }
  # nat_gateway (standalone) or hub_firewall (route 0.0.0.0/0 to the hub firewall; set hub_firewall_private_ip)
  egress_mode             = "nat_gateway"
  hub_firewall_private_ip = null
  dns_servers             = [] # <<FILL_ME>> hub DNS resolvers if the VNet is peered to a hub
}

private_dns = {
  # create = this layer creates the privatelink zones; existing = the hub owns them (set existing_zone_ids)
  mode              = "create"
  existing_zone_ids = {}
}

storage = {
  replication_type      = "ZRS"
  public_network_access = "Disabled" # private endpoints + trusted services only
  lake_containers       = ["landing"]
  uc_containers         = ["managed"]
  soft_delete_days      = 30
}

key_vault = {
  # Object IDs (users/groups) that may set secret values in the prod Key Vault, e.g. the platform team group.
  secret_admin_object_ids = ["<<FILL_ME>>"]
  allowed_ip_ranges       = []
}

# Object ID of the "AzureDatabricks" enterprise application in YOUR tenant:
#   az ad sp show --id 2ff814a6-3304-4ab8-85cb-cd0e6f879c1d --query id -o tsv
azure_databricks_enterprise_app_object_id = "<<FILL_ME>>"

# Object ID of the prod Terraform SP (layer 00 output service_principal_object_ids.prod.terraform).
terraform_principal_object_id = "<<FILL_ME>>"

log_analytics = {
  retention_in_days = 90
  daily_quota_gb    = -1
}

# Grants the access connector the roles Databricks needs to create file-event queues (Auto Loader file events).
file_events_automatic_setup = true

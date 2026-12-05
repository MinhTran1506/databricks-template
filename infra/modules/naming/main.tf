# Naming module: the single source of truth for resource names.
#
# Pattern (Azure Cloud Adoption Framework abbreviations):
#   <type>-<prefix>[-<business_unit>]-<environment>-<location_short>-<instance>
# Storage accounts cannot contain hyphens and are limited to 24 characters, so they use the
# hyphen-less "compact" base plus a short purpose suffix. Output preconditions fail the plan
# (rather than silently truncating) if a combination would exceed Azure limits, because a
# truncated name can collide with another environment's resource.

locals {
  base_parts = compact([var.prefix, var.business_unit, var.environment, var.location_short, var.instance])
  base       = join("-", local.base_parts)
  compact    = join("", local.base_parts)

  # Used for Databricks/Entra identities, which are not region-specific.
  identity_base = join("-", compact([var.prefix, var.business_unit]))

  names = {
    resource_group           = "rg-${local.base}"
    virtual_network          = "vnet-${local.base}"
    subnet_host              = "snet-${local.base}-dbw-host"
    subnet_container         = "snet-${local.base}-dbw-container"
    subnet_private_endpoints = "snet-${local.base}-pe"
    nsg_databricks           = "nsg-${local.base}-dbw"
    nsg_private_endpoints    = "nsg-${local.base}-pe"
    nat_gateway              = "ng-${local.base}"
    public_ip_nat_gateway    = "pip-${local.base}-ng"
    route_table              = "rt-${local.base}"
    storage_lake             = "st${local.compact}lake"
    storage_uc               = "st${local.compact}uc"
    storage_tfstate          = "st${local.compact}tfst"
    storage_dbfs             = "st${local.compact}dbw"
    key_vault                = "kv-${local.base}"
    access_connector         = "dbac-${local.base}"
    log_analytics            = "log-${local.base}"
    databricks_workspace     = "dbw-${local.base}"
    databricks_managed_rg    = "rg-${local.base}-dbw-managed"
    private_endpoint_prefix  = "pe-${local.base}"
    ncc                      = "ncc-${local.base}"
    network_policy           = "np-${local.base}"
  }

  service_principal_names = {
    terraform = "sp-${local.identity_base}-tf-${var.environment}"
    deploy    = "sp-${local.identity_base}-deploy-${var.environment}"
    run       = "sp-${local.identity_base}-run-${var.environment}"
  }
}

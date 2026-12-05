# Serverless PRO SQL warehouses. Serverless (not classic/pro on VMs) because it starts in seconds,
# scales by Intelligent Workload Management, needs no VNet capacity and is the only type that gets
# new DBSQL features first. Replaces Synapse dedicated SQL pools as the BI serving layer.

locals {
  acl = {
    for name, w in var.warehouses : name => concat(
      [for p in w.can_use : { principal = p, level = "CAN_USE" }],
      [for p in w.can_monitor : { principal = p, level = "CAN_MONITOR" }],
      [for p in w.can_manage : { principal = p, level = "CAN_MANAGE" }],
    )
  }
}

resource "databricks_sql_endpoint" "this" {
  for_each = var.warehouses

  name                      = each.key
  cluster_size              = each.value.cluster_size
  min_num_clusters          = each.value.min_num_clusters
  max_num_clusters          = each.value.max_num_clusters
  auto_stop_mins            = each.value.auto_stop_mins
  enable_serverless_compute = true
  warehouse_type            = "PRO"
  enable_photon             = true

  channel {
    name = each.value.channel
  }

  tags {
    dynamic "custom_tags" {
      for_each = each.value.tags

      content {
        key   = custom_tags.key
        value = custom_tags.value
      }
    }
  }
}

resource "databricks_permissions" "warehouse" {
  for_each = { for k, v in local.acl : k => v if length(v) > 0 }

  sql_endpoint_id = databricks_sql_endpoint.this[each.key].id

  dynamic "access_control" {
    for_each = each.value

    content {
      group_name             = startswith(access_control.value.principal, "sp:") ? null : access_control.value.principal
      service_principal_name = startswith(access_control.value.principal, "sp:") ? trimprefix(access_control.value.principal, "sp:") : null
      permission_level       = access_control.value.level
    }
  }
}

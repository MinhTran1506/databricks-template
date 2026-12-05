# Cluster policies for the classic compute that serverless cannot replace.
# Policies are the guardrail: allowed VM sizes, a worker cap, auto-termination, Unity Catalog
# access modes only (no "no isolation" clusters) and fixed cost tags. Users without
# unrestricted cluster creation can only create compute through these policies.

locals {
  # Unity Catalog-enabled access modes. Both the current and the legacy API names are allowed
  # because the UI and older clients send different values for the same mode.
  uc_access_modes = [
    "DATA_SECURITY_MODE_STANDARD", "DATA_SECURITY_MODE_DEDICATED", "DATA_SECURITY_MODE_AUTO",
    "USER_ISOLATION", "SINGLE_USER",
  ]

  definitions = {
    for name, p in var.policies : name => merge(
      {
        node_type_id            = { type = "allowlist", values = p.node_type_ids, defaultValue = p.node_type_ids[0] }
        driver_node_type_id     = { type = "allowlist", values = p.node_type_ids, defaultValue = p.node_type_ids[0] }
        "autoscale.min_workers" = { type = "range", minValue = 1, maxValue = p.max_workers, defaultValue = 1, isOptional = true }
        "autoscale.max_workers" = { type = "range", minValue = 1, maxValue = p.max_workers, defaultValue = min(2, p.max_workers), isOptional = true }
        num_workers             = { type = "range", maxValue = p.max_workers, isOptional = true }
        instance_pool_id        = { type = "forbidden", hidden = true }
        driver_instance_pool_id = { type = "forbidden", hidden = true }
      },
      { for k, v in p.tags : "custom_tags.${k}" => { type = "fixed", value = v } },
      # Kind-specific rules: branches have different shapes, so each is JSON-encoded and decoded
      # (a conditional must return one type; strings always unify).
      jsondecode(p.kind == "job" ? jsonencode({
        cluster_type       = { type = "fixed", value = "job" }
        spark_version      = { type = "unlimited", defaultValue = "auto:latest-lts" }
        data_security_mode = { type = "allowlist", values = local.uc_access_modes, defaultValue = "DATA_SECURITY_MODE_STANDARD" }
      }) : "{}"),
      jsondecode(p.kind == "interactive" ? jsonencode({
        cluster_type            = { type = "fixed", value = "all-purpose" }
        spark_version           = { type = "unlimited", defaultValue = "auto:latest-lts" }
        data_security_mode      = { type = "allowlist", values = local.uc_access_modes, defaultValue = "DATA_SECURITY_MODE_DEDICATED" }
        autotermination_minutes = { type = "range", minValue = 10, maxValue = p.autotermination_max_mins, defaultValue = 30 }
      }) : "{}"),
      # Pipelines manage their own runtime and termination: do not constrain spark_version here.
      jsondecode(p.kind == "dlt" ? jsonencode({
        cluster_type = { type = "fixed", value = "dlt" }
      }) : "{}"),
    )
  }

  permission_entries = {
    for name, p in var.policies : name => concat(
      [for g in p.can_use_groups : { group_name = g, service_principal_name = null }],
      [for sp in p.can_use_service_principals : { group_name = null, service_principal_name = sp }],
    )
  }
}

resource "databricks_cluster_policy" "this" {
  for_each = var.policies

  name                  = each.key
  description           = coalesce(each.value.description, "${each.value.kind} compute policy. Managed by Terraform.")
  definition            = jsonencode(local.definitions[each.key])
  max_clusters_per_user = each.value.max_clusters_per_user
}

resource "databricks_permissions" "policy" {
  for_each = { for k, v in local.permission_entries : k => v if length(v) > 0 }

  cluster_policy_id = databricks_cluster_policy.this[each.key].id

  dynamic "access_control" {
    for_each = each.value

    content {
      group_name             = access_control.value.group_name
      service_principal_name = access_control.value.service_principal_name
      permission_level       = "CAN_USE"
    }
  }
}

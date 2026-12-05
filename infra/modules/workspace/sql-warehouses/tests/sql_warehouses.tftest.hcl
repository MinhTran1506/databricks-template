# Unit tests for workspace/sql-warehouses (mocked provider).

mock_provider "databricks" {}

variables {
  warehouses = {
    "dev-bi" = {
      cluster_size     = "Medium"
      max_num_clusters = 4
      tags             = { cost_center = "CC-0000", domain = "platform" }
      can_use          = ["grp-bi-analysts", "sp:00000000-0000-0000-0000-000000000000"]
      can_manage       = ["grp-platform-admins"]
    }
    "dev-adhoc" = {
      tags = { cost_center = "CC-0000", domain = "platform" }
    }
  }
}

run "warehouses_are_serverless_pro" {
  command = plan

  assert {
    condition     = alltrue([for w in databricks_sql_endpoint.this : w.enable_serverless_compute && w.warehouse_type == "PRO"])
    error_message = "All warehouses must be serverless PRO."
  }

  assert {
    condition     = keys(databricks_permissions.warehouse) == ["dev-bi"]
    error_message = "Warehouses without principals get no permissions resource."
  }

  assert {
    condition = anytrue([
      for ac in databricks_permissions.warehouse["dev-bi"].access_control :
      ac.service_principal_name == "00000000-0000-0000-0000-000000000000" && ac.permission_level == "CAN_USE"
    ])
    error_message = "sp:<application id> principals must map to service_principal_name."
  }
}

run "rejects_never_stopping_warehouse" {
  command = plan

  variables {
    warehouses = {
      bad = { auto_stop_mins = 0, tags = { cost_center = "CC-0000" } }
    }
  }

  expect_failures = [var.warehouses]
}

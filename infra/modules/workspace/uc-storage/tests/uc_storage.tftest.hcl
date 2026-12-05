# Unit tests for workspace/uc-storage (mocked provider).

mock_provider "databricks" {}

variables {
  storage_credential_name = "dev_access_connector"
  access_connector_id     = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Databricks/accessConnectors/dbac"
  owner                   = "grp-dbx-uc-owners-dev"
  workspace_id            = 1234567890123456
  file_events             = { resource_group = "rg-dp-dev-weu-001", subscription_id = "00000000-0000-0000-0000-000000000000" }

  external_locations = {
    dev_landing    = { url = "abfss://landing@stdpdevweu001lake.dfs.core.windows.net/" }
    dev_legacy_raw = { url = "abfss://raw@legacy.dfs.core.windows.net/", read_only = true, enable_file_events = false }
  }
}

run "bindings_are_read_write_for_non_catalog_securables" {
  command = plan

  assert {
    condition     = alltrue([for b in databricks_workspace_binding.location : b.binding_type == "BINDING_TYPE_READ_WRITE"])
    error_message = "External location bindings must be READ_WRITE (READ_ONLY exists for catalogs only)."
  }

  assert {
    condition     = databricks_external_location.this["dev_legacy_raw"].read_only == true
    error_message = "Read-only locations are protected by the location's read_only flag."
  }

  assert {
    condition     = length(databricks_external_location.this["dev_landing"].file_event_queue) == 1 && length(databricks_external_location.this["dev_legacy_raw"].file_event_queue) == 0
    error_message = "Only locations with enable_file_events get a managed queue."
  }
}

run "file_events_need_queue_location" {
  command = plan

  variables {
    file_events = null
  }

  expect_failures = [databricks_external_location.this["dev_landing"]]
}

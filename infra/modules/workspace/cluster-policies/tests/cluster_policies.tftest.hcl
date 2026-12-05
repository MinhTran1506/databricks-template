# Unit tests for workspace/cluster-policies (mocked provider).

mock_provider "databricks" {}

variables {
  policies = {
    "job-classic" = {
      kind           = "job"
      node_type_ids  = ["Standard_D4ds_v5", "Standard_D8ds_v5"]
      max_workers    = 4
      tags           = { cost_center = "CC-0000", domain = "platform" }
      can_use_groups = ["grp-data-engineers"]
    }
    "interactive-dedicated" = {
      kind                     = "interactive"
      node_type_ids            = ["Standard_D4ds_v5"]
      autotermination_max_mins = 60
      tags                     = { cost_center = "CC-0000", domain = "platform" }
    }
    "lakeflow-connect-gateway" = {
      kind                       = "dlt"
      node_type_ids              = ["Standard_E4ds_v5"]
      tags                       = { cost_center = "CC-0000", domain = "platform" }
      can_use_service_principals = ["00000000-0000-0000-0000-000000000000"]
    }
  }
}

run "definitions_enforce_guardrails" {
  command = plan

  assert {
    condition     = jsondecode(databricks_cluster_policy.this["job-classic"].definition)["cluster_type"].value == "job"
    error_message = "Job policies must fix cluster_type = job."
  }

  assert {
    condition     = jsondecode(databricks_cluster_policy.this["job-classic"].definition)["custom_tags.cost_center"].value == "CC-0000"
    error_message = "Cost tags must be fixed in the policy."
  }

  assert {
    condition     = jsondecode(databricks_cluster_policy.this["interactive-dedicated"].definition)["autotermination_minutes"].maxValue == 60
    error_message = "Interactive clusters must auto-terminate within the configured maximum."
  }

  assert {
    condition     = !contains(keys(jsondecode(databricks_cluster_policy.this["lakeflow-connect-gateway"].definition)), "spark_version")
    error_message = "Pipeline policies must not constrain spark_version."
  }

  assert {
    condition     = toset(keys(databricks_permissions.policy)) == toset(["job-classic", "lakeflow-connect-gateway"])
    error_message = "Only policies with principals get a permissions resource."
  }
}

run "rejects_policy_without_cost_tags" {
  command = plan

  variables {
    policies = {
      bad = { kind = "job", node_type_ids = ["Standard_D4ds_v5"], tags = { domain = "x" } }
    }
  }

  expect_failures = [var.policies]
}

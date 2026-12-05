# Plan-level test of the bootstrap layer (mocked providers).

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      object_id = "44444444-4444-4444-4444-444444444444"
      tenant_id = "55555555-5555-5555-5555-555555555555"
    }
  }
}

mock_provider "azuread" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000000"
  prefix          = "dp"
  location        = "westeurope"
  location_short  = "weu"
  tags            = { cost_center = "CC-0000", owner = "data-platform" }
  environments = {
    dev  = { subscription_id = "00000000-0000-0000-0000-000000000001" }
    prod = { subscription_id = "00000000-0000-0000-0000-000000000003" }
  }
  ci = {
    platform = "github"
    github   = { organization = "example-org", repository = "lakehouse", owner_id = "1234567", repository_id = "987654321" }
  }
}

run "github_subjects_separate_infra_and_bundle_jobs" {
  command = plan

  assert {
    condition     = azuread_application_federated_identity_credential.ci["dev/terraform"].subject == "repo:example-org@1234567/lakehouse@987654321:environment:infra-dev"
    error_message = "Terraform SP must federate with the infra-<env> GitHub environment, using the immutable subject."
  }

  assert {
    condition     = azuread_application_federated_identity_credential.ci["prod/deploy"].subject == "repo:example-org@1234567/lakehouse@987654321:environment:prod"
    error_message = "Deploy SP must federate with the <env> GitHub environment."
  }

  assert {
    condition     = !contains(keys(azuread_application_federated_identity_credential.ci), "dev/run")
    error_message = "The run SP is never used by CI and must have no federated credential."
  }

  assert {
    condition     = toset(keys(azurerm_storage_container.state)) == toset(["dev", "prod", "global"])
    error_message = "One state container per environment plus global."
  }

  assert {
    condition     = azurerm_storage_account.state.shared_access_key_enabled == false
    error_message = "State storage must not allow account keys."
  }
}

run "github_legacy_name_subjects" {
  command = plan

  variables {
    ci = {
      platform = "github"
      github   = { organization = "example-org", repository = "lakehouse", subject_format = "name" }
    }
  }

  assert {
    condition     = azuread_application_federated_identity_credential.ci["dev/deploy"].subject == "repo:example-org/lakehouse:environment:dev"
    error_message = "subject_format = name keeps the legacy name-based subject."
  }
}

run "github_immutable_requires_ids" {
  command = plan

  variables {
    ci = {
      platform = "github"
      github   = { organization = "example-org", repository = "lakehouse" }
    }
  }

  expect_failures = [var.ci]
}

run "azure_devops_uses_supplied_issuer_and_subject" {
  command = plan

  variables {
    ci = {
      platform = "azure_devops"
      azure_devops = {
        federated_credentials = {
          "dev/terraform" = {
            issuer  = "https://login.microsoftonline.com/55555555-5555-5555-5555-555555555555/v2.0"
            subject = "/eid1/c/pub/t/example/a/example/sc/66666666-6666-6666-6666-666666666666/77777777-7777-7777-7777-777777777777"
          }
        }
      }
    }
  }

  assert {
    condition     = keys(azuread_application_federated_identity_credential.ci) == ["dev/terraform"]
    error_message = "Only the service connections supplied get a federated credential."
  }

  assert {
    condition     = startswith(azuread_application_federated_identity_credential.ci["dev/terraform"].issuer, "https://login.microsoftonline.com/")
    error_message = "Azure DevOps credentials use the Microsoft Entra issuer supplied by Azure DevOps."
  }
}

run "rbac_admin_is_constrained" {
  command = plan

  assert {
    condition     = strcontains(azurerm_role_assignment.tf_rbac_admin["dev"].condition, "ba92f5b4-2d11-453d-a403-e96b0029c9fe") && azurerm_role_assignment.tf_rbac_admin["dev"].condition_version == "2.0"
    error_message = "RBAC Administrator must carry the constrained-delegation condition."
  }
}

run "state_subscription_must_be_separate" {
  command = plan

  variables {
    subscription_id = "00000000-0000-0000-0000-000000000001"
  }

  expect_failures = [var.environments]
}

run "no_identities" {
  command = plan

  variables {
    create_identities = false
    ci                = { platform = "none" }
  }

  assert {
    condition     = length(azuread_application_registration.this) == 0 && length(azurerm_role_assignment.tf_contributor) == 0 && length(azurerm_role_assignment.tf_rbac_admin) == 0
    error_message = "create_identities = false must not create any identity or role assignment."
  }
}

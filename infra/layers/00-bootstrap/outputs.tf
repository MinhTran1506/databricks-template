output "tenant_id" {
  description = "Microsoft Entra tenant ID (CI variable AZURE_TENANT_ID / ARM_TENANT_ID)."
  value       = data.azurerm_client_config.current.tenant_id
}

output "state_backend" {
  description = "Values for infra/envs/<env>/backend.hcl and common.tfvars state_backend, per environment (and global)."
  value = {
    for k, c in azurerm_storage_container.state : k => {
      resource_group_name  = azurerm_resource_group.state.name
      storage_account_name = azurerm_storage_account.state.name
      container_name       = c.name
    }
  }
}

output "service_principal_application_ids" {
  description = "Environment => { terraform, deploy, run } application (client) IDs: paste into 20-databricks-account.tfvars and the CI variables."
  value = {
    for e in keys(var.environments) : e => {
      for r in ["terraform", "deploy", "run"] : r => try(azuread_application_registration.this["${e}/${r}"].client_id, null)
    }
  }
}

output "service_principal_object_ids" {
  description = "Environment => { terraform, deploy, run } service principal object IDs (layer 10 terraform_principal_object_id, Entra group memberships)."
  value = {
    for e in keys(var.environments) : e => {
      for r in ["terraform", "deploy", "run"] : r => try(azuread_service_principal.this["${e}/${r}"].object_id, null)
    }
  }
}

output "federated_subjects" {
  description = "Federated credential subjects created, so CI environments/service connections can be named to match."
  value       = { for k, f in azuread_application_federated_identity_credential.ci : k => f.subject }
}

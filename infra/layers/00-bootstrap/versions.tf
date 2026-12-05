terraform {
  required_version = ">= 1.11.0, < 2.0.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.0"
    }
  }

  # First run: local state (the storage account does not exist yet). Afterwards uncomment the
  # backend block and run `terraform init -migrate-state` with envs/_global/bootstrap.backend.hcl
  # (see infra/README.md).
  # backend "azurerm" {}
}

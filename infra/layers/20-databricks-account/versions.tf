terraform {
  required_version = ">= 1.11.0, < 2.0.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    databricks = {
      source  = "databricks/databricks"
      version = "~> 1.146"
    }
  }

  # infra/envs/<env>/backend.hcl + -backend-config="key=<env>/20-databricks-account.tfstate"
  backend "azurerm" {}
}

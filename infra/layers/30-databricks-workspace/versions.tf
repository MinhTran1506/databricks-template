terraform {
  required_version = ">= 1.11.0, < 2.0.0" # ephemeral resources + write-only arguments (connection secrets)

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

  # infra/envs/<env>/backend.hcl + -backend-config="key=<env>/30-databricks-workspace.tfstate"
  backend "azurerm" {}
}

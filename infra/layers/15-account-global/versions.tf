terraform {
  required_version = ">= 1.11.0, < 2.0.0"

  required_providers {
    databricks = {
      source  = "databricks/databricks"
      version = "~> 1.146"
    }
  }

  # infra/envs/_global/backend.hcl + -backend-config="key=_global/15-account-global.tfstate"
  backend "azurerm" {}
}

terraform {
  # >= 1.11 for write-only arguments (used by layer 30); kept identical across layers.
  required_version = ">= 1.11.0, < 2.0.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
  }

  # Backend settings come from infra/envs/<env>/backend.hcl plus
  # -backend-config="key=<env>/10-azure-foundation.tfstate" (see infra/README.md).
  backend "azurerm" {}
}

terraform {
  required_version = ">= 1.11.0" # write-only arguments + ephemeral resources

  required_providers {
    databricks = {
      source  = "databricks/databricks"
      version = ">= 1.146.0"
    }
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 5.16.0"
    }
  }
}

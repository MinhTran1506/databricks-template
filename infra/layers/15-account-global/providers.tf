# Account-level provider. The identity must be a Databricks account admin.
provider "databricks" {
  host       = "https://accounts.azuredatabricks.net"
  account_id = var.databricks_account_id
  # Auth from the environment: azure-cli locally, OIDC in CI (see ci/README.md "Identities").
}

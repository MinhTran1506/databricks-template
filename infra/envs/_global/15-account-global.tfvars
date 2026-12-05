# Layer 15 — account-wide singletons. Applied by the prod Terraform SP (account admin).

databricks_account_id = "<<FILL_ME>>"

# Leave empty: Azure auto-creates one metastore per region with the first workspace.
# Only declare one if your account predates automatic enablement:
# metastores = {
#   westeurope = { name = "metastore-westeurope", owner = "grp-dbx-account-admins" }
# }
metastores = {}

disable_legacy_features_for_new_workspaces = true

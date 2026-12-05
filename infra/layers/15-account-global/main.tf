# Layer 15 — account-wide singletons that must never live in an environment's state
# (destroying "dev" must not destroy the metastore that prod also uses).
#
# Usually tiny: Azure auto-creates one metastore per region when the first workspace is created,
# so `metastores` stays empty unless your account predates automatic enablement or you want the
# metastore owned by a group as code.

resource "databricks_metastore" "this" {
  for_each = var.metastores

  name          = each.value.name
  region        = each.key
  owner         = each.value.owner
  force_destroy = false
  # No storage_root: managed storage is set per catalog (layer 30), which keeps each domain's
  # data in its own environment's storage account.
}

resource "databricks_disable_legacy_features_setting" "this" {
  count = var.disable_legacy_features_for_new_workspaces ? 1 : 0

  disable_legacy_features {
    value = true
  }
}

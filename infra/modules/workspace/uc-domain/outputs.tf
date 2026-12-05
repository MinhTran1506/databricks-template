output "catalog_name" {
  description = "Catalog name (bundle variable `catalog`)."
  value       = databricks_catalog.this.name
}

output "schema_full_names" {
  description = "Schema name => <catalog>.<schema>."
  value       = { for s in keys(var.schemas) : s => "${local.catalog_name}.${s}" }
}

output "volume_paths" {
  description = "Volume name => /Volumes/<catalog>/<schema>/<volume> (use in Auto Loader paths)."
  value       = { for v, cfg in var.volumes : v => "/Volumes/${local.catalog_name}/${cfg.schema}/${v}" }
}

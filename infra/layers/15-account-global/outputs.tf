output "metastore_ids" {
  description = "Metastore IDs created by this layer, keyed by region. Pass to layer 20 (metastore_id) only if you created one here."
  value       = { for k, m in databricks_metastore.this : k => m.id }
}

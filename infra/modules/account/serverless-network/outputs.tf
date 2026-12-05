output "ncc_id" {
  description = "Network connectivity configuration ID."
  value       = databricks_mws_network_connectivity_config.this.network_connectivity_config_id
}

output "pending_approvals" {
  description = "Private endpoint connections to approve on the target resources (once, within 14 days). Approve with: az network private-endpoint-connection approve --id <connection id>, or in the portal under the resource's Networking > Private endpoint connections, filtering on endpoint_name."
  value = {
    for k, r in databricks_mws_ncc_private_endpoint_rule.this : k => {
      target_resource_id = r.resource_id
      group_id           = r.group_id
      endpoint_name      = r.endpoint_name
      connection_state   = r.connection_state
    }
  }
}

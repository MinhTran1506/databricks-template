# Security exceptions

Checkov (`bash ci/scripts/tf-check.sh`, configuration in `.checkov.yaml`) scans `infra/` on every
pull request and fails on any finding. A finding the template accepts is skipped inline, next to
the resource, with its reason (`#checkov:skip=<check>:<reason>`); `.checkov.yaml` itself skips
nothing. This page lists every such skip, why the template accepts it, and what to do when your
security baseline does not. A contract test (`tests/contract/test_docs.py`) keeps the table and the
skips in step: a new skip without a row, or a row without a skip, fails CI.

Add a skip only with a reason a reviewer can check, and a row here in the same pull request.

## Checkov skips

Most skips fall into three groups: Checkov cannot resolve a variable or interpolation (the
secure value is the default), the control is implemented by another resource in the same module,
or the control is a company decision (customer-managed keys, private endpoints before a landing
zone exists).

| Check | File | Resource | Why the template accepts it | When your baseline needs more |
|---|---|---|---|---|
| `CKV_AZURE_59` | `infra/layers/00-bootstrap/main.tf` | `azurerm_storage_account.state` (Terraform state) | The state account keeps a public endpoint so that CI runners and engineers can reach it before any VNet exists; its firewall denies by default and allows only the listed IP ranges and subnets. | Add a private endpoint to the state account once the landing-zone VNet exists, then close public access (infra/README.md, "Network reachability"). |
| `CKV2_AZURE_33` | `infra/layers/00-bootstrap/main.tf` | `azurerm_storage_account.state` | A private endpoint needs a VNet that the bootstrap layer runs before. | As above: a private endpoint from the landing zone, runners in that network. |
| `CKV_AZURE_33` | `infra/layers/00-bootstrap/main.tf` | `azurerm_storage_account.state` | The check asks for classic Storage Analytics logging of the queue service; the state account has no queues, and classic logging is legacy. | Nothing to add for queues; send the account's diagnostic logs to your Log Analytics workspace. |
| `CKV_AZURE_206` | `infra/layers/00-bootstrap/main.tf` | `azurerm_storage_account.state` | Replication is a variable that defaults to geo-redundant storage (GRS); Checkov cannot resolve the variable. | Keep GRS or stronger; do not lower the variable to LRS for state. |
| `CKV2_AZURE_1` | `infra/layers/00-bootstrap/main.tf` | `azurerm_storage_account.state` | The state holds no secrets (write-only and ephemeral values), and the account uses platform-managed keys with infrastructure (double) encryption. | Customer-managed keys from a Key Vault you control; the key must exist before bootstrap. |
| `CKV2_AZURE_21` | `infra/layers/00-bootstrap/main.tf` | `azurerm_storage_container.state` | Blob read logging belongs to the landing zone's diagnostic policy, which attaches every account to the central Log Analytics workspace. | Apply that policy, or add a diagnostic setting for the blob service of the state account. |
| `CKV_AZURE_249` | `infra/layers/00-bootstrap/main.tf` | `azuread_application_federated_identity_credential.ci` | The federated credential's subject is pinned to one repository and one CI environment (`repo:<org>/<repo>:environment:<env>`, or the Azure DevOps service connection); Checkov cannot evaluate the interpolated subject. | Nothing: the check's intent (no wildcard subjects) is what the subject enforces. Review `ci.platform` and the subjects in layer 00. |
| `CKV2_AZURE_48` | `infra/modules/azure/databricks-workspace/main.tf` | `azurerm_databricks_workspace.this` | The DBFS root holds no data (legacy DBFS features are off; data lives in Unity Catalog managed storage). Customer-managed keys for the DBFS root are available through `workspace.customer_managed_keys` (`dbfs_cmk_enabled`). | Set `workspace.customer_managed_keys` in layer 20 (`20-databricks-account.tfvars`) with your Key Vault keys. |
| `CKV_AZURE_189` | `infra/modules/azure/key-vault/main.tf` | `azurerm_key_vault.this` | Key Vault-backed secret scopes are read by the Databricks control plane as a trusted Azure service, so public network access stays on with the firewall's default action Deny and the Azure services bypass. | Use Databricks-backed secret scopes instead (secrets then live in the workspace, not your vault), or accept the trusted-service path. |
| `CKV2_AZURE_32` | `infra/modules/azure/key-vault/main.tf` | `azurerm_key_vault.this` | The private endpoint is a separate resource in this module (`azurerm_private_endpoint`, created when `private_endpoint` is set, which layer 10 always sets); Checkov does not link the two. | Nothing: the endpoint exists in every environment. |
| `CKV_AZURE_183` | `infra/modules/azure/network/main.tf` | `azurerm_virtual_network.this` | Azure-provided DNS is correct for a standalone environment VNet with private DNS zones. | Hub DNS resolvers: set `network.dns_servers` in layer 10. |
| `CKV_AZURE_59` | `infra/modules/azure/storage-adls/main.tf` | `azurerm_storage_account.this` (lake and catalog storage) | Public network access is a variable that defaults to `Disabled`; Checkov cannot resolve it. | Keep the default. |
| `CKV2_AZURE_33` | `infra/modules/azure/storage-adls/main.tf` | `azurerm_storage_account.this` | The `dfs` and `blob` private endpoints are created by `module.private_endpoint` in this module. | Nothing: the endpoints exist in every environment. |
| `CKV_AZURE_33` | `infra/modules/azure/storage-adls/main.tf` | `azurerm_storage_account.this` | Classic Storage Analytics queue logging is legacy; Azure Monitor diagnostic settings are used instead. | Nothing to add for queues. |
| `CKV2_AZURE_1` | `infra/modules/azure/storage-adls/main.tf` | `azurerm_storage_account.this` | Platform-managed keys with infrastructure (double) encryption by default; customer-managed keys are a company decision. | Customer-managed keys on the storage accounts: a key per environment in your Key Vault, with the account's identity granted access to it. |
| `CKV2_AZURE_21` | `infra/modules/azure/storage-adls/main.tf` | `azurerm_storage_container.this` | Blob read, write and delete logs go to Log Analytics through the blob-service diagnostic setting in this module. | Nothing: the diagnostic setting exists. |

## Other accepted risks and deviations

These are documented where they are decided, not repeated here:

- CI/CD: the risks accepted by the pipelines and their required settings, in
  [ci/README.md, "Accepted risks"](../../ci/README.md#accepted-risks).
- Account-level isolation between environments: [infra/README.md, "Isolation trade-off: account
  admin"](../../infra/README.md#isolation-trade-off-account-admin).
- Network design compared with the Security Reference Architecture:
  [Networking, "Deviations"](../architecture/networking.md#deviations).
- Features that are not generally available and run in production:
  [Feature status, "Preview features in production"](feature-status.md#preview-features-in-production).

# Networking

Every environment is a spoke network with no public entry point: a VNet-injected workspace whose
clusters have no public IPs, private endpoints for the workspace, the storage accounts and the Key
Vault, and an explicit way out to the internet. Serverless compute runs outside the VNet; it
reaches the same storage through Databricks-managed private endpoints and its outbound traffic is
limited by a network policy. Layer 10 builds the network, layer 20 the workspace and the
serverless side.

```mermaid
flowchart LR
  users["Users and self-hosted CI runners, on a peered network"]
  subgraph vnet["Environment VNet (layer 10)"]
    hostsub["host subnet"]
    containersub["container subnet"]
    pe["private endpoint subnet"]
  end
  subgraph dbx["Azure Databricks"]
    cp["control plane: UI, REST API, SCC relay"]
    sl["serverless compute"]
  end
  st[("ADLS: lake and Unity Catalog storage")]
  kv[("Key Vault")]
  out(("internet"))
  users -->|"databricks_ui_api endpoint"| pe
  hostsub --> pe
  containersub --> pe
  pe --> cp
  pe --> st
  pe --> kv
  sl -->|"NCC private endpoints"| st
  containersub -->|"NAT gateway or hub firewall"| out
  sl -->|"egress policy: allowed names only"| out
```

## What each layer builds

| Component | Where | Settings |
|---|---|---|
| VNet, two subnets delegated to `Microsoft.Databricks/workspaces` (host and container), one private endpoint subnet, NSGs | [modules/azure/network](../../infra/modules/azure/network/main.tf), layer 10 `network` | `address_space`, `subnet_cidrs` (example: two /23 for up to about 500 classic nodes, a /26 for endpoints); `default_outbound_access_enabled = false` on every subnet |
| Private DNS zones `privatelink.azuredatabricks.net`, `privatelink.dfs.core.windows.net`, `privatelink.blob.core.windows.net`, `privatelink.vaultcore.azure.net` | `modules/azure/private-dns`, layer 10 `private_dns` | `mode = "create"` (zones linked to this VNet) or `"existing"` (the hub owns the zones; pass `existing_zone_ids`) |
| Storage: `lake` (container `landing`) and `uc` (container `managed`), ADLS Gen2 | `modules/azure/storage-adls`, layer 10 `storage` | `public_network_access = "Disabled"`, dfs and blob private endpoints, a resource access rule for the access connector |
| Key Vault | `modules/azure/key-vault`, layer 10 `key_vault` | private endpoint; access-policy model, which Key Vault-backed secret scopes need |
| Workspace | [modules/azure/databricks-workspace](../../infra/modules/azure/databricks-workspace/main.tf), layer 20 `workspace` | Premium, VNet injection, `no_public_ip = true`, `public_network_access_enabled = false`, `backend_private_link_enabled = true`, `create_browser_authentication_endpoint`, workspace storage behind a firewall with its own private endpoints (`default_storage_firewall_enabled`), every diagnostic log category to Log Analytics |
| Serverless network | [modules/account/serverless-network](../../infra/modules/account/serverless-network/main.tf), layer 20 | NCC with private endpoint rules for both storage accounts (dfs and blob), bound to the workspace; `ncc_extra_private_endpoint_rules`; `serverless_network_policy` |

The values are in `infra/envs/<env>/10-azure-foundation.tfvars` and `20-databricks-account.tfvars`;
all three environments start fully private.

## The workspace: secure cluster connectivity and Private Link

- **VNet injection.** Classic compute (job clusters for the JDBC fallback, Lakeflow Connect
  gateways, dedicated clusters) runs in the host and container subnets of the environment VNet,
  where it can reach on-premises sources over the company's ExpressRoute or VPN. This is why the
  template uses a VNet-injected workspace rather than a serverless workspace (design §3.1).
- **Secure cluster connectivity** (`no_public_ip = true`): cluster nodes have no public IP and open
  no inbound port; they connect out to the control plane's relay.
- **Back-end Private Link**: compute reaches the control plane through the `databricks_ui_api`
  private endpoint in the private endpoint subnet. The workspace therefore uses
  `network_security_group_rules_required = "NoAzureDatabricksRules"`, and the NSGs start without
  rules of their own (Azure's defaults allow traffic inside the VNet).
- **Front-end Private Link**: with public network access disabled, users, the Databricks CLI and
  CI reach the workspace only through the same `databricks_ui_api` endpoint, from a network that
  is peered to the environment VNet and resolves the private DNS zone. Browser sign-in (SSO) needs
  the `browser_authentication` endpoint, of which there is exactly one per region and DNS zone: in
  the example values the dev workspace hosts it (`create_browser_authentication_endpoint = true`
  in dev only). Keep it in one long-lived environment; deleting that workspace breaks browser
  sign-in for the others ([infra/README.md](../../infra/README.md)).
- **Workspace storage**: the storage account Azure creates with every workspace sits behind a
  firewall and is reached through its own dfs and blob private endpoints. New code never uses it:
  Unity Catalog tables and volumes replace DBFS, and layer 30 disables legacy DBFS and legacy
  access.

## Egress: NAT gateway or hub firewall

Azure is retiring default outbound access, so the subnets turn it off and `network.egress_mode`
chooses an explicit path for classic compute:

| Option | Use when | Avoid when |
|---|---|---|
| `nat_gateway` (default) | the environment stands alone, or sources (SaaS, partner APIs) allow-list one stable outbound IP: a NAT gateway with a static public IP on both Databricks subnets | the company requires all internet traffic to pass its central firewall |
| `hub_firewall` | the VNet is a spoke of an existing hub: a route table sends `0.0.0.0/0` to `hub_firewall_private_ip`, and the firewall must allow the Databricks destinations | there is no hub to send traffic to, or nobody can change its rules for the platform |

The hub itself (firewall, peering, DNS resolvers) belongs to the network team: the template
references it (`hub_firewall_private_ip`, `dns_servers`, `private_dns.mode = "existing"`) and never
creates it.

## Serverless compute

Serverless compute (pipelines, jobs, SQL warehouses) runs in the Databricks account, not in the
VNet, and the storage firewalls would block it. Layer 20 does not open them:

1. A **network connectivity configuration** (NCC) creates Databricks-managed private endpoints into
   the `lake` and `uc` storage accounts (dfs and blob) and is bound to the workspace. More targets,
   such as an Azure SQL source, go in `ncc_extra_private_endpoint_rules`.
2. The storage owner **approves** each new endpoint: `terraform output ncc_pending_approvals` in
   layer 20, then the portal or `az network private-endpoint-connection approve`
   ([infra/README.md](../../infra/README.md), "Manual steps after layer 20").
3. A **serverless egress policy** (`serverless_network_policy`) limits outbound traffic to the
   names it lists, by default `pypi.org` and `files.pythonhosted.org` for serverless environments
   (or a private mirror instead). It starts with `restriction_mode = "RESTRICTED_ACCESS"` and
   `enforcement_mode = "DRY_RUN"`: read the denials in `system.access.outbound_network`
   ([PUBLIC PREVIEW]), add what is legitimate, then switch to `ENFORCED`.

## CI runners and where Terraform can run

Everything that reaches a workspace or the Terraform state runs on **self-hosted runners in a VNet
peered to the environment VNets**, with the private DNS zones linked: the workspaces have no public
access and the state storage has a firewall. Offline work (lint, tests, offline bundle validation,
change detection, offline Terraform checks) runs on hosted runners.

| Layer | Must reach | Why |
|---|---|---|
| 00 | the state storage account | its firewall denies by default: allow the runner subnet or your IP (`state_storage`) |
| 10, 20 | Azure Resource Manager and the state storage | the management plane is public, the state storage is not |
| 30 | the workspace and the Key Vault data plane | layer 30 calls workspace APIs and reads connection secrets |

Runners are split by trust level (dev and release), ephemeral, one OS user each, and need outbound
HTTPS to the destinations listed in [ci/README.md](../../ci/README.md#runners). Laptops outside the
corporate network and Microsoft-hosted runners cannot run layer 30 or deploy a bundle
([infra/README.md](../../infra/README.md#network-reachability)).

## Alignment with the Security Reference Architecture

The template follows the Databricks Security Reference Architecture (SRA) for Azure on these
controls:

| Control | In the template |
|---|---|
| VNet injection, secure cluster connectivity | layer 20 workspace (`no_public_ip = true`) |
| Front-end and back-end Private Link | `databricks_ui_api` endpoint, public network access off, optional `browser_authentication` endpoint |
| Storage and Key Vault behind firewalls, with private endpoints | layer 10 storage and Key Vault modules; the workspace storage firewall |
| Unity Catalog storage through a managed identity | the access connector (layer 10) and one storage credential per environment (layer 30) |
| Serverless to storage over private endpoints, serverless egress control | NCC and network policy (layer 20) |
| Legacy features disabled | new workspaces start without them (since 2026-10-08; the account setting is deprecated and locked on), layer 30 workspace settings (legacy DBFS, legacy access, personal access tokens) |
| Audit logs | diagnostic settings to Log Analytics; system tables enabled from prod (layer 30) |

### Deviations

The planned deviations of design §4.2, each a company decision:

1. **Hub-and-spoke egress is optional.** `egress_mode = "hub_firewall"` routes through an existing
   hub firewall; the default `nat_gateway` needs no hub. The template references a hub and never
   creates one, because most companies already own it.
2. **Customer-managed keys are optional.** `workspace.customer_managed_keys` (managed services key,
   managed disk key, workspace storage encryption) is empty by default: compliance requirement
   against operational overhead. The compliance security profile and enhanced security monitoring
   (`workspace.enhanced_security_compliance`) are off by default for the same reason.
3. **The Security Analysis Tool (SAT) is documented, not deployed.** SAT checks a workspace's
   configuration against security best practices; the published SRA treats it as optional, off by
   default, and installs it in its hub workspace
   ([SRA on Azure](https://learn.microsoft.com/en-us/azure/databricks/getting-started/starter-journey/infra-setup/create-workspaces/azure/sra)).

The repository also differs from Microsoft's Private Link guidance in where the front end lives:

4. **No transit VNet and no dedicated authentication workspace.** The guidance places the front-end
   endpoints in a transit (hub) VNet and recommends a separate workspace per production region that
   only hosts `browser_authentication`
   ([Private Link concepts](https://learn.microsoft.com/en-us/azure/databricks/security/network/concepts/privatelink-concepts)).
   The template serves front end and back end through one `databricks_ui_api` endpoint in each
   environment VNet, reached over peering, and lets one environment's workspace host the browser
   authentication endpoint. A company with a hub can add the transit endpoints there; the choice of
   the host workspace is the `create_browser_authentication_endpoint` flag.

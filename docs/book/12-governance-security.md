# Chapter 12: Governance and security

## What you'll learn

- How access is defined as code: who decides what, and where it is written.
- How people (Entra ID groups) and machines (service principals) reach the workspace, and why
  there are three service principals per environment.
- How Unity Catalog grants, ownership and workspace bindings protect the data, and how bundle
  permissions and `run_as` protect the jobs.
- Where secrets live and how code reads them without ever holding one.
- How tags carry cost, ownership and sensitivity, how lineage is captured, and which controls
  (row filters, column masks, data classification) are documented but not built.

Governance in this repository is the frame that products deploy into, not a review after them.
Terraform builds the frame: identities, catalogs, grants, tag policies and workspace settings.
Bundles fill it with products, and CI rejects a bundle that steps outside it. [Chapter 1](01-big-picture.md) introduced
the identities and [Chapter 4](04-infrastructure.md) the Terraform that grants their rights. This chapter puts the pieces
together, from a person in Entra ID to a row in a gold table. The
[governance section](../governance/index.md) has the full reference.

## Access is code

Four parties decide access, and each one decides in one place
([access model](../governance/access-model.md)):

| Who decides | What | Where |
|---|---|---|
| Entra ID administrators | groups, their members, the service principals | your directory; layer 00 creates the service principals |
| platform team, layer 20 | which groups and service principals reach which workspace; who may act as the run service principal | `infra/layers/20-databricks-account` |
| platform team, layer 30 | Unity Catalog ownership and grants, secret scopes, warehouses, policies, workspace settings | `infra/layers/30-databricks-workspace` |
| product teams, bundles | who may view, run or change their jobs, pipelines and dashboards | `bundles/_shared/permissions.yml` and the bundle |

There is no access request form and no grant typed into a SQL editor. Giving someone access is a
pull request, reviewed like code. The how-to [onboard users](../how-to/onboard-users.md) has the
steps.

From an identity to what it can reach:

```mermaid
flowchart LR
  subgraph entra["Microsoft Entra ID"]
    g["groups<br/>admins, owners,<br/>engineers, analysts"]
    sp["service principals<br/>tf, deploy, run"]
  end
  subgraph l20["layer 20: account"]
    ws["workspace of the<br/>environment"]
  end
  subgraph l30["layer 30: Unity Catalog and workspace"]
    cat[("&lt;env&gt;_&lt;domain&gt;<br/>bound to one workspace")]
    gold[("gold schema")]
    scope["secret scope<br/>keyvault"]
    wh["SQL warehouses"]
  end
  subgraph b["bundles"]
    jobs["jobs, pipelines,<br/>dashboards"]
  end
  g -->|"assignment"| ws
  sp -->|"registration, assignment"| ws
  g -->|"engineers: catalog grants"| cat
  g -->|"analysts: SELECT"| gold
  sp -->|"run SP: read and write"| cat
  sp -->|"run SP: READ"| scope
  g -->|"CAN_USE"| wh
  g -->|"permissions.yml"| jobs
  jobs -->|"run_as"| sp
```

## People: groups from Entra ID

Groups reach the Databricks account through **automatic identity management**: Entra ID is the
source of truth, and a group appears in Databricks under its Entra name. Terraform creates no group
and manages no membership. The identities module (`infra/modules/account/identities`) looks each
group up by name and assigns it to the environment's workspace, from `workspace_groups` in
`infra/envs/<env>/20-databricks-account.tfvars`:

| Example group | Workspace role | What it is for |
|---|---|---|
| `grp-dbx-platform-admins` | ADMIN | the platform team; manages every deployment |
| `grp-dbx-uc-owners-<env>` | USER | owns the environment's Unity Catalog objects |
| `grp-dbx-<domain>-engineers` | USER | builds the domain's data products |
| `grp-dbx-<domain>-analysts` | USER | reads the domain's gold schema |

The names are examples (`<<FILL_ME>>` with your directory's names). Why not create groups in
Terraform? Membership changes every week, as people join, move and leave, and HR processes already
drive it in Entra ID. Two sources of truth would drift. The alternative, SCIM provisioning, is a
documented option, but use one mechanism, never both.

!!! warning "Pitfall"
    A group must exist in Entra ID **before** layer 20 runs, because the lookup fails the plan when
    it cannot find the name. And membership is not enough on its own: a new group reaches the
    workspace only through `workspace_groups`, and the data only through the grants of layer 30. Until
    both are merged and applied, its members gain nothing through it.

## Machines: three service principals per environment

[Chapter 1](01-big-picture.md) explained why deploying and running are separate identities. Here are the details
that matter when something is denied:

| Role | Name | Signs in from | Holds |
|---|---|---|---|
| Terraform | `sp-<prefix>-tf-<env>` | CI's Terraform jobs (federated credential) | workspace ADMIN, Databricks account admin, Contributor on the subscription |
| Deploy | `sp-<prefix>-deploy-<env>` | CI's bundle deployments (federated credential) | creates jobs and pipelines; sees data names only in test and prod |
| Run | `sp-<prefix>-run-<env>` | nothing: it has no federated credential | reads and writes the domain data; every job and pipeline in test and prod runs as it |

The service principals are **Entra ID-managed**: one identity for Azure and Databricks. Layer 00
creates them with federated credentials, so no client secret exists anywhere, and layer 20
registers them. The link between deploy and run is one role, from
`infra/modules/account/identities/main.tf`:

```hcl
resource "databricks_access_control_rule_set" "service_principal_users" {
  for_each = var.service_principal_users

  name = "accounts/${var.account_id}/servicePrincipals/${var.service_principals[each.key].application_id}/ruleSets/default"

  grant_rules {
    role = "roles/servicePrincipal.user"
    principals = concat(
      [for sp in each.value.service_principals : "servicePrincipals/${var.service_principals[sp].application_id}"],
      [for g in each.value.groups : "groups/${g}"]
    )
  }
  ...
}
```

- The rule set belongs to the **run** service principal. It says who may *use* it.
- `roles/servicePrincipal.user` lets a principal set `run_as` to the run service principal in a
  job or pipeline. It does not let anyone sign in as it.
- The principals are the deploy service principal and the platform admin group (for break-glass
  reruns). The admins also get `roles/servicePrincipal.manager`.

The split keeps credentials apart, not capabilities. CI's own token cannot read prod data, and
nothing can sign in as the run service principal. But the deploy service principal may set
`run_as` to the run service principal, and it manages the prod jobs (`CAN_MANAGE`), so whoever
controls a prod deployment controls code that runs with the run service principal's access. A
leaked or misused prod deploy token can therefore reach prod data indirectly, by deploying and
starting a job. That is by design, since CI must deploy jobs that run as that identity. What
protects the data are the controls around a prod deployment:

- the federated credential issues prod tokens only to this repository's `prod` environment
  (GitHub) or the prod deploy service connection (Azure DevOps);
- that environment needs an approval, and prod deploys only from `main`;
- every change is a reviewed pull request (CODEOWNERS);
- the serverless egress policy, once enforced, limits where a job can send data.

!!! note "The docs differ from the code"
    The [access model](../governance/access-model.md) says that "a leaked CI token therefore reaches
    neither prod data nor the identity that has it". Through `run_as`, a prod deploy token can
    reach prod data indirectly, as described above.

A fourth kind of identity appears during the migration: `additional_service_principals` in layer
20 registers extra identities such as the managed identity of the Azure Data Factory that calls jobs
in the hybrid phase ([Chapter 11](11-migration.md), where its missing job permission is noted).

## Unity Catalog: grants, ownership, bindings

### Grants at catalog level

Layer 30 grants privileges **at catalog level**, and everything below inherits them. [Chapter 4](04-infrastructure.md)
showed the named privilege sets in `local.privileges` and how a `domains` entry turns into grants.
Per environment, they add up to this:

| Principal | dev | test | prod |
|---|---|---|---|
| run service principal | read and write | read and write | read and write |
| deploy service principal | write (it deploys the shared dev copy) | names only (`BROWSE`), plus reads where `ci_reads` is set | names only |
| engineers group | read and write, create schemas | read | read |
| analysts group (where `analysts_group` is set) | `SELECT` on `gold` only | `SELECT` on `gold` only | `SELECT` on `gold` only |

Two design choices sit behind this table:

- **Engineers read, but never write, in test and prod.** Only the run service principal writes
  there, through jobs deployed from Git. A fix to production data is a code change or a job run, not
  an `UPDATE` in the SQL editor.
- **Analysts see `gold` only.** Bronze and silver are the platform's working layers. Reports read
  the published products, so a change inside silver cannot break a report.

Grants are **authoritative** (`databricks_grants`): Terraform sets the complete list for a
securable and revokes anything else at the next apply ([Chapter 4](04-infrastructure.md)'s pitfall). Terraform manages no
grants on single tables. A consumer outside the domain gets a schema-level or catalog-level grant
through `extra_catalog_grants` or an extra schema's `grants`, and a bundle grants only on what it
owns itself, such as a bundle-managed volume.

### Ownership

| Object | Owner |
|---|---|
| catalogs, schemas, volumes, external locations, the storage credential, connections | the environment's owner group (`groups.uc_owner`) |
| tables, views, materialized views, streaming tables | whoever creates them: the run service principal in test and prod, the developer in dev |
| jobs, pipelines, dashboards, alerts | the deploying identity: the deploy service principal in test and prod, the developer in dev |

Ownership matters because an owner can do anything to an object, including grant it to others.
That is why no person owns a production table: the run service principal creates them all.

!!! warning "Pitfall"
    There is one owner group per environment, and its members are that environment's Terraform
    service principal and the break-glass administrators. The Terraform service principal **must**
    be a member: Terraform creates a catalog, hands ownership to the group, and would lose its own
    rights on the catalog at that moment if it were not in the group. Do not share one owner group
    across environments either. The dev Terraform service principal would then own prod's catalogs.
    Layer 30's `check "uc_owner_is_environment_specific"` warns when the group's name lacks the
    environment.

### Catalogs bound to their workspace

All three environments share one metastore ([Chapter 1](01-big-picture.md)), yet a dev user cannot see prod data. Every
catalog is created `ISOLATED` and **bound** to its environment's workspace. A query from the dev
workspace cannot name `prod_sales`, whatever grants the user holds. The binding is the wall between
environments, and the grants are the rules inside each room. A workspace that must read another
environment's catalog (rare, and reviewed) is added through `additional_workspace_bindings`.

## Workspace objects: permissions and `run_as`

`bundles/_shared/permissions.yml` applies to every bundle's jobs, pipelines, dashboards, alerts and
workspace folder:

| Principal | dev | test | prod |
|---|---|---|---|
| platform admins | `CAN_MANAGE` | `CAN_MANAGE` | `CAN_MANAGE` |
| deploy service principal | | `CAN_MANAGE` | `CAN_MANAGE` |
| run service principal | | `CAN_VIEW` | `CAN_VIEW` |
| the product's engineers group | `CAN_VIEW` | `CAN_RUN` | `CAN_VIEW` |

- In **test and prod**, `run_as` in `bundles/_shared/targets.yml` makes every job and pipeline run
  as the run service principal, and the conformance check fails a test or prod target without it
  ([Chapter 6](06-bundles.md)).
- In **dev**, development mode runs a deployment as the engineer who deployed it. That is why
  colleagues get `CAN_VIEW` only. `CAN_RUN` on a colleague's dev job would let you run code with
  *their* data access.
- In **test**, engineers get `CAN_RUN` to rerun and repair the integration-test runs CI started.
  They change the jobs only through Git.
- **Dashboards** use `embed_credentials: false`, so each viewer queries with their own grants.

Layer 30's workspace settings close the side doors around this model:

| Setting | Effect |
|---|---|
| `restrict_workspace_admins` (`RESTRICT_TOKENS_AND_JOB_RUN_AS`) | a workspace admin may set `run_as` only to themselves or to a service principal they hold the User role on |
| `disable_personal_access_tokens` | people sign in with OAuth (`databricks auth login`), CI with workload identity federation |
| `disable_legacy_dbfs`, `disable_legacy_access` | every data access goes through Unity Catalog; the legacy storage and metastore paths are off |

Without the first setting, any workspace admin could make a job run as the run service principal
and so read all of production's data. With it, only the identities that hold the
`servicePrincipal.user` role from layer 20 can.

## Secrets

The rule is simple: **no secret in code, in parameters or in Terraform state.** Three mechanisms
keep it, in order of preference:

1. **No secret at all.** Unity Catalog connections, service credentials and the storage credential
   (a managed identity) give access without code ever touching a credential. Federation, Lakeflow
   Connect and the landing volumes use them. Prefer them wherever the source supports them.
2. **A Key Vault-backed secret scope** for what they do not cover, such as a SaaS API token or a
   JDBC password. Each environment has one scope, `keyvault`, pointing at that environment's Key
   Vault.
3. **Write-only Terraform arguments** for the secrets Terraform itself must pass, such as a
   connection's password: an `ephemeral` resource reads it from Key Vault, so it never reaches the
   state file ([Chapter 4](04-infrastructure.md)).

The scope, from `infra/layers/30-databricks-workspace/main.tf`:

```hcl
module "secret_scopes" {
  source = "../../modules/workspace/secret-scopes"

  scopes = {
    (var.secret_scope.name) = {
      key_vault_id  = local.f.key_vault.id
      key_vault_uri = local.f.key_vault.vault_uri
      acls          = merge({ for r in var.secret_scope.readers : r => "READ" }, { (local.sp.run) = "READ" })
    }
  }
}
```

- `var.secret_scope.name` defaults to `keyvault` in **every** environment, so code names only the
  scope and the key, never the environment. The scope points at a different vault in each
  environment.
- `local.f.key_vault` comes from layer 10's state: the vault that layer created behind its firewall
  and private endpoint.
- The run service principal always gets `READ`. `secret_scope.readers` adds others, which is
  normally the engineers in dev only.

Code reads a secret through the shared library's `get_secret(scope, key)` ([Chapter 7](07-shared-library.md)), as the JDBC
extract and the s03 REST pipeline do. A cluster's Spark configuration or environment variables can
reference one as `{{secrets/keyvault/<key>}}`. Databricks redacts secret values in notebook and job
output.

!!! warning "Pitfall"
    `READ` on a scope means read **every** secret in it, because a Key Vault-backed scope exposes the
    whole vault. Keep each environment's secrets in its own vault, and put nothing in the dev vault
    that is not dev-only. Redaction in output prevents accidents, not a determined user with `READ`.
    And the vault must use the **access policy** permission model: Key Vault-backed scopes do not
    support vaults that use Azure RBAC (`infra/modules/workspace/secret-scopes/main.tf` lists the
    requirements, which layer 10 meets). Creating the scope needs a Microsoft Entra ID token, which
    is why layer 30's provider signs in with Azure credentials ([Chapter 4](04-infrastructure.md)).
    [STATUS UNCONFIRMED] No Databricks page says whether a service principal, rather than a user,
    may create a Key Vault-backed scope. Layer 30 has not been applied yet, so its first apply will
    tell.

Why a workspace secret scope, when Unity Catalog now has **secrets** of its own
(`catalog.schema.secret`)? Unity Catalog secrets are granted per secret rather than per scope, every
read is audited, and they are visible in every workspace of the metastore. The Databricks-managed
kind is GA (no banner); secrets backed by Azure Key Vault are [BETA]. Reading them with
`dbutils` needs serverless environment version 4 or later, or Databricks Runtime 17.3 LTS, and they
cannot be used in a cluster's Spark configuration. The design spec keeps the Key Vault-backed scope,
which works on every runtime and keeps the values in the vault the security team already manages,
and lists Unity Catalog secrets as the future option. The move would replace `get_secret`'s scope
argument with a catalog and schema, and one `READ` per scope with a grant per secret
([Unity Catalog secrets](https://learn.microsoft.com/en-us/azure/databricks/security/secrets/unity-catalog-secrets)).

## Tags: cost, ownership, sensitivity

Every job and pipeline carries six mandatory tags, set once for all bundles in
`bundles/_shared/targets.yml` (`presets.tags`) from each bundle's variables
([tagging and classification](../governance/tagging-classification.md)):

| Tag | Says | Example |
|---|---|---|
| `cost_center` | who pays | `CC-0000` |
| `domain` | the owning domain, also the catalog's domain | `sales` |
| `product` | the data product | `orders` |
| `owner` | the accountable Entra ID group | `grp-dbx-sales-engineers` |
| `environment` | the target | `prod` |
| `data_classification` | the highest class of data the product handles | `confidential` |

`data_classification` takes one of four values everywhere: `public`, `internal`, `confidential`,
`restricted`. The checks are layered. The product template accepts only those values, the
conformance check refuses a job or pipeline without the six tags (in pull requests and before every
deploy), Terraform validates the tags of Azure resources and warehouses, and the daily
`v_untagged_cost` view and its alert catch what was created by hand.

What reaches the bill depends on the compute. Classic clusters and SQL warehouses carry their tags
into `system.billing.usage`. For serverless compute, Microsoft Learn names one source of billing
tags, the serverless **usage policy** [PUBLIC PREVIEW]. Layer 20 creates one per domain, in dev and
test only. The cost views of the observability bundle therefore fall back to the tags of the job
or pipeline behind each usage record, so serverless cost still splits by product ([Chapter 14](14-operations.md)).

### Governed tags

A **governed tag** is an account-level tag policy: its key accepts only listed values, and only
principals with the assigner role may set it. Layer 30 creates two from prod (they are
account-wide), `data_classification` with the four classes and `domain` with every environment's
domains. Governed tags apply to Unity Catalog securables, not to jobs. Every catalog carries the
domain's tags, for example `data_classification = confidential` on `<env>_sales`.

!!! warning "Pitfall"
    One tag policy serves all environments. A new domain therefore needs its value added to the
    governed `domain` tag **in prod's layer 30** before its catalog is applied anywhere, even in
    dev. Otherwise the catalog's tag assignment fails. `tests/contract/test_consistency.py` checks
    that every domain is an allowed value ([add a domain](../how-to/add-domain.md)).

### Data classification: documented only

`data_classification` is a **declared** class, per product and catalog. Databricks **Data
Classification** adds **detected** classes per column: an agent scans a catalog's tables, finds
names, email addresses, card numbers and more, and can tag the columns with system tags `class.*`.
The scan itself is GA (no banner), and its automatic tagging is [PUBLIC PREVIEW]. Neither
Terraform nor the bundles enable it. The guide lists the four steps to adopt it: enable it per
catalog in layer 30, review the detections, turn on automatic tagging, then protect the tagged
columns with a mask policy.

## Lineage

Unity Catalog records lineage by itself: every read and write of a Unity Catalog table by a
pipeline, job, notebook, query or dashboard, down to the column. The template configures nothing
for it beyond keeping all data in Unity Catalog and reading tables by name
([lineage guide](../governance/lineage.md)).

| Need | Where |
|---|---|
| one table's upstream and downstream, interactively | Catalog Explorer, the table's **Lineage** tab |
| lineage as data, for a product or a report | `system.access.table_lineage`, `system.access.column_lineage` |
| a pipeline's flows as declared | its event log table in the domain's `ops` schema (`flow_definition` events) |

Before you change a gold table, ask who reads it. A lineage row without a target is a read:

```sql
SELECT source_table_full_name, entity_type, entity_id, created_by, max(event_time) AS last_read
FROM system.access.table_lineage
WHERE source_table_full_name LIKE 'prod_sales.gold.orders%'
  AND target_type IS NULL
  AND event_date >= current_date() - INTERVAL 90 DAYS
GROUP BY ALL
ORDER BY last_read DESC;
```

- The `LIKE` filter on the three-part name keeps the query in prod. The metastore holds every
  environment, so always filter on the catalog prefix or `workspace_id`.
- A query from Power BI is recorded with its user (`created_by`) and no workspace object.
- The system tables keep 395 days. Lineage does not follow a rename, which is one more reason table
  names are fixed ([naming](../governance/naming.md)). A read by path, not by name, shows no
  column lineage in Catalog Explorer; `system.access.column_lineage` still records it, with the path
  in `source_path` or `target_path` instead of a table name.

!!! warning "Pitfall"
    `system.access` shows the lineage of the **whole metastore**: every environment, every table
    name, notebook path and user, whatever the reader's grants on those tables. Only the prod run
    service principal and the `system_table_readers` of prod's layer 30 may read it. Grant that list
    sparingly. Catalog Explorer, by contrast, shows a user only the catalogs bound to their workspace,
    and masks the objects they cannot browse.

## Row filters and column masks: documented only

No table in the repository has a row filter or a column mask, and Terraform declares no
attribute-based access control (ABAC) policy. The prerequisites are in place: governed tags and the
catalogs' `data_classification` tag. The [access model](../governance/access-model.md#row-filters-and-column-masks)
recommends one tool per need:

| Need | Recommended |
|---|---|
| mask every column of a sensitivity class, in every table, including future ones | an ABAC column mask policy on the domain catalog, matching a governed tag |
| rows per country, region or business unit | an ABAC row filter policy, or a row filter driven by a mapping table of groups and countries, not a catalog per country |
| one special rule on one table | a SQL function set with `ALTER TABLE ... SET ROW FILTER` or `ALTER COLUMN ... SET MASK` |

ABAC policies are GA (no banner; metastore-level policies are Beta). Their strength is that they act on **tags**, so a table
created next month is covered the moment its columns are tagged, with no extra grant. In this
template a policy would belong in layer 30 (`databricks_policy_info`), because it needs `MANAGE` on
the catalog. The guide has a sketch for the sales domain.

!!! warning "Pitfall"
    Filters and masks act on the identity that runs the query. Power BI in DirectQuery applies them
    per viewer only with single sign-on to the SQL warehouse. With a stored credential, every
    viewer sees what that one identity sees ([Chapter 11](11-migration.md)). And an ABAC `MATCH COLUMNS` condition
    reads tags set on the **column itself**: tags inherited from the catalog or schema count in
    `WHEN` conditions, not for choosing columns.

## Security reviews and accepted risks

Checkov scans `infra/` (`bash ci/scripts/tf-check.sh`) and fails on any finding. CI runs it on a
pull request that changes `infra/`, the linter settings, the check script or the pinned tool
versions (`needs_checks` in `ci/scripts/changed_layers.py`), and the pre-commit hook runs it
locally. A finding the template accepts is skipped inline, next to the resource, with its reason,
and [security exceptions](../reference/security-exceptions.md) lists every skip with what to do
when your baseline needs more. A contract test keeps that table and the skips in step. The other
accepted risks are documented where they are decided: the account-admin trade-off in
[infra/README.md](../../infra/README.md#isolation-trade-off-account-admin), the network deviations
in [networking](../architecture/networking.md#deviations), the CI risks in
[ci/README.md](../../ci/README.md#accepted-risks), and the preview features in production in the
[feature status register](../reference/feature-status.md#preview-features-in-production).

## Key takeaways

- Access is code. Entra ID owns people and groups, layer 20 assigns identities to workspaces,
  layer 30 owns Unity Catalog grants, secrets and settings, and bundles own job permissions.
- Three service principals per environment split the duties. Terraform builds, deploy creates jobs
  but cannot read data, and run reads and writes data but cannot be signed in as. The
  `servicePrincipal.user` role links deploy to run.
- Grants are made at catalog level and are authoritative. Engineers write only in dev, analysts read
  only gold, catalogs are bound to their own workspace, and no person owns a production table.
- Secrets stay out of code. Connections and credentials come first, then the `keyvault` scope
  (`get_secret`), and write-only Terraform arguments keep passwords out of state.
- Six mandatory tags carry cost, ownership and classification, checked in CI and in a daily cost
  view. Governed tags restrict catalog tag values, and lineage is captured automatically.
- Row filters, column masks, ABAC policies and data classification are **documented only**. The
  tags they would act on are in place.
- Next, [Chapter 13](13-cicd-testing.md) covers CI/CD and testing: how changes reach each environment, and what proves
  them.

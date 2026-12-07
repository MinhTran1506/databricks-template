# Access model

Access is code. Entra ID holds the people and their group memberships, Terraform registers the
identities, assigns them to the workspaces and grants Unity Catalog privileges, and each bundle sets
who may view, run or change what it deploys. A grant made by hand on a securable that Terraform
manages authoritatively (catalogs, schemas, volumes, connections, credentials, external locations)
is removed by the next Terraform apply; system-table grants are not authoritative, and Terraform
manages no grants on tables.

| Who decides | What | Where |
|---|---|---|
| Entra ID administrators | groups and their members, service principals | your directory (`<<FILL_ME>>`), layer 00 for the service principals |
| Platform team, layer 20 | which groups and service principals exist in which workspace, who may act as the run service principal | [layer 20 main.tf](../../infra/layers/20-databricks-account/main.tf) |
| Platform team, layer 30 | Unity Catalog ownership and grants, secrets, warehouses, policies, workspace settings | [layer 30 main.tf](../../infra/layers/30-databricks-workspace/main.tf) |
| Product teams, bundles | permissions on jobs, pipelines, dashboards and alerts; grants on bundle-managed volumes | [permissions.yml](../../bundles/_shared/permissions.yml) |

How to give a new person access is in [Onboard users](../how-to/onboard-users.md).

## People: Entra ID groups

Groups arrive in the Databricks account through automatic identity management, with Entra ID as
the source of truth (design §8.2: recommended over SCIM provisioning; do not use both). Terraform
creates no group and manages no membership: the
[identities module](../../infra/modules/account/identities/main.tf) looks each group up by name and
assigns it to the environment's workspace from `workspace_groups` in
`infra/envs/<env>/20-databricks-account.tfvars`.

| Example group | Workspace | Role |
|---|---|---|
| `grp-dbx-platform-admins` | ADMIN | the platform team: manages every deployment, may act as the run service principal |
| `grp-dbx-uc-owners-<env>` | USER | owns the environment's Unity Catalog objects (see [Ownership](#ownership)) |
| `grp-dbx-data-engineers` | USER | engineers of the platform domain |
| `grp-dbx-<domain>-engineers` | USER | build the domain's data products |
| `grp-dbx-<domain>-analysts` | USER | read the domain's gold schema |

The names are examples (`<<FILL_ME>>` with your directory's names). A group must exist in the
account before layer 20 runs: the lookup fails the plan otherwise.

## Service principals

Every environment has three service principals with separate duties. Layer 00 creates them in
Entra ID with federated credentials for CI, so no secret exists anywhere; layer 20 registers them in
the Databricks account and assigns them to the workspace.

| Role | Name | Workspace | Azure | Used by |
|---|---|---|---|---|
| Terraform | `sp-<prefix>-tf-<env>` | ADMIN | Contributor on the environment's subscription, plus Role Based Access Control Administrator limited by condition to storage and Event Grid roles; Storage Blob Data Contributor on its environment's state container | CI's Terraform jobs (federated credential `ci-terraform-<env>`) |
| Deploy | `sp-<prefix>-deploy-<env>` | USER | none | CI's bundle deployments (`ci-deploy-<env>`) |
| Run | `sp-<prefix>-run-<env>` | USER | none | the jobs and pipelines of test and prod; it has no federated credential, so nothing logs in as it |

- The deploy service principal holds the role `roles/servicePrincipal.user` on the run service
  principal: it may set `run_as` to it in a bundle, not log in as it. The platform admin group
  holds the same role (break-glass reruns) and `roles/servicePrincipal.manager`.
- `additional_service_principals` in layer 20 registers further identities, such as the managed
  identity of an Azure Data Factory that calls Databricks jobs during the migration's hybrid phase.
- The deploy service principal deploys code but cannot read data in prod; the run service principal
  reads and writes data but is never used by CI. A leaked CI token therefore reaches neither prod
  data nor the identity that has it.

## Unity Catalog grants

Layer 30 grants at catalog level; schemas, tables, views and volumes inherit. The grants are
authoritative (`databricks_grants`): Terraform sets the complete list of a securable and removes
anything else at the next apply.

| Principal | Privileges on `<env>_<domain>` | Environments | Variable |
|---|---|---|---|
| run service principal | `USE_CATALOG`, `USE_SCHEMA`, `SELECT`, `MODIFY`, `CREATE_TABLE`, `CREATE_MATERIALIZED_VIEW`, `CREATE_FUNCTION`, `CREATE_VOLUME`, `EXECUTE`, `READ_VOLUME`, `WRITE_VOLUME` | all | — |
| deploy service principal | `USE_CATALOG`, `USE_SCHEMA`, `BROWSE`: names only | test, prod | `deploy_access = "names"` |
| deploy service principal | the engineer write privileges below | dev only (validated) | `deploy_access = "write"` |
| deploy service principal, extra | `SELECT`, `EXECUTE`, `READ_VOLUME`, so the integration suite can check the tables CI's jobs wrote | dev and test; refused in prod | `domains.<d>.ci_reads` |
| engineers group | `USE_CATALOG`, `USE_SCHEMA`, `SELECT`, `MODIFY`, `CREATE_SCHEMA`, `CREATE_TABLE`, `CREATE_MATERIALIZED_VIEW`, `CREATE_FUNCTION`, `CREATE_VOLUME`, `EXECUTE`, `READ_VOLUME`, `WRITE_VOLUME`, `BROWSE` | dev | `engineer_access = "write"` |
| engineers group | `USE_CATALOG`, `USE_SCHEMA`, `SELECT`, `EXECUTE`, `READ_VOLUME`, `BROWSE`: read only, the run service principal writes | test, prod | `engineer_access = "read"` |
| analysts group | `USE_CATALOG`, `BROWSE` on the catalog; `USE_SCHEMA`, `SELECT`, `EXECUTE` on `gold` only | where `analysts_group` is set | `domains.<d>.analysts_group` |
| anyone else | what the domain declares | as declared | `extra_catalog_grants`, `grants` of `extra_schemas` and `extra_volumes` |

The variables and their validations are in
[variables.tf](../../infra/layers/30-databricks-workspace/variables.tf); the analysts group must
differ from the engineers group, because both grants are keyed by group.

Other securables of layer 30:

| Securable | Access |
|---|---|
| catalog binding | every catalog is `ISOLATED` and bound to its environment's workspace only (plus `additional_workspace_bindings`), so prod data is invisible from the dev workspace although the metastore is shared |
| external locations, storage credential | owner only; no one reads files directly, data is read through volumes (`READ_VOLUME`) |
| connections, foreign catalogs | the `grants` of each entry in `connections` and `foreign_catalogs` |
| secret scope `keyvault` | `READ` for the run service principal always, plus `secret_scope.readers` (the engineers in dev only) |
| SQL warehouses | `CAN_USE` for the run and deploy service principals and the warehouse's `can_use`; `CAN_MONITOR` for `can_monitor`; `CAN_MANAGE` for the platform admins |
| cluster policies | `CAN_USE` for the deploy and run service principals on job and pipeline policies, plus `can_use_groups` |
| system tables | `USE_CATALOG` on `system`, `USE_SCHEMA` and `SELECT` on the enabled schemas, for the prod run service principal and the `system_table_readers` of the prod tfvars; granted only by the environment with `manage_shared_objects = true` (prod) and not authoritative, so grants made by hand stay |

The prod `system_table_readers` list (`<<FILL_ME>>` entries) names the identities of the other
environments that read system tables: the test run service principal, which owns the test
observability views; the dev deploy service principal, for the shared dev deployment; and the group
of engineers who develop platform-observability in dev. Dev and test grant nothing on `system`
themselves.

Bundles grant on what they own only: a bundle-managed volume carries its own `grants:`. The
platform-observability views are owned by the run service principal in test and prod and run with
its rights, so readers need `SELECT` on the views, never on `system.*`; the owner needs the
system-table grants above
([bundle README](../../bundles/platform-observability/README.md#how-access-works)).

## Ownership

| Object | Owner |
|---|---|
| catalogs, schemas, volumes, external locations, storage credential, connections of an environment | the group in `groups.uc_owner` |
| tables, views, materialized views and streaming tables | the identity that creates them: the run service principal in test and prod, the developer in dev |
| jobs, pipelines, dashboards, alerts | the deploying identity: the deploy service principal in test and prod, the developer in dev |

The owner group is one group per environment whose only members are that environment's Terraform
service principal and break-glass administrators. The Terraform service principal must be a member,
or it loses its rights on an object as soon as it hands over ownership; one group for every
environment would make the dev Terraform service principal an owner of prod objects. Layer 30's
`check "uc_owner_is_environment_specific"` warns when the group name lacks the environment. Catalogs
are created with `force_destroy = false`: Terraform refuses to drop a catalog that holds data.

## Workspace objects: bundle permissions and run_as

[permissions.yml](../../bundles/_shared/permissions.yml) applies to every bundle's jobs, pipelines,
dashboards, alerts and workspace folder:

| Principal | dev | test | prod |
|---|---|---|---|
| platform admins | `CAN_MANAGE` | `CAN_MANAGE` | `CAN_MANAGE` |
| deploy service principal | — | `CAN_MANAGE` | `CAN_MANAGE` |
| run service principal | — | `CAN_VIEW` | `CAN_VIEW` |
| the product's engineers group | `CAN_VIEW` | `CAN_RUN` (rerun and repair integration runs) | `CAN_VIEW` |

- **run_as.** In test and prod every job and pipeline runs as the run service principal
  (`run_as.service_principal_name` in [targets.yml](../../bundles/_shared/targets.yml)); the
  conformance check fails a test or prod target without it. In dev, development mode runs a
  deployment as the engineer who deployed it, which is why colleagues get `CAN_VIEW` only: `CAN_RUN`
  would let them run code with someone else's data access.
- **Changes go through Git.** In test and prod only CI deploys; nobody but the platform admins may
  change a deployed job by hand, and prod deploys only from `main`.
- **Dashboards** use `embed_credentials: false`: each viewer queries with their own grants.

The workspace settings of layer 30 close the paths around this model:

| Setting | Value | Effect |
|---|---|---|
| `restrict_workspace_admins` | `true` (`RESTRICT_TOKENS_AND_JOB_RUN_AS`) | workspace admins may set a job's `run_as` only to themselves or to a service principal they hold the User role on, and create tokens only for such service principals |
| `disable_personal_access_tokens` | `true` | people sign in with OAuth (`databricks auth login`), CI with workload identity federation |
| `disable_legacy_dbfs`, `disable_legacy_access` | `true` | every data access goes through Unity Catalog; the workspace's legacy storage and metastore paths are switched off |

## Row filters and column masks

**Not implemented.** No table of the template has a row filter or a column mask, and Terraform
declares no attribute-based access control (ABAC) policy. The design (§8.1, §8.2) documents the
approach; the prerequisites are in place: governed tags (prod, see
[tagging and classification](tagging-classification.md)) and catalog tags such as
`data_classification`.

| Need | Recommended | Status here |
|---|---|---|
| hide or mask every column of a sensitivity class, in every table, now and later | an ABAC column mask policy on the domain catalog matching a governed tag | documented only |
| rows per country, region or business unit | an ABAC row filter policy, or a row filter on a `country_code` column driven by a mapping table of group and country; not a catalog per country (§8.1) | documented only |
| one table with one special rule | a table-level row filter or column mask: a SQL function set with `ALTER TABLE ... SET ROW FILTER` or `ALTER COLUMN ... SET MASK` | documented only |

An ABAC policy masks by tag, so it covers tables that do not exist yet. A sketch for the sales
domain; the policy needs `MANAGE` on the catalog or its ownership, so in this template it belongs
in layer 30 (Terraform resource `databricks_policy_info`), run by the Terraform service principal:

```sql
CREATE FUNCTION prod_platform.governance.mask_string(value STRING) RETURNS STRING
  RETURN '***';

CREATE POLICY mask_restricted_columns
  ON CATALOG prod_sales
  COMMENT 'Mask columns classified as restricted'
  COLUMN MASK prod_platform.governance.mask_string
  TO `account users` EXCEPT `<<FILL_ME>>`
  FOR TABLES
  MATCH COLUMNS has_tag_value('data_classification', 'restricted') AS col
  ON COLUMN col;
```

`MATCH COLUMNS` reads the tags set on the column itself, so the columns to protect must be tagged;
`WHEN` conditions also see tags inherited from the catalog and schema. The `governance` schema is an
example: add it to the platform domain's `extra_schemas`. Power BI applies these rules per viewer
only with single sign-on to the SQL warehouse (see the
[phased approach](../migration/phased-approach.md)). References:
[ABAC](https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/abac/),
[CREATE POLICY](https://learn.microsoft.com/en-us/azure/databricks/sql/language-manual/sql-ref-syntax-ddl-create-policy),
[row filters and column masks](https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/filters-and-masks/).

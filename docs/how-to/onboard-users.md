# Onboard users and groups

Use this guide when a person joins a team, or when a new Microsoft Entra ID group needs access to
the platform. Nobody is granted anything individually here: people are members of Entra ID groups,
and the groups carry every right. Automatic identity management makes Entra ID groups usable in
Databricks by name, without SCIM provisioning. Three places then give a group its rights:

| Right | Where | Managed by |
|---|---|---|
| Sign in to a workspace (`USER` or `ADMIN`) | layer 20 `workspace_groups` | Terraform |
| Data: catalogs, schemas, volumes, connections; compute: SQL warehouses, cluster policies, secrets | layer 30 `domains`, `sql_warehouses`, `cluster_policies`, `secret_scope`, `connections` | Terraform |
| Workspace objects a bundle deploys: jobs, pipelines, dashboards | [bundles/_shared/permissions.yml](../../bundles/_shared/permissions.yml) and the product's group variables | bundles |

The model behind it is the [access model](../governance/access-model.md).

## Prerequisites

- The group exists in Entra ID; adding or removing members is done there by the group's owners,
  not in this repository.
- Automatic identity management is enabled for the Databricks account
  ([infra/README.md](../../infra/README.md#prerequisites)).
- For a new group: Terraform from the platform network with `az login`, and a pull request.

## Steps

1. **A person: add them to the group of their role.** In Entra ID, add the user to one of the
   groups below (the names are the repository's examples, `<<FILL_ME>>` with yours). Nothing else
   changes: no Terraform run, no bundle deploy.

    | Role | Group (example) | Gets |
    |---|---|---|
    | Engineer of a domain | `grp-dbx-sales-engineers` | workspace `USER`; the domain catalog: write in dev (personal schemas too), read in test and prod; `CAN_VIEW` on colleagues' dev copies, `CAN_RUN` in test, `CAN_VIEW` in prod; the `<env>-adhoc` warehouse, `dev-etl` and the dev cluster policies |
    | Analyst of a domain | `grp-dbx-sales-analysts` | workspace `USER`; `SELECT` on the domain's `gold` schema; the `<env>-adhoc` warehouse; `CAN_VIEW` on dashboards whose `consumers_group` it is |
    | Platform engineer | `grp-dbx-data-engineers` | as an engineer, for the `platform` and `reference` domains; reads secrets in dev |
    | Platform administrator | `grp-dbx-platform-admins` | workspace `ADMIN`; `CAN_MANAGE` on every bundle deployment |

    Keep the Unity Catalog owner groups (`grp-dbx-uc-owners-<env>`) to the environment's Terraform
    service principal and break-glass accounts: they own every catalog.

1. **A new group: assign it to the workspaces.** In
   [`infra/envs/dev/20-databricks-account.tfvars`](../../infra/envs/dev/20-databricks-account.tfvars)
   and the same file of test and prod, add it to `workspace_groups` with `USER` (`ADMIN` is for the
   platform administrators only):

    ```hcl
    workspace_groups = {
      # ... the groups already there
      "grp-dbx-finance-analysts" = "USER"
    }
    ```

1. **Grant the new group data.** In
   [`infra/envs/dev/30-databricks-workspace.tfvars`](../../infra/envs/dev/30-databricks-workspace.tfvars)
   and the same file of test and prod, one of:

    - **The domain's engineers or analysts.** Each domain has one `engineers_group` and one
      `analysts_group`. Recommended for a second team with the same rights: make its group a member
      of the existing group in Entra ID, so there is one grant to keep.
    - **Other rights on a catalog.** `domains.<domain>.extra_catalog_grants`, a map of group to
      privileges, granted on the catalog and inherited by every schema:

        ```hcl
        extra_catalog_grants = { "grp-dbx-finance-analysts" = ["USE_CATALOG", "USE_SCHEMA", "SELECT", "BROWSE"] }
        ```

    - **One schema or volume only.** `grants` of an entry in `extra_schemas` or `extra_volumes`.
    - **A connection or a foreign catalog.** Its `grants` (`USE_CONNECTION`; `USE_CATALOG`,
      `USE_SCHEMA`, `SELECT`).
    - **System tables.** `system_table_readers`, applied by the environment with
      `manage_shared_objects = true` (prod).

    The privilege sets the convention grants are in
    [main.tf](../../infra/layers/30-databricks-workspace/main.tf) (`privileges`).

1. **Give the new group compute.** In the same layer 30 files: `sql_warehouses.<name>.can_use`
   (or `can_monitor`); in dev, `cluster_policies.<policy>.can_use_groups` for classic compute and
   `secret_scope.readers` for secrets (test and prod: only the run service principal reads
   secrets). With usage policies on ([PUBLIC PREVIEW]), engineers who deploy dev bundles are
   listed in the policy's `user_groups` in layer 20.

1. **Plan, review, merge.**

    ```bash
    uv run just tf-plan 20-databricks-account dev
    uv run just tf-plan 30-databricks-workspace dev
    ```

    Open a pull request; after the merge CI applies dev, then test and prod after approval.

1. **Workspace objects of the bundles.** A product names its groups in its `databricks.yml`
   variables: `engineers_group` gets the levels of `permissions.yml` per target,
   `consumers_group` gets `CAN_VIEW` on the product's dashboard, and `platform_admins_group`
   (in [bundles/_shared/variables.yml](../../bundles/_shared/variables.yml)) `CAN_MANAGE`. To hand
   a product to another group, change the variable's default in the product's `databricks.yml`
   and deploy. These permissions cover workspace objects only, never data.

1. **Dev access for an engineer.** Once in the engineers group, the engineer signs in and deploys
   a personal copy:

    ```bash
    databricks auth login --host <workspace-url> --profile <your-profile>
    uv run just setup
    uv run just deploy bundles/<domain>/<product> <your-profile>
    ```

    The deploy creates their personal schemas (`dev_<user>_<product>_silver` and so on) in the dev
    catalog, which the dev `CREATE_SCHEMA` privilege allows
    ([personal dev schemas](../../bundles/README.md#personal-dev-schemas)).

## Verify

- The new user, in a SQL editor of the workspace:

    ```sql
    SELECT current_user(), is_account_group_member('grp-dbx-sales-engineers');
    SHOW GRANTS ON CATALOG dev_sales;
    ```

- A group's effective privileges, including inherited ones:

    ```bash
    databricks grants get-effective catalog dev_sales --principal grp-dbx-sales-analysts \
      --profile <your-profile>
    ```

- The layer 20 plan of a new group adds one `databricks_mws_permission_assignment`; the layer 30
  plan changes the grants of the securables you named and nothing else.
- Bundle permissions: `databricks jobs get-permissions <job-id> --profile <your-profile>` lists the
  group at the level of [permissions.yml](../../bundles/_shared/permissions.yml) for that target.

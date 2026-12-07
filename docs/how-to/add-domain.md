# Add a domain or team

Use this guide when a business domain (supply chain, finance) or a new team starts building data
products. A domain is one entry of the `domains` map in Terraform layer 30: it creates the catalog
`<env>_<domain>` in every environment with its schemas, landing volumes and grants. The team then
generates its first data product from the template, registers it with CI and becomes the code
owner of its folder. Catalogs per domain are explained in
[catalogs and schemas](../decisions/catalog-strategy.md); the groups and their rights in the
[access model](../governance/access-model.md).

A team that joins an existing domain needs no Terraform change: add its people to the domain's
groups ([Onboard users and groups](onboard-users.md)) and continue at step 6.

## Prerequisites

- A domain name in lowercase snake_case (`supply_chain`): it becomes the catalog `<env>_<domain>`,
  the `domain` tag and the folder `bundles/<domain>/`. See [naming](../governance/naming.md).
- Entra ID groups for the domain, created by your directory administrators (automatic identity
  management makes them usable in Databricks by name): engineers, analysts (optional) and owners,
  following the example names `grp-dbx-<domain>-engineers`, `grp-dbx-<domain>-analysts` and
  `grp-dbx-<domain>-owners`. The analysts group must differ from the engineers group.
- The source systems the domain receives first (each becomes `bronze_<source>` and
  `landing.<source>`; see [Add a source](add-source.md)).
- The Git team that will review the domain's bundles, and the domain's cost center.
- Terraform from the platform network with `az login`; a dev profile for the bundle.

## Steps

1. **Allow the domain as a tag value (a pull request of its own).** In
   [`infra/envs/prod/30-databricks-workspace.tfvars`](../../infra/envs/prod/30-databricks-workspace.tfvars),
   add the domain to `governed_tags.domain.values`:

    ```hcl
    domain = {
      description = "Owning data domain."
      values      = ["platform", "reference", "sales", "supply_chain"]
    }
    ```

    Layer 30 tags each domain's catalog `domain = <domain>`, and the governed tag, one policy for
    the whole account, refuses a value it does not list
    ([governed tags](../governance/tagging-classification.md#governed-tags)). CI applies dev, then
    test, then prod, so in the domain's own pull request the dev apply would fail before prod adds
    the value. Merge this change first and let CI apply it through prod, then go on with the next
    steps. `tests/contract/test_consistency.py`
    (`test_every_domain_is_an_allowed_value_of_the_governed_domain_tag`) fails while a `domains`
    entry of any environment has no value here.

1. **Assign the groups to the workspaces.** In
   [`infra/envs/dev/20-databricks-account.tfvars`](../../infra/envs/dev/20-databricks-account.tfvars)
   and the same file of test and prod, add the groups to `workspace_groups`:

    ```hcl
    workspace_groups = {
      "grp-dbx-platform-admins"        = "ADMIN"
      # ... the groups already there
      "grp-dbx-supply-chain-engineers" = "USER"
      "grp-dbx-supply-chain-analysts"  = "USER"
    }
    ```

    Optional, for cost attribution of serverless spend: a usage policy per environment in
    `usage_policies.policies` ([PUBLIC PREVIEW]; on in dev and test, off in prod), in dev for
    example:

    ```hcl
    "dev-supply-chain" = {
      custom_tags = { cost_center = "<<FILL_ME>>", domain = "supply_chain" }
      user_groups = ["grp-dbx-supply-chain-engineers"]
    }
    ```

    Products set its ID as `budget_policy_id` per target (layer 20 output `usage_policy_ids`;
    [cost controls](../operations/cost-controls.md)).

1. **Add the domain.** In
   [`infra/envs/dev/30-databricks-workspace.tfvars`](../../infra/envs/dev/30-databricks-workspace.tfvars)
   and the same file of test and prod, add an entry to `domains`:

    ```hcl
    supply_chain = {
      comment         = "Supply chain data products."
      sources         = ["wms"]
      engineers_group = "grp-dbx-supply-chain-engineers"
      analysts_group  = "grp-dbx-supply-chain-analysts"
      tags            = { data_classification = "internal" }
    }
    ```

    | Key | Effect ([variables.tf](../../infra/layers/30-databricks-workspace/variables.tf)) |
    |---|---|
    | `sources` | one `bronze_<source>` schema and one external volume `landing.<source>` each |
    | `engineers_group` | catalog privileges by `engineer_access`: write in dev, read in test and prod |
    | `analysts_group` | `USE_CATALOG` and `BROWSE` on the catalog, `USE_SCHEMA`, `SELECT` and `EXECUTE` on `gold` |
    | `extra_schemas`, `extra_volumes`, `extra_catalog_grants` | anything beyond the convention; they cannot redefine `landing`, `silver`, `gold`, `ops` or a bronze schema |
    | `ci_reads` | the deploy service principal may read the catalog, for the integration suite; dev and test only, refused in prod |
    | `tags` | Unity Catalog tags on the catalog (`domain` is added) |

    Every domain also gets `silver`, `gold` and `ops`; the run service principal writes everywhere
    and the deploy service principal sees names only (dev: write, `deploy_access = "write"`).

1. **Give the groups compute.** In the same layer 30 files: add the analysts and engineers to
   `sql_warehouses."<env>-adhoc".can_use` and, in dev, the engineers to
   `sql_warehouses."dev-etl".can_use` (dev SQL tasks run as the engineer who deployed them). In
   dev only, add the engineers to `cluster_policies.<policy>.can_use_groups` if they need classic
   compute and to `secret_scope.readers` if they read secrets.

1. **Plan, review, merge.**

    ```bash
    uv run just tf-plan 20-databricks-account dev
    uv run just tf-plan 30-databricks-workspace dev
    ```

    A `<<FILL_ME>>` you add or replace (the usage policy's `cost_center`) changes the
    configuration reference: regenerate it, then lint:

    ```bash
    uv run --frozen python ci/scripts/config_reference.py --write
    uv run just lint
    ```

    Open a pull request with the tfvars changes; after the merge CI applies dev, then test and prod
    after their approvals. Products cannot deploy before the catalog exists in their target.

1. **Generate the first data product.** From the repository root, signed in to dev:

    ```bash
    uv run just new-product <domain> <your-profile>
    ```

    Answer the `domain` prompt with the same domain: the bundle lands in
    `bundles/<domain>/<product>`. Type the real group names of steps 2 and 3 at `owner_group`,
    `engineers_group` and `consumers_group`, and the domain's cost center: the defaults are the
    sales example's groups (`grp-dbx-sales-owners`, `grp-dbx-sales-engineers`),
    `grp-dbx-<domain>-analysts` (for this domain `grp-dbx-supply_chain-analysts`) and `CC-0000`.
    The prompts (`product_name`, `source_system`, `owner_group`, `engineers_group`,
    `consumers_group`, `cost_center`, `data_classification`, `ingestion_pattern`, ...) are listed
    in the [template README](../../templates/data-product/README.md) and its
    [schema](../../templates/data-product/databricks_template_schema.json). Then replace the
    remaining values: `grep -rn "<<FILL_ME>>" bundles/<domain>/<product>`.

1. **Register the bundle with CI.** Paste the generated `ci-paths.snippet` under `bundles:` in
   [ci/bundle-paths.yml](../../ci/bundle-paths.yml): its `paths` trigger the bundle (its folder,
   `bundles/_shared/**`, and `src/dataplatform/**` for products that install the shared library)
   and `deploy: [test, prod]` sends it to both after the merge. A bundle missing from the registry
   fails the contract tests.

1. **Make the team the code owner.** Paste the line of `CODEOWNERS.snippet` into
   [.github/CODEOWNERS](../../.github/CODEOWNERS) under "One line per data product", with the Git
   team that maps to the owners group (`/bundles/<domain>/<product>/ @<<FILL_ME>>/<team>`). On Azure
   DevOps, add a required reviewers branch policy for the same path. Delete both snippet files.

1. **Validate, test and deploy to dev.**

    ```bash
    uv run just validate bundles/<domain>/<product>
    uv run just validate bundles/<domain>/<product> prod
    (cd bundles/<domain>/<product> && uv run --group dev pytest)
    uv run just deploy bundles/<domain>/<product> <your-profile>
    ```

    The new bundle's variables and `<<FILL_ME>>` placeholders are on the configuration reference:
    regenerate it and lint (`uv run --frozen python ci/scripts/config_reference.py --write`, then
    `uv run just lint`). Open a pull request with the bundle, the registry entry, the CODEOWNERS
    line and the reference. After the merge CI deploys it to test and, after approval, to prod.
    The template details are in [the example product](../../bundles/sales/orders/README.md).

## Verify

- The dev plan of layer 30 adds the catalog and its objects:
  `module.uc_domain["<domain>"].databricks_catalog.this`, its workspace binding, its tag
  assignments (`databricks_entity_tag_assignment.catalog["domain"]` and
  `["data_classification"]`), the schemas (`bronze_<source>`, `landing`, `silver`, `gold`,
  `ops`), the landing volumes and the grants. Besides them it changes only what step 4 changed:
  the warehouse permissions (`module.sql_warehouses`) and, in dev, the cluster policy permissions
  and secret scope ACLs you added the engineers to. Nothing is replaced or destroyed.
- After the apply, as an engineer of the domain in dev:

    ```sql
    SHOW SCHEMAS IN dev_supply_chain;
    SHOW GRANTS ON CATALOG dev_supply_chain;
    ```

- The registry knows the bundle:
  `uv run python ci/scripts/changed_bundles.py --all --target prod` lists it, and
  `uv run --frozen pytest tests/contract/test_ci.py -q -k "registered or trigger_paths"` passes.
- A pull request that changes only the code owners' folder asks the new team for review.

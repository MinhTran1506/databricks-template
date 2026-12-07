# Add a source

Use this guide when a domain starts to receive data from a source system it does not have yet: a
new file feed, a database, a SaaS application or an API. A source takes two changes. Terraform
layer 30 gives it a place in the domain: a bronze schema and a landing volume, plus a Unity
Catalog connection when Databricks reads the system itself. A data product bundle then ingests it.
The choice of ingestion is explained in the [ingestion decision guide](../decisions/ingestion.md).

## Prerequisites

- The domain exists in layer 30 (`domains.<domain>` in each
  `infra/envs/<env>/30-databricks-workspace.tfvars`). If not, [add the domain](add-domain.md)
  first.
- A short name for the source: lowercase snake_case, 2 to 31 characters
  (`^[a-z][a-z0-9_]{1,30}$`). It becomes the schema `bronze_<source>` and the volume
  `landing.<source>`, so pick the system's name (`crm`, `sap`), not a table's.
- Databases and SaaS applications: host, port and a technical user of the source, with the user
  name and password stored as secrets in each environment's Key Vault (only the names go into the
  repository).
- Terraform: an Azure CLI login (`az login`) on a machine in the platform network. The state
  storage is private and layer 30 talks to the private workspace
  ([network reachability](../../infra/README.md#network-reachability)).
- The bundle: a dev profile and membership of the domain's engineers group.

## Steps

1. **Register the source in the domain.** In
   [`infra/envs/dev/30-databricks-workspace.tfvars`](../../infra/envs/dev/30-databricks-workspace.tfvars),
   and the same file of test and prod, add the name to `domains.<domain>.sources`:

    ```hcl
    sales = {
      comment         = "Sales and commercial data products."
      sources         = ["sap", "crm", "pos"] # pos is the new source
      engineers_group = "grp-dbx-sales-engineers"
      analysts_group  = "grp-dbx-sales-analysts"
      tags            = { data_classification = "confidential" }
    }
    ```

    Layer 30 creates the schema `bronze_pos` and the external volume `landing.pos` (the landing
    container's folder for the catalog and source, read as `/Volumes/<env>_sales/landing/pos`).
    Both inherit the domain's catalog grants: the run service principal writes, the engineers
    write in dev and read in test and prod (`domains` in
    [variables.tf](../../infra/layers/30-databricks-workspace/variables.tf)).

1. **Add a connection (databases, SaaS, Federation only).** File feeds skip this step, and so
   does a database read with the template's `jdbc` pattern, which uses no Unity Catalog
   connection: its job reads the login from the Key Vault secrets `<source>-jdbc-user` and
   `<source>-jdbc-password` through the secret scope, and the database from the bundle variable
   `jdbc_url`. In dev the job runs as the engineer who deployed it, so add the domain's engineers
   to `secret_scope.readers` in the dev file (and to
   `cluster_policies."job-classic".can_use_groups`: the extract runs on classic compute). For the
   other sources, add an entry to `connections` in
   the same files, named `<env>_<name>` (the bundles add the environment prefix themselves,
   `${bundle.target}_<name>`):

    ```hcl
    connections = {
      dev_erp_sqlserver = {
        connection_type = "SQLSERVER"
        options         = { host = "<server>.database.windows.net", port = "1433", trustServerCertificate = "false" }
        secret_options  = { user = "erp-sql-user", password = "erp-sql-password" } # Key Vault secret names
        grants          = { "grp-dbx-sales-engineers" = ["USE_CONNECTION"] }
      }
    }
    ```

    - `secret_options` name Key Vault secrets. Terraform reads them as ephemeral values and writes
      them to the connection only (`options_wo`), never to its state. To rotate a password,
      update the secret, then raise `secret_version`.
    - Grant `USE_CONNECTION` to whoever runs the ingestion: the engineers group in dev (a dev
      pipeline runs as the engineer who deployed it), the run service principal's application ID
      in test and prod.
    - To read the source in place instead of copying it (Lakehouse Federation), also add a
      `foreign_catalogs` entry `<env>_<source>` on the connection, with `USE_CATALOG`,
      `USE_SCHEMA` and `SELECT` grants.
    - Event Hubs (scenario s04) uses a `service_credentials` entry instead of a connection.
    - A private source must be reachable. Lakeflow Connect gateways run on classic compute in the
      workspace VNet and need a route to the source. Serverless compute (Federation) reaches a
      private Azure resource through an NCC private endpoint: layer 20
      `ncc_extra_private_endpoint_rules` (`resource_id`, `group_id`), approved on the resource
      after the apply ([manual steps](../../infra/README.md#4-manual-steps-after-layer-20-cannot-be-automated-safely)).

1. **Plan, review, merge.** Plan dev from the platform network:

    ```bash
    uv run just tf-plan 30-databricks-workspace dev
    uv run just tf-plan 20-databricks-account dev    # only when you added an NCC rule
    ```

    Open a pull request with the tfvars changes. CI posts the dev plan; after the merge it applies
    dev, then test and prod after their approvals.

1. **Choose the ingestion.** Recommended options first; the scenario READMEs have the details.

    | Source | Ingestion | Template `ingestion_pattern` | Pattern |
    |---|---|---|---|
    | Files dropped in landing | Auto Loader streaming table | `autoloader` | [s01](../../src/pipelines/s01_files_autoloader/README.md) |
    | Many file feeds of the same shape | source definitions in YAML | `metadata-driven` | [s08](../../src/pipelines/s08_metadata_driven/README.md) |
    | Database with a Lakeflow Connect connector | gateway + ingestion pipeline | `lakeflow-connect` | [s02](../../src/pipelines/s02_relational/README.md) |
    | Database without a connector | JDBC watermark job, classic compute | `jdbc` | [s02](../../src/pipelines/s02_relational/README.md) |
    | SaaS application with a connector | Lakeflow Connect connector | none: start from s03 | [s03](../../src/pipelines/s03_saas_api/README.md) |
    | REST API without a connector | `rest_api` Python data source [STATUS UNCONFIRMED] | `rest` | [s03](../../src/pipelines/s03_saas_api/README.md) |
    | Event Hubs | Kafka streaming table | none: start from s04 | [s04](../../src/pipelines/s04_streaming/README.md) |
    | Read in place, no copy | foreign catalog (step 2) | none | [s02](../../src/pipelines/s02_relational/README.md) |

1. **Ingest it in a data product.** One of:

    - **A new product.** Run `uv run just new-product <domain> <your-profile>` and answer
      `source_system` with the source name and `ingestion_pattern` from the table; for
      `lakeflow-connect`, `connection_name` is the connection key without `<env>_`
      (`erp_sqlserver`). The prompts are listed in the
      [template README](../../templates/data-product/README.md). Then finish the product as
      [Add a domain or team](add-domain.md) describes (snippets, registry, code owners), and
      before the pull request regenerate the configuration reference, which lists the new
      bundle: `uv run --frozen python ci/scripts/config_reference.py --write`, then
      `uv run just lint`.
    - **An existing product.** Add the bronze table to `src/pipeline/transformations/` with its
      own schema variable (`bronze_<source>`, a personal schema in dev) and landing path, as
      [Add a table](add-table.md) describes.
    - **A metadata-driven product.** Add one file per feed to the product's `config/sources/`
      (the reference pipeline s08 keeps its definitions in `src/config/sources/`, for example
      [outlets.yml](../../src/config/sources/outlets.yml)), named after its `name`
      (`<name>.yml`): the pipeline refuses a file whose name differs. The fields are those of
      [source.schema.json](../../src/config/schemas/source.schema.json): `name`,
      `source_system`, `format`, `path` (relative to the landing root), `keys` and `sequence_by`
      are required; `description`, `options`, `schema_hints`, `schema_evolution_mode`,
      `scd_type` (1 or 2), `track_history_except`, `rule_set` and `enabled` are optional. The
      pipeline reads them with
      the shared library, which it installs through its pipeline environment ([PREVIEW], see the
      [feature status](../reference/feature-status.md)).

    Files are delivered to `/Volumes/<env>_<domain>/landing/<source>/<product>/`: point the export,
    the SFTP drop or the ADF copy there (layer 30 output `volume_paths` lists the volumes).

1. **Validate, deploy to dev and run.**

    ```bash
    uv run just validate bundles/<domain>/<product>
    uv run just deploy bundles/<domain>/<product> <your-profile>
    cd bundles/<domain>/<product>
    databricks bundle run <pipeline_key> --validate-only --profile <your-profile>
    databricks bundle run <job_key> --profile <your-profile>
    ```

    After the merge CI deploys the bundle to test, then to prod after approval.

## Verify

- The dev plan of layer 30 only adds resources: the schema and the volume, and the connection
  with its grants when you added one. A plan that replaces or destroys a schema is wrong: stop
  and read it.

    ```text
    module.uc_domain["<domain>"].databricks_schema.this["bronze_<source>"] will be created
    module.uc_domain["<domain>"].databricks_volume.this["<source>"] will be created
    module.uc_connections.databricks_connection.this["<env>_<name>"] will be created
    ```

- After the apply, in a SQL editor of the workspace:

    ```sql
    SHOW SCHEMAS IN dev_sales LIKE 'bronze_*';
    DESCRIBE VOLUME dev_sales.landing.pos;
    ```

- A connection exists: `databricks connections get <env>_<name> --profile <your-profile>`.
- Source definitions under `src/config/sources` match their schema:
  `uv run --frozen pytest tests/contract/test_config_schemas.py -q`. A product's own
  `config/sources` is checked when its pipeline graph is built: the `--validate-only` update above
  fails naming the source (`source '<name>'`) and the field, or the file whose name does not match
  its `name`.
- The first run fills the bronze table: `SELECT count(*), max(_ingested_at) FROM <table>` (the
  template's bronze tables carry `_ingested_at` and `_source_file`).

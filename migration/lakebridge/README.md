# Lakebridge: analyze, transpile, reconcile

[Lakebridge](https://databrickslabs.github.io/lakebridge/) is the Databricks Labs migration
toolkit. This toolkit uses three of its parts:

| Part | Used for | Status (Lakebridge v0.16.0, checked 2026-12-06) |
|---|---|---|
| Analyzer | Inventory and complexity report of the Synapse code, ADF pipelines and SSIS packages | no label |
| Transpile (Morpheus, BladeBridge) | Converting T-SQL (dialect `synapse` or `mssql`) to Databricks SQL | no label |
| Switch (`llm-transpile`) | LLM-based conversion to notebooks | [EXPERIMENTAL] (Lakebridge's label): opt-in, review everything |
| Reconcile | Comparing SQL Server or Oracle sources with the loaded tables | no label; reads the sources with `remote_query`, [STATUS UNCONFIRMED] whether a workspace preview is still needed (Reconcile setup, step 2) |

Synapse itself is not a supported Reconcile source: Synapse tables are compared by this toolkit's
[reconciliation job](../reconciliation/README.md). Lakebridge is a Databricks Labs project; read
its repository for the support statement before relying on it in production.

## Install

Prerequisites: Python 3.10 to 3.14, Java 21 or later (Morpheus), the Databricks CLI signed in to a
**dev** workspace with your own user (`databricks auth login`), and access to GitHub, Maven
Central and PyPI from your machine.

```bash
databricks labs install lakebridge --profile <dev profile>
databricks labs lakebridge install-transpile --profile <dev profile>      # asks the questions of transpile/config.yml
databricks labs lakebridge configure-reconcile --profile <dev profile>    # asks the questions of reconcile/reconcile.yml
```

## Analyze

Export the code first: the Synapse objects as one `.sql` file per object (SSMS or Azure Data
Studio "Generate Scripts"), the factory as its Git folder or ARM export.

```bash
databricks labs lakebridge analyze \
  --source-directory <exported code> \
  --report-file <reports>/lakebridge-analyzer-results.xlsx \
  --generate-json true
```

The report (Excel, plus JSON with `--generate-json true`; the report folder must exist) counts
objects, statements and complexity per file. Use it with the inventories
([migration/inventory](../inventory/README.md)) to size the waves. The CLI asks for the source
technology (Synapse, ADF, SSIS, ...); the values `--source-tech` accepts are not documented, so
answer the prompt instead of passing the flag. Run it once per technology.

## Transpile

```bash
databricks labs lakebridge transpile \
  --transpiler-config-path ~/.databricks/labs/remorph-transpilers/databricks-morph-plugin/lib/config.yml \
  --source-dialect synapse \
  --input-source <exported code> \
  --output-folder <converted code> \
  --error-file-path <reports>/transpile-errors.log \
  --catalog-name <dev catalog> --schema-name <scratch schema> \
  --profile <dev profile>
```

- [transpile/config.yml](transpile/config.yml) holds the same settings, as `install-transpile`
  writes them; the flags override it.
- One transpiler per run, chosen by the plugin's config.yml: Morpheus (parses the SQL, then
  generates Databricks SQL; folder `databricks-morph-plugin`) or BladeBridge (pattern-based; folder
  `bladebridge`), both under `~/.databricks/labs/remorph-transpilers/`. Start with Morpheus for
  Synapse code; compare with BladeBridge on the files Morpheus reports as errors.
- Validation is on by default: each converted statement is compiled on the workspace of
  `--profile` against `--catalog-name`/`--schema-name`. Keep it on, and use a dev profile and a
  dev catalog.
- The error file is the review list. Every converted object is then reviewed against the
  [Synapse examples](../synapse/README.md) and parameterized (`USE CATALOG IDENTIFIER(:catalog)`)
  before it enters a bundle.
- Switch (`databricks labs lakebridge llm-transpile ... --accept-terms true`) runs as a Databricks
  job on a foundation model and writes notebooks. [EXPERIMENTAL]: use it for the files the other
  transpilers cannot convert, never without review.

## Reconcile (SQL Server and Oracle sources)

Setup, once per environment:

1. A Unity Catalog connection to the source (Terraform layer 30 `connections`, for example
   `dev_erp_sqlserver`) and `USE CONNECTION` for the identity that runs Reconcile.
2. `remote_query`, which Reconcile reads the source with. [STATUS UNCONFIRMED] Lakebridge's
   documentation asks a workspace admin to turn on the workspace preview "Enable Databricks preview
   of `remote_query` feature"; the Databricks `remote_query` reference has no preview label and
   requires Databricks Runtime 18.3 or later, or a Pro or serverless SQL warehouse on 2025.35 or
   later. Turn the preview on if the workspace still lists it.
3. [reconcile/reconcile.yml](reconcile/reconcile.yml) answered in `configure-reconcile`, and the
   table configuration copied to `/Workspace/Users/<you>/.lakebridge/` under the name
   `recon_config_<dialect>_<connection>_<report_type>.json`
   ([example](reconcile/recon_config_mssql_dev_erp_sqlserver_all.json); the connection part must
   match the connection name's case).

```bash
databricks labs lakebridge reconcile --profile <profile>              # report_type of reconcile.yml
databricks labs lakebridge aggregates-reconcile --profile <profile>   # only the tables' aggregates
```

Report types: `schema` (columns and types), `row` (hash of every row, no keys needed), `data`
(rows and columns joined on `join_columns`), `all` (data and schema). Per table: `join_columns`,
`select_columns` or `drop_columns`, `column_mapping` for renamed columns, `transformations` (one
SQL expression per side, for example trimming CHAR padding; Reconcile uses it as written and
replaces its own NULL handling, so it must return a string and map NULL to `'_null_recon_'`,
as in the example), `column_thresholds` and
`table_thresholds` for tolerated differences, `filters` per side, and `aggregates` (`SUM`, `COUNT`,
`MIN`, `MAX`, `AVG`, ... per `group_by_columns`). Results go to tables in
`metadata_config.catalog.schema` (here `<env>_platform.reconciliation`) and an AI/BI dashboard.
Serverless is the default compute. A classic cluster (`job_overrides.existing_cluster_id`) needs
DBR 17.3 or later according to Lakebridge, 18.3 according to the `remote_query` reference: use 18.3.

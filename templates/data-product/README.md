# Template: data-product

Custom [bundle template](https://docs.databricks.com/dev-tools/bundles/templates) that creates a
data-product bundle following the platform conventions. Generated bundles validate `--strict` for
dev, test and prod and pass the CI conformance check unchanged.

```bash
databricks bundle init templates/data-product --output-dir bundles/<domain>
```

Run it from the repository root, signed in to the dev workspace (`databricks auth login`).
The bundle lands in `bundles/<domain>/<product_name>`, the depth its `../../_shared` includes expect.

## Questions

| Prompt | Used for | Example |
|---|---|---|
| `domain` | catalog `<env>_<domain>`, tag, names | `sales` |
| `product_name` | folder, bundle, table, job and pipeline names | `orders` |
| `source_system` | bronze schema `bronze_<source>`, landing folder | `crm` |
| `owner_group` / `engineers_group` | tag `owner`, CODEOWNERS / bundle permissions | `grp-dbx-sales-owners` |
| `cost_center` | tag `cost_center` (chargeback) | `CC-1234` |
| `data_classification` | tag `data_classification` | `confidential` |
| `ingestion_pattern` | `autoloader` (landing files), `lakeflow-connect` (database via a UC connection), `none` (existing table) | `autoloader` |
| `source_format` | Auto Loader format (autoloader only) | `json` |
| `connection_name` | UC connection without `<env>_` (lakeflow-connect only) | `erp_sqlserver` |
| `key_column` / `date_column` | silver key (latest row per key) / gold aggregation date | `order_id` / `order_date` |
| `include_dashboard` | AI/BI dashboard over gold | `yes` |

## What it generates

```text
<product>/
├── databricks.yml               product variables, personal dev schemas (shared targets/permissions included)
├── resources/
│   ├── <product>.pipeline.yml   serverless pipeline: (bronze) -> silver -> gold, event log in ops
│   ├── <product>.job.yml        file-arrival trigger (autoloader) or schedule; retries, notifications
│   ├── <product>_gateway.pipeline.yml, <product>_ingestion.pipeline.yml   (lakeflow-connect)
│   └── <product>.dashboard.yml  (include_dashboard)
├── src/
│   ├── pipeline/transformations/{bronze,silver,gold}.py   pyspark.pipelines declarations only
│   ├── <product>_lib/transformations.py                   business logic: pure DataFrame functions
│   └── dashboards/<product>.lvdash.json
├── tests/                       unit tests of <product>_lib on local Spark
├── pyproject.toml               `uv run --group dev pytest`
├── README.md
├── CODEOWNERS.snippet, ci-paths.snippet   lines to add to the repository files
```

| Pattern | Bronze | Silver | Gold |
|---|---|---|---|
| `autoloader` | streaming table, Auto Loader from `/Volumes/<catalog>/landing/<source>/<product>/` | AUTO CDC (SCD 1): latest row per key | materialized view `<product>_by_day` |
| `lakeflow-connect` | streaming tables written by the Lakeflow Connect ingestion pipeline (gateway on classic compute) | materialized view | same |
| `none` | an existing table (`source_table` variable) | materialized view | same |

Later phases add JDBC / REST / metadata-driven ingestion, dbt, and the shared Python library (a
wheel) to the template.

## Example and tests

`bundles/sales/orders` is generated from `examples/sales_orders.json`. Do not edit it by hand.
Change the template, then regenerate it:

```bash
rm -rf bundles/sales/orders
databricks bundle init templates/data-product --config-file templates/data-product/examples/sales_orders.json --output-dir bundles/sales
```

`tests/bundles/test_template.py`:

- generates every ingestion pattern (with and without dashboard);
- validates each bundle `--strict` for dev, test and prod, and runs the conformance check;
- runs `bundle plan -t dev` and checks that every table goes to a personal schema;
- checks that `bundles/sales/orders` equals a fresh generation;
- runs the generated unit tests on local Spark, when `pyspark` is installed.

## Writing template files

- Files ending in `.tmpl` are rendered with Go templates (`{{.domain}}`). Other files are copied as they are.
- `template/__preamble.tmpl` removes files that an option does not need (`{{skip ...}}`).
- Bundle interpolation (`${var.catalog}`) is not template syntax and passes through untouched.
- Literal `{{` in a rendered file (for example a job parameter `{{job.trigger.time.iso_date}}`) must be
  written as `{{"{{"}}`.

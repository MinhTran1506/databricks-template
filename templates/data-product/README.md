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
| `consumers_group` | CAN_VIEW on the dashboard | `grp-dbx-sales-analysts` |
| `cost_center` | tag `cost_center` (chargeback) | `CC-1234` |
| `data_classification` | tag `data_classification` | `confidential` |
| `ingestion_pattern` | `autoloader` (landing files), `lakeflow-connect` (database via a UC connection), `jdbc` (database without a connector), `rest` (REST API), `metadata-driven` (landing files described in YAML), `none` (existing table) | `autoloader` |
| `source_format` | landing file format (autoloader, metadata-driven) | `json` |
| `connection_name` | UC connection without `<env>_` (lakeflow-connect only) | `erp_sqlserver` |
| `key_column` / `date_column` | silver key (latest row per key) / gold aggregation date | `order_id` / `order_date` |
| `sequence_column` | orders the versions of a key (silver keeps the highest); jdbc: extract watermark; rest: the API's filter field (not for lakeflow-connect, none) | `updated_at` |
| `include_dashboard` | AI/BI dashboard over gold | `yes` |
| `include_dbt` | dbt project on the gold table, run by a dbt task | `no` |

## What it generates

```text
<product>/
├── databricks.yml               product variables, personal dev schemas (shared targets/permissions included)
├── resources/
│   ├── <product>.pipeline.yml   serverless pipeline: (bronze) -> silver -> gold, event log in ops
│   ├── <product>.job.yml        file-arrival trigger (autoloader, metadata-driven) or schedule; jdbc extract task
│   ├── <product>_gateway.pipeline.yml, <product>_ingestion.pipeline.yml   (lakeflow-connect)
│   ├── <product>.dashboard.yml  (include_dashboard)
│   └── <product>_dbt.job.yml    dbt task, runs when gold changes (include_dbt)
├── config/                      (metadata-driven)
│   ├── sources/<product>.yml    source definition: format, path, keys, sequence, SCD type, rule set
│   └── quality/<product>.yml    expectation rule set
├── src/
│   ├── pipeline/transformations/{bronze,silver,gold}.py   pyspark.pipelines declarations only
│   │                            (bronze.py: autoloader, rest; metadata-driven: sources.py and gold.py)
│   ├── <product>_lib/transformations.py                   business logic: pure DataFrame functions
│   ├── dashboards/<product>.lvdash.json
│   └── dbt/                     dbt project: models on gold, profiles/ for local runs (include_dbt)
├── tests/                       unit tests of <product>_lib on local Spark
├── pyproject.toml               `uv run --group dev pytest`
├── README.md
├── CODEOWNERS.snippet, ci-paths.snippet   lines to add to .github/CODEOWNERS and ci/bundle-paths.yml
```

| Pattern | Bronze | Silver | Gold |
|---|---|---|---|
| `autoloader` | streaming table, Auto Loader from `/Volumes/<catalog>/landing/<source>/<product>/` | AUTO CDC (SCD 1): latest row per key | materialized view `<product>_by_day` |
| `lakeflow-connect` | streaming tables written by the Lakeflow Connect ingestion pipeline (gateway on classic compute) | materialized view | same |
| `jdbc` | table appended by the job's `extract` task: the shared `src/jobs/jdbc_incremental_extract.py` (watermark, classic job cluster) | AUTO CDC (SCD 1) | same |
| `rest` | streaming table from the shared `rest_api` Python data source (raw JSON; [STATUS UNCONFIRMED], see s03) | `parse_records` types the fields, then AUTO CDC (SCD 1) | same |
| `metadata-driven` | one streaming table per definition in `config/sources` (shared generator, Auto Loader) | AUTO CDC by the definition's keys, with its rule set | same |
| `none` | an existing table (`source_table` variable) | materialized view | same |

`jdbc`, `rest` and `metadata-driven` use the shared library `src/dataplatform`: the bundle builds it
as a wheel on every deploy (artifact `dataplatform`, `uv build`) and installs it in the pipeline
environment or the job task, so the product never copies library code. `jdbc` stays on classic compute
because serverless reaches databases only through Unity Catalog connections; prefer
`lakeflow-connect` when a connector supports the source.

With `include_dbt`, the dbt models live in `src/dbt` next to the pipeline: the dbt task runs them on
the gold table after each refresh (table update trigger). They lint from their own folder with the
jinja templater (`.sqlfluff` there), which is why the repository's root `.sqlfluffignore` skips
`dbt/` folders.

## Example and tests

`bundles/sales/orders` is generated from `examples/sales_orders.json`. Do not edit it by hand.
Change the template, then regenerate it:

```bash
rm -rf bundles/sales/orders
databricks bundle init templates/data-product --config-file templates/data-product/examples/sales_orders.json --output-dir bundles/sales
```

`tests/bundles/test_template.py`:

- generates every ingestion pattern (with and without dashboard and dbt);
- validates each bundle `--strict` for dev, test and prod, and runs the conformance check;
- checks the wheel artifact and its installs (library patterns), the dbt task and the classic
  extract cluster (jdbc only), and parses the extract task's parameters with the script's own parser;
- imports every generated pipeline with the fake `pyspark.pipelines` (`tests/fake_dp.py`): the code
  reads exactly the configuration keys the bundle sets and declares the expected datasets and flows;
- validates the generated metadata-driven definitions against the shared JSON schemas;
- runs ruff on the generated Python and sqlfluff on the generated dbt models;
- runs `bundle plan -t dev` and checks that every table, and every `--<x>-schema=` job argument,
  goes to a personal schema;
- checks that `bundles/sales/orders` equals a fresh generation;
- runs the generated unit tests on local Spark (autoloader and rest), when `pyspark` is installed.

## Writing template files

- Files ending in `.tmpl` are rendered with Go templates (`{{.domain}}`). Other files are copied as they are.
- `template/__preamble.tmpl` removes files that an option does not need (`{{skip ...}}`).
- Bundle interpolation (`${var.catalog}`) is not template syntax and passes through untouched.
- Literal `{{` in a rendered file (for example a job parameter `{{job.trigger.time.iso_date}}`) must be
  written as `{{"{{"}}`.

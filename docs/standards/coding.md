# Coding standards

Style is decided by the linters, not in review. `uv run just lint` runs every linter CI runs
([lint.sh](../../ci/scripts/lint.sh)) and reports all findings at once; `uv run just setup` installs
git hooks that run the same tools on the files of each commit
([.pre-commit-config.yaml](../../.pre-commit-config.yaml), plus gitleaks for secrets). Terraform has
its own script, `bash ci/scripts/tf-check.sh`. Lines are at most 120 characters in Python, SQL and
YAML.

| Language | Tool | Configuration |
|---|---|---|
| Python | ruff (`ruff check`, `ruff format`) | `[tool.ruff]` in [pyproject.toml](../../pyproject.toml) |
| SQL | sqlfluff, dialect `databricks` | [.sqlfluff](../../.sqlfluff), [.sqlfluffignore](../../.sqlfluffignore), `src/dbt/.sqlfluff` for dbt |
| YAML | yamllint `--strict` | [.yamllint.yml](../../.yamllint.yml) |
| Terraform | `terraform fmt`, `validate`, `terraform test`, tflint, checkov | [.tflint.hcl](../../.tflint.hcl), [.checkov.yaml](../../.checkov.yaml) |
| Shell | shellcheck | [.shellcheckrc](../../.shellcheckrc) |
| GitHub workflows, Azure Pipelines | actionlint, [check_ado_pipelines.py](../../ci/scripts/check_ado_pipelines.py) | the workflow files |

## Python

- **ruff** with the default rules plus `I` (import order), `UP` (current Python syntax), `B`
  (likely bugs), `PLW` (pylint warnings) and `RUF`; target Python 3.12, the version of the
  serverless environment. Formatting is `ruff format`, never by hand. Pipeline sources may use
  `spark` without defining it (`F821` is ignored in `src/pipelines/**`: the runtime injects it).
  A data product's own `pyproject.toml` keeps the same line length.
- **Pure transformations, separate wiring.** Logic that can be wrong about the data is a function
  from DataFrame to DataFrame in a module without decorators, I/O or `spark.conf`: `utilities/` in
  the reference pipelines (e.g. [cleansing.py](../../src/pipelines/s06_silver/utilities/cleansing.py)),
  `src/<product>_lib/` in a data product
  ([transformations.py](../../bundles/sales/orders/src/orders_lib/transformations.py)). The files in
  `transformations/` only declare datasets (`@dp.table`, `@dp.materialized_view`,
  `dp.create_streaming_table`, `dp.create_auto_cdc_flow`) and wire inputs to those functions. Unit
  tests import the functions and run them on local Spark with a handful of rows.
- **Current APIs.** `from pyspark import pipelines as dp` (formerly `import dlt`), `AUTO CDC`
  (formerly `APPLY CHANGES`), Unity Catalog names, volumes for files. The declarative feature comes
  first: AUTO CDC, expectations and Auto Loader before hand-written MERGE or file tracking.
- **No literals.** Catalogs, schemas, paths, URLs and secret names come from the pipeline
  `configuration` or job parameters, set by bundle variables per target.
  `dataplatform.common.config.setting(spark, key)` reads a setting and fails with the missing key's
  name; `qualified(...)` quotes Unity Catalog names; job scripts take arguments (`--catalog`,
  `--ops-schema`). Values that differ per company are `<<FILL_ME>>`, listed in the
  [configuration reference](../reference/configuration.md).
- **Secrets** are read at run time with `dataplatform.common.secrets.get_secret` from the Key
  Vault-backed scope; they never appear in code, configuration or logs. Jobs log with
  `dataplatform.common.logging.log_event`, which redacts credential-like keys.
- **SQL from Python** passes values as named parameters (`spark.sql(text, args={...})`, parameter
  markers in SQL files); table names go through `qualified(...)`. The one exception is a clause
  that takes only a literal, such as `COMMENT`: there the code escapes its own constant
  (`_text()` in
  [jdbc/extract.py](../../src/dataplatform/src/dataplatform/ingestion/jdbc/extract.py)).

### Shared library or product code

| Put it in | When | Example |
|---|---|---|
| [`src/dataplatform`](../../src/dataplatform/README.md) | two or more products need it, or it is a platform convention (audit columns, rule sets, MERGE, backfill windows) | `add_audit_columns`, `quality.rules` |
| the product's `src/<product>_lib` | the logic belongs to one product's data | `standardize_columns` of sales/orders |

The library has its own rules ([README](../../src/dataplatform/README.md#rules-of-the-library)):
nothing runs at import time, PySpark is not a dependency (the runtime provides it), the only
runtime dependency is `pyyaml`. Every bundle that uses it builds and installs the wheel on deploy,
and change detection redeploys those bundles when the library changes; a breaking change updates
its callers in the same pull request. Never copy library code into a product.

## SQL

- **sqlfluff** with the `databricks` dialect and the placeholder templater, which understands both
  parameter styles of the repository: named markers of SQL file tasks (`:catalog`) and pipeline
  configuration (`${catalog}`). `uv run sqlfluff lint <path>` checks one file.
- **Capitalization**: keywords, literals and types in upper case, functions and identifiers in
  lower case.
- **Excluded rules**, each for a reason written in `.sqlfluff`: `AM04` (`SELECT *` is deliberate in
  bronze), `ST06` (column order follows the business meaning), `RF04` (system tables have columns
  named like keywords). `COMMENT` clauses may exceed the line length.
- **dbt** models are Jinja: they are linted from `src/dbt` with its own configuration. The T-SQL
  files of the migration toolkit are not linted as Databricks SQL; their converted siblings are.
- **Parameters, not text.** SQL file tasks receive names and values as named parameters and
  reference objects with one `IDENTIFIER(...)` per name part, e.g.
  `IDENTIFIER(:catalog).IDENTIFIER(:schema).fact_order_lines`, or `IDENTIFIER(:gold_schema).t`
  where one parameter holds the quoted catalog and schema
  ([s09_sales_by_outlet_day.sql](../../src/jobs/sql/s09_sales_by_outlet_day.sql)). Concatenating
  inside `IDENTIFIER` (`IDENTIFIER(:a || '.' || :b)`) is deprecated from Databricks Runtime 18.0,
  and `test_identifiers_are_not_concatenated` in
  [test_sql_tasks.py](../../tests/contract/test_sql_tasks.py) refuses it.
- **Tables**: managed Unity Catalog tables with `CLUSTER BY AUTO` (or an explicit `CLUSTER BY`
  where the access paths are known), no partitioning or Z-ORDER on new tables, a `COMMENT` on every
  table and view ([table layout](../decisions/table-layout.md)).

## YAML

yamllint with the repository's configuration, warnings fail (`--strict`):

- 2-space indentation, sequences indented consistently within a file;
- no `---` document start: files begin with a comment that says what the file is;
- values `true` and `false` only (keys such as `on:` are not checked);
- one space before an inline comment;
- template sources (`templates/data-product/template/`) are skipped: they contain Go template
  actions; the template tests validate what they generate.

Bundle files follow the resource library's shapes
([resource library](../../bundles/_shared/resource-library/README.md)); configuration files under
`src/config` match their JSON schemas in `src/config/schemas` (contract tests).

## Terraform

- `terraform fmt` formatting; every root and module passes `terraform validate`.
- **tflint** with the `terraform` recommended preset and the `azurerm` ruleset, plus: snake_case
  names, a description on every variable and output, a type on every variable, the standard module
  structure (`main.tf`, `variables.tf`, `outputs.tf`).
- **checkov** over `infra/`. A finding that is accepted is skipped inline, next to the resource, with
  its reason: `#checkov:skip=<id>:<reason>`. There is no global skip list.
- Inputs are validated where a wrong value would be expensive (`validation` blocks, e.g. the SQL
  warehouse auto-stop minimum). Modules with logic worth testing have mocked-provider tests in
  `tests/*.tftest.hcl`, run by `terraform test` (e.g.
  [sql_warehouses.tftest.hcl](../../infra/modules/workspace/sql-warehouses/tests/sql_warehouses.tftest.hcl)).
- Data stores carry `prevent_destroy = true`. Test and prod are applied only by the Terraform
  pipeline ([infra/README.md](../../infra/README.md)).

## Shell

Bash scripts in `ci/scripts` source [lib.sh](../../ci/scripts/lib.sh) (`set -euo pipefail`, `run`,
`die`, `usage`), start with a comment that shows their usage, and pass shellcheck. The pipeline YAML
only wires tools, identities and approvals; every step calls a script, so a developer can run the
same step locally ([ci/README.md](../../ci/README.md#scripts)).

## Tests

Each level answers a different question; a change adds tests at the level where its risk is
(design §8.5, the suites in [test.sh](../../ci/scripts/test.sh)).

| Level | Folder | Runs | Command | Covers |
|---|---|---|---|---|
| Unit | `tests/unit` | laptop, every pull request | `uv run just test` | pure functions, the library, job drivers, CI scripts |
| Contract | `tests/contract` | same | `uv run just test` | configuration against JSON schemas, pipeline graphs, SQL tasks, build artifacts, CI files, the docs |
| Data quality | `tests/data_quality` | same | `uv run just test` | each rule set classifies sample rows as intended ([data quality](data-quality.md#tests)) |
| Bundles | `tests/bundles` | every pull request (needs the Databricks CLI) | `bash ci/scripts/test.sh bundles`, `uv run just validate <bundle> [target]` | `bundle validate --strict` of every bundle and target against a fake workspace, the conformance check, the data product template |
| Delta | marked `delta` in the folders above | every pull request | `bash ci/scripts/test.sh delta` | MERGE and writes on local Delta Lake |
| Integration | `tests/integration` | after the test deployment (CD); in dev on request | `uv run just integration <stage> <profile> <schema-prefix>` | the reference pipelines end to end on seeded data, the Synapse SQL examples |

A data product's own tests live in `bundles/<domain>/<product>/tests` and run from the product
folder (`uv run --group dev pytest`). CI does not run them yet: run them before you open the pull
request.

## Names

| Thing | Convention | Example |
|---|---|---|
| Python modules, functions, variables | snake_case | `jdbc_incremental_extract.py`, `plan_windows` |
| pipeline folders | `transformations/` (dataset definitions), `utilities/` (pure functions), `explorations/` | `src/pipelines/s06_silver/transformations/order_lines.py` |
| bundle resource files | `<name>.<type>.yml` | `orders.pipeline.yml`, `s09_backfill.job.yml` |
| SQL files of jobs | the scenario or product first | `s09_sales_by_outlet_day.sql` |
| rule sets, source definitions | the file name is the set's `name` | `src/config/quality/orders.yml` with `name: orders` |
| Terraform | snake_case resources, variables and outputs; modules by area | `modules/workspace/sql-warehouses` |

Catalogs, schemas, tables, jobs, pipelines, identities and Azure resources follow the
[naming conventions](../governance/naming.md).

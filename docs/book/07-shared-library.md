# Chapter 7: The shared library

## What you'll learn

- Why the repository has one shared Python package, `dataplatform`, and the rules that keep it
  safe to install everywhere.
- What each module does and which pipelines and jobs use it.
- How the small "platform convention" modules work: settings, qualified names, audit columns,
  column naming, logging and secrets.
- Where the bigger frameworks (quality, ingestion, CDC, backfill, reconciliation) fit, before
  Chapters 8 to 10 use them.
- How the library reaches serverless pipelines, serverless jobs and classic clusters, and how to
  test and change it without breaking its callers.

## Why a shared library

Every pipeline needs to read its settings, add audit columns to bronze rows, apply data-quality
rules and log what it did. Every job that loads a database needs a watermark, and every job that
updates a table needs a `MERGE` that is safe to run twice. Written in each product, that code would
exist in many slightly different copies, each with its own bugs.

`src/dataplatform` holds it once. It is a normal Python package ([Chapter 5](05-python-and-uv.md)), unit-tested on local
Spark, built as a wheel by each bundle that uses it, and installed where the bundle's code runs.
Products import it; they never copy it.

The library follows four rules, listed in its
[README](../../src/dataplatform/README.md#rules-of-the-library):

1. **Pure functions over DataFrames and small, explicit frameworks.** Nothing runs at import time:
   no Spark session, no file or network access. The same module imports cleanly in a unit test, a
   pipeline and a job.
2. **PySpark is not a dependency**, and the only runtime dependency is PyYAML. Every dependency is
   installed on every pipeline and job that uses the wheel.
3. **No hard-coded catalogs, schemas, paths or secrets.** Callers pass settings in; a missing one
   fails early, with its name.
4. **Inside a pipeline, use the declarative feature first** (`AUTO CDC`, expectations, Auto
   Loader). The library adds platform defaults around those features, and code only for what they
   do not cover: `MERGE` in jobs, watermark extracts, backfill windows.

What does *not* belong in the library: one product's business logic. That lives in the product's
own `src/<product>_lib` package (`orders_lib` in `bundles/sales/orders`), imported through the
pipeline's `root_path`, and changes with the product. The
[shared library pattern page](../patterns/s10-shared-library.md#what-goes-where) has the full
"what goes where" table.

## The module map

```mermaid
flowchart LR
  subgraph lib["dataplatform"]
    common["common<br/>config, audit, naming,<br/>logging, secrets"]
    ing["ingestion<br/>autoloader, jdbc,<br/>rest, metadata_driven"]
    qual["quality<br/>rules, quarantine,<br/>event_log"]
    cdc["cdc.merge"]
    bf["backfill<br/>planner, log"]
    rec["reconcile.compare"]
  end
  common --> pipes["pipelines s01 to s08<br/>(src/pipelines)"]
  ing --> pipes
  qual --> pipes
  common --> jobs["job scripts<br/>(src/jobs)"]
  ing --> jobs
  cdc --> jobs
  bf --> jobs
  qual --> obs["dq_collector<br/>(platform-observability)"]
  rec --> mig["migration/reconciliation"]
  ing --> prods["generated products<br/>(jdbc, rest, metadata-driven)"]
```

| Module | What it gives you | Main callers | Chapter |
|---|---|---|---|
| `common.config` | `setting()` reads a pipeline setting or fails with its name; `qualified()` quotes Unity Catalog names | nearly every pipeline and job | this one |
| `common.audit` | `add_audit_columns()` and `record_hash()` | every bronze table | this one, 8 |
| `common.naming` | `standardize_column_names()`: snake_case from silver on | s06 | this one, 9 |
| `common.logging` | `get_logger()`, `log_event()`: one `event key=value` line, secrets masked | the scripts in `src/jobs` | this one |
| `common.secrets` | `get_secret(scope, key)` from the Key Vault-backed scope | s03, the JDBC extract | this one, 12 |
| `ingestion.autoloader` | `read_stream()` with format defaults, `landing_path()`, `file_event_options()` | s01, s05, metadata-driven | 8 |
| `ingestion.jdbc` | watermark windows, pushed-down queries, `extract_increment()`, watermark stores | `src/jobs/jdbc_incremental_extract.py` | 8 |
| `ingestion.rest` | `RestClient` (retries, rate limits), pagination strategies, a `rest_api` Python data source | s03 | 8 |
| `ingestion.metadata_driven` | `load_sources()` from YAML, `register()` bronze and silver per definition | s08 | 8 |
| `quality.rules`, `quality.quarantine` | YAML rule sets applied as expectations; `split()` into kept and quarantined rows | s06, s08 | 10 |
| `quality.event_log` | `expectation_results()` from a pipeline event log | `dq_collector` | 10, 14 |
| `cdc.merge` | `latest_per_key()` and `merge_upsert()`: a re-runnable Delta `MERGE` | `merge_upsert` job (s05) | 9 |
| `backfill` | half-open date windows, a completion log to resume | `backfill_driver` job (s09) | 10 |
| `reconcile.compare` | counts, aggregates, rows and column hashes, cheapest first | `migration/reconciliation` | 10, 11 |

Each module's docstring explains its pattern, its limits and the alternative. Reading the
docstring of a module before you use it is the fastest way to learn it.

## The platform conventions

The `common` modules are small, and they set the conventions every other part of the repository
relies on.

### Settings: `setting` and `qualified`

```python
def setting(spark: _SparkWithConf, key: str, default: str | None = None) -> str:
    """Value of a pipeline configuration key, or `default`; a missing or blank required key fails.

    Failing at import time (when the pipeline graph is built) with the key's name is far easier to
    act on than a NULL path or an `AnalysisException` deep inside a query.
    """
    value = spark.conf.get(key, None)
    if value is None or not str(value).strip():
        if default is not None:
            return default
        raise MissingSettingError(
            f"setting {key!r} is missing: add it to the pipeline `configuration` (or the job parameters) in the bundle"
        )
    return str(value)
```

- A pipeline receives its settings through the `configuration` block of its pipeline resource (in
  `bundles/sales/orders/resources/orders.pipeline.yml`: `key_column`, `gold_schema` and others) and
  reads them with `spark.conf.get`. `setting` adds one thing: a missing or blank value fails at
  once, while the pipeline graph is being built, with the key's name and where to add it. Without
  it, the failure would be a `NULL` path or an `AnalysisException` deep inside a query.
  `_SparkWithConf` is a `Protocol` (any object with a `conf`), so tests can pass a stand-in.
- `qualified("prod_sales", "silver", "orders")` returns `prod_sales.silver.orders`, back-quoting
  only the parts that need it (a dash, a space). Every table name the library builds for SQL goes
  through it.

### Audit columns: `add_audit_columns`

Every bronze row written through the library carries the same six columns, so any table can answer
"where did this row come from, and when?". Two kinds of bronze table do without them: the s02
federated materialized view adds only `_ingested_at` and `_source_system` in SQL, and the tables a
Lakeflow Connect ingestion pipeline writes do not get them, because the connector declares those
tables.

| Column | Meaning |
|---|---|
| `_ingested_at` | when the platform loaded the row (not when the source changed it) |
| `_source_system` | source system code (`crm`, `erp`, ...) |
| `_source_file` | the landing file of the row, for file sources |
| `_source_file_modified_at` | that file's modification time; orders late files in CDC |
| `_load_id` | the job run that wrote the row (pipeline rows trace back through the event log) |
| `_record_hash` | SHA-256 of the business columns: change detection, deduplication, reconciliation |

```python
    return base.withColumns(
        {
            "_ingested_at": F.current_timestamp(),
            "_source_system": F.lit(source_system),
            "_source_file": source_file,
            "_source_file_modified_at": modified_at,
            "_load_id": F.lit(load_id).cast("string"),
            "_record_hash": record_hash(base, hash_exclude),
        }
    )
```

- `base` is the input without any audit columns it already had, so applying the helper twice is
  harmless.
- `from_files=True` sets `source_file` and `modified_at` from Auto Loader's `_metadata` column
  (`_metadata.file_path` and its modification time), which only file sources have; otherwise both
  are typed `NULL`s.
- `record_hash` hashes the business columns **in name order**, with a separator and a NULL marker
  that cannot appear in normal text, so `("a", "bc")` and `("ab", "c")`, or `NULL` and `""`, never
  give the same hash, and reordering the source's columns does not change it.

### Column names, logs and secrets

- **`standardize_column_names`** renames `OrderID` to `order_id` and `Order Date` to `order_date`,
  and fails if two columns end up with the same name. Bronze keeps the source's names (it is the
  record of what arrived); the rename happens on the way to silver.
- **`log_event(logger, "merge_done", target=target)`** writes one line in a fixed shape,
  `merge_done target=prod_sales.silver.orders`, which people can search under pressure and Log
  Analytics can parse. The value of any field whose name looks like a credential is written as
  `***`.
- **`get_secret(scope, key)`** reads from the environment's Key Vault-backed secret scope. The
  scope has the same name in every environment, and each environment's scope points at its own
  Key Vault, so code passes only the scope and the key. Unity Catalog connections and service
  credentials need no secret in code at all and come first ([Chapter 12](12-governance-security.md)).

!!! warning "Pitfall"
    The masking in `log_event` is deliberately broad: it masks any field whose name contains
    `password`, `secret`, `token`, `key` or `credential`. A field called `key_column` or `keys` is
    therefore written as `***` too. Give such fields another name (`columns=...`) when you need
    their values in the log.

## The frameworks, in brief

The rest of the library is a set of small frameworks that the next chapters use in context:

- **Ingestion** ([Chapter 8](08-ingestion.md)): Auto Loader defaults per file format; JDBC extracts with a watermark
  and an overlap, pushed down to the source; a REST client and a `rest_api` Python data source that
  a pipeline can read as a batch or a stream; and the metadata-driven generator, which turns YAML
  files in `src/config/sources` into one bronze and one silver dataset each.
- **Quality** ([Chapter 10](10-quality-backfill-reconciliation.md)): rule sets in YAML (`src/config/quality/*.yml`), each rule a SQL
  constraint with an action of `warn`, `drop` or `fail`, applied as pipeline expectations by
  `rules.apply` or `streaming_table_expectations`, and the `split` that writes rejected rows to a
  quarantine table with the reasons.
- **CDC** ([Chapter 9](09-transformation.md)): `merge_upsert` for jobs outside pipelines. It keeps one row per key and
  only overwrites a row with a strictly newer version, so a retried or replayed batch changes
  nothing.
- **Backfill and reconciliation** ([Chapter 10](10-quality-backfill-reconciliation.md)): half-open date windows that a `for_each` task
  processes one by one and a log that lets a failed backfill resume; and comparisons that prove two
  datasets agree, from row counts to row-by-row hashes.

A short example of how a pipeline file uses two of them, from the library's README:

```python
from dataplatform.common.config import setting
from dataplatform.quality.rules import load_rule_set, streaming_table_expectations

ORDERS = load_rule_set(f"{setting(spark, 'config_root').rstrip('/')}/quality/orders.yml")
dp.create_streaming_table(name="order_lines", cluster_by_auto=True, **streaming_table_expectations(ORDERS))
```

- `setting(spark, 'config_root')` finds the folder the bundle uploaded the YAML files to; the path
  differs per environment, the code does not.
- `streaming_table_expectations(ORDERS)` turns the rule set into the keyword arguments
  `expect_all`, `expect_all_or_drop` and `expect_all_or_fail` that `create_streaming_table` takes.

## How the library reaches Databricks

A bundle that uses the library declares it as an artifact ([Chapter 5](05-python-and-uv.md)) and installs the wheel the
build writes to `src/dataplatform/dist/`. How it installs depends on where the code runs:

| Runs on | Declared as | Example |
|---|---|---|
| serverless pipeline | `environment.dependencies` ([PREVIEW] pipeline environments) | `bundles/reference/resources/s06_silver.pipeline.yml` |
| serverless job task | `environments[].spec.dependencies` | `bundles/reference/resources/s09_backfill.job.yml` |
| classic job cluster | task `libraries: [{whl: ...}]` | `bundles/reference-sources/resources/s02_jdbc_extract.job.yml` |

```yaml
# bundles/reference/resources/s06_silver.pipeline.yml
environment:
  dependencies:
    - ../../../src/dataplatform/dist/*.whl
```

- The path is relative to the resource file. On deploy, the CLI replaces it with the location of
  the uploaded wheel.
- Pipeline environments are in preview; the
  [feature status register](../reference/feature-status.md) records which files use them and when
  the status was last checked. Products generated with the `rest` or `metadata-driven` pattern use
  them in prod too, so confirm the row before such a product's first production deployment.

There is **one library version per commit**. The version in `pyproject.toml` stays at `0.1.0`;
each bundle builds the library from the commit it deploys, so there is no package feed to publish
to or pin against. In dev, `artifacts_dynamic_version` stamps each build with a unique version so
the new wheel is really reinstalled.

## Testing the library

| What | How | Where |
|---|---|---|
| a function over DataFrames | local Spark (Java 17 or 21), small DataFrames built in the test | `tests/unit/test_<module>.py` |
| a rule set | each rule against rows that must pass and rows that must fail | `tests/data_quality` |
| a pipeline file | imported with a fake `pyspark.pipelines` that records every dataset, flow, expectation and setting it declares | `tests/fake_dp.py` |
| SQL that needs Delta (`MERGE`, `CLUSTER BY AUTO`) | a session wrapper that records the SQL and its parameters instead of running it | `tests/recording_session.py` |
| the same SQL, executed for real (**built, not yet run**: they need Linux and CI has not run) | local Delta Lake, `bash ci/scripts/test.sh delta` ([Chapter 5](05-python-and-uv.md)) | tests marked `delta` |
| the build itself | every bundle's build command, run in a copy of the workspace | `tests/contract/test_artifacts.py` |

The fake `pyspark.pipelines` module (`tests/fake_dp.py`) is worth knowing: a pipeline file only
*declares* datasets, so importing it with the fake in place records the whole graph without a
workspace. `tests/contract/test_pipeline_graphs.py` does this for every pipeline of the reference
bundles and compares the graph with the bundle's pipeline configuration: a setting the code reads
but the bundle never sets, or one the bundle sets but no code reads, fails the test instead of the
first deployment.

## Changing the library

A change to `src/dataplatform` reaches every caller on its next deploy, so:

- **Keep functions backwards compatible**, or change every caller in the same pull request. Find
  them with `grep -rn "from dataplatform" src bundles templates migration`.
- **CI deploys all callers.** `src/dataplatform/**` is in the trigger paths of every bundle that
  builds the library (`ci/bundle-paths.yml`; generated products add it from their
  `ci-paths.snippet`), so CI validates and deploys each of them.
- **The platform team reviews it.** `/src/dataplatform/` has its own entry in
  `.github/CODEOWNERS`.
- **Add a dependency rarely.** It is installed on every job and pipeline that uses the wheel; see
  [Chapter 5](05-python-and-uv.md) for `uv add --package dataplatform`.

!!! warning "Pitfall"
    Never create a Spark session or run Spark code at module level in the library, for example
    `spark = SparkSession.builder.getOrCreate()` at the top of a file. Importing the module would
    then start Spark as a side effect, before a unit test's fixture has configured its session, and
    would hide which session a function uses. Take the session as a parameter, as
    `setting(spark, ...)` and `merge_upsert(spark, ...)` do. Importing PySpark modules such as
    `pyspark.sql.functions` at the top is fine, as every library module does: nothing runs until a
    function is called.

## Key takeaways

- `src/dataplatform` is the platform's shared Python package: conventions (`common`) and small
  frameworks (ingestion, quality, CDC, backfill, reconciliation), each documented in its docstring.
- Its rules: pure functions, nothing at import time, no PySpark dependency, only PyYAML at run
  time, no hard-coded names or secrets, declarative pipeline features first.
- `setting`, `qualified`, `add_audit_columns`, `standardize_column_names`, `log_event` and
  `get_secret` define how every pipeline reads settings, names tables, audits rows, names columns,
  logs and reads secrets.
- Bundles build the wheel from the commit they deploy and install it through pipeline
  environments, job environments or cluster libraries.
- Test functions on local Spark, pipeline files with `tests/fake_dp.py`, Delta SQL with the
  recording session and the `delta` tests; keep changes backwards compatible.
- Next, [Chapter 8](08-ingestion.md) follows data into bronze with the ingestion patterns.

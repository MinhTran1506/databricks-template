# Add a table

Use this guide to add a table to an existing data product: a bronze table for another feed, a
silver table that cleans or merges it, or a gold table that reports on it. In this template a
product's tables are datasets of its Lakeflow Spark Declarative Pipeline: the business logic is a
pure DataFrame function in the product's library, the pipeline file only declares the table, and
the expectations travel with the declaration. The table types are compared in the
[dataset types decision guide](../decisions/dataset-types.md).

A table outside a pipeline, rebuilt by a job for date ranges, is a backfill target instead:
[Run a backfill](run-backfill.md). A metadata-driven product adds a source definition, not code
(step 6).

## Prerequisites

- The product exists, generated from the template (`bundles/<domain>/<product>`; the example is
  [bundles/sales/orders](../../bundles/sales/orders/README.md)). Do not add tables to
  `bundles/sales/orders` itself: it must equal a fresh generation of the template, which
  `tests/bundles/test_template.py` checks.
- A bronze table for a new source system needs the schema `bronze_<source>` from layer 30:
  [Add a source](add-source.md) first.
- Java 17 or 21 for the unit tests on local Spark, and a dev profile.

## Steps

1. **Choose the dataset type.**

    | Table | Dataset | Declared with |
    |---|---|---|
    | bronze, append-only from files or a stream | streaming table | `@dp.table` returning a streaming read |
    | silver, latest version per key (SCD 1) or history (SCD 2) | streaming table fed by an AUTO CDC flow | `dp.create_streaming_table` + `dp.create_auto_cdc_flow` |
    | silver or gold, joins and aggregates of other tables | materialized view | `@dp.materialized_view` |
    | an intermediate step nobody queries | temporary view | `@dp.temporary_view` |

    The example product has one of each: [bronze.py](../../bundles/sales/orders/src/pipeline/transformations/bronze.py),
    [silver.py](../../bundles/sales/orders/src/pipeline/transformations/silver.py) and
    [gold.py](../../bundles/sales/orders/src/pipeline/transformations/gold.py).

1. **Write the logic as a pure function** in `src/<product>_lib/transformations.py`: DataFrame in,
   DataFrame out, no I/O, no `spark.conf`, no pipeline decorators (see
   [transformations.py](../../bundles/sales/orders/src/orders_lib/transformations.py) of the
   example).

    ```python
    def orders_by_customer(df: DataFrame, key_column: str) -> DataFrame:
        """Orders and distinct keys per customer (gold)."""
        return df.groupBy("customer_id").agg(
            F.count(F.lit(1)).alias("records"), F.countDistinct(key_column).alias("distinct_keys")
        )
    ```

1. **Test it** in `tests/test_transformations.py` (or a new `tests/test_<name>.py`) with the
   `spark` fixture of `tests/conftest.py`, as
   [test_transformations.py](../../bundles/sales/orders/tests/test_transformations.py) does. Run
   the tests from the product folder:

    ```bash
    cd bundles/<domain>/<product>
    uv run --group dev pytest
    ```

1. **Declare the table** in `src/pipeline/transformations/`, in the file of its layer or a new
   file: the pipeline's `libraries` glob (`../src/pipeline/transformations/**` in
   `resources/<product>.pipeline.yml`) picks up every file there.

    ```python
    from pyspark import pipelines as dp

    from orders_lib.transformations import orders_by_customer

    GOLD_SCHEMA = spark.conf.get("gold_schema")  # noqa: F821
    KEY_COLUMN = spark.conf.get("key_column")  # noqa: F821


    @dp.materialized_view(
        name=f"{GOLD_SCHEMA}.orders_by_customer",
        comment="orders records and distinct order_id values per customer (gold).",
    )
    def gold_by_customer():
        return orders_by_customer(spark.read.table("orders"), KEY_COLUMN)  # noqa: F821
    ```

    - An unqualified name lands in the pipeline's default schema (`schema: ${var.silver_schema}`);
      bronze and gold names are qualified with the schema the pipeline `configuration` passes
      (`bronze_schema`, `gold_schema`). In dev these are your personal schemas
      (`dev_<user>_<product>_gold`), in test and prod the shared ones.
    - A new setting goes into `configuration` in `resources/<product>.pipeline.yml` and is read
      with `spark.conf.get(...)`: one definition for every environment.
    - A bronze table of another source needs its own schema variable in `databricks.yml`
      (`bronze_<source>` as default) and a personal dev schema next to `dev_bronze` under
      `targets.dev.resources.schemas`, pointed at by `targets.dev.variables`
      ([personal dev schemas](../../bundles/README.md#personal-dev-schemas)), and its landing path
      (`${var.landing_root}/<source>/<product>`).
    - Streaming tables and AUTO CDC targets set `cluster_by_auto=True`, as silver.py does
      ([table layout](../decisions/table-layout.md)).

1. **Add the expectations.** Recommended: declare them with the table, so a bad row is dropped,
   counted or stops the update where it enters.

    - Inline, for products without the shared library (`autoloader`, `lakeflow-connect`, `none`):
      `@dp.expect_or_drop("has_key", "customer_id IS NOT NULL")` below the dataset decorator, or
      `expect_all_or_drop={...}` on `dp.create_streaming_table`, as silver.py does.
    - A rule set in YAML, for products that install the shared library (`jdbc`, `rest`,
      `metadata-driven`): the metadata-driven template writes `config/quality/<product>.yml`.
      Rules have a `name`, a `constraint`, an `action` (`warn`, `drop` or `fail`) and a
      `description` ([rule_set.schema.json](../../src/config/schemas/rule_set.schema.json),
      example [orders.yml](../../src/config/quality/orders.yml)). In code,
      `rules.apply(dp, rule_set)` goes below a `@dp.table` or `@dp.materialized_view` decorator,
      and `**streaming_table_expectations(rule_set)` into `dp.create_streaming_table`
      ([rules.py](../../src/dataplatform/src/dataplatform/quality/rules.py); s06 shows both and
      the quarantine of dropped rows: [s06](../../src/pipelines/s06_silver/README.md)).
    - A rule set under `src/config/quality/` (the reference pipelines) also needs its sample rows
      in `CASES` of `tests/data_quality/test_rule_sets.py`: a rule that stops catching a known bad
      row then fails a test.

1. **Metadata-driven product: add a definition instead.** One YAML file per feed in
   `config/sources/` declares bronze and silver; the fields are listed in
   [Add a source](add-source.md) and [source.schema.json](../../src/config/schemas/source.schema.json).
   Gold tables are code in `src/pipeline/transformations/gold.py`, as above.

1. **Validate, deploy to dev and run the pipeline.**

    ```bash
    uv run just validate bundles/<domain>/<product>
    uv run just deploy bundles/<domain>/<product> <your-profile>
    cd bundles/<domain>/<product>
    databricks bundle run <pipeline_key> --validate-only --profile <your-profile>
    databricks bundle run <pipeline_key> --profile <your-profile>
    ```

    `<pipeline_key>` is the key under `resources.pipelines` (`orders_pipeline` in the example).
    Open a pull request; after the merge CI deploys to test, then to prod after approval.

## Verify

- `uv run --group dev pytest` passes in the product folder, including the new test.
- `uv run just validate bundles/<domain>/<product>` passes for dev; add `test` and `prod` as the
  second argument to check the other targets.
- The `--validate-only` update finishes without errors: the new dataset is part of the graph and
  its inputs resolve.
- After the run the table is in your personal schema, with rows:

    ```sql
    SELECT count(*) FROM dev_<domain>.dev_<user>_<product>_gold.orders_by_customer;
    ```

    `databricks bundle plan --profile <your-profile>` shows the resolved names of your personal
    schemas. The expectation results are in the pipeline's event log, the table
    `<product>_pipeline_event_log` in the ops schema.

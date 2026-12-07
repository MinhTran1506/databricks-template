# Databricks notebook source
# MAGIC %md
# MAGIC # Migration reconciliation report
# MAGIC
# MAGIC The latest reconciliation result of every migrated table: the view `v_reconciliation_latest`
# MAGIC that the wave jobs of the `reconciliation` bundle refresh after each run (one job per wave,
# MAGIC `migration/reconciliation`). Set the widgets to the environment's platform catalog and the
# MAGIC reconciliation schema (in dev, your personal schema `dev_<you>_reconciliation`), then run all.
# MAGIC
# MAGIC 1. Tables: one row per table, failing tables first, with the checks that failed.
# MAGIC 2. Differences: the sampled keys, groups or columns of every failed check.
# MAGIC
# MAGIC How to read and act on them: `docs/migration/reconciliation.md`.

# COMMAND ----------

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

VIEW = "v_reconciliation_latest"
# A sample is a JSON array of objects: keys and _status (rows, aggregates), column (column_hashes),
# source and target (counts) or error. A map of text fits all of them.
SAMPLE_TYPE = "array<map<string,string>>"


def table_status(latest: DataFrame) -> DataFrame:
    """One row per wave and table: passed, the failed checks, the run; failing tables first."""
    failed = F.when(~F.col("passed"), F.col("check_name"))
    return (
        latest.groupBy("wave", "table_name", "source", "target", "run_id", "checked_at")
        .agg(F.bool_and("passed").alias("passed"), F.sort_array(F.collect_list(failed)).alias("failed_checks"))
        .orderBy("passed", "wave", "table_name")
    )


def differences(latest: DataFrame) -> DataFrame:
    """One row per sampled difference of a failed check, in the order the check reported them."""
    failing = latest.where(~F.col("passed"))
    exploded = failing.select(
        "wave",
        "table_name",
        "check_name",
        F.posexplode(F.from_json("sample", SAMPLE_TYPE)).alias("position", "difference"),
    )
    return exploded.orderBy("wave", "table_name", "check_name", "position").drop("position")


def _view_name(catalog: str, schema: str) -> str:
    if not catalog.strip() or not schema.strip():
        raise ValueError("set the catalog and schema widgets (the platform catalog and its reconciliation schema)")
    return ".".join("`" + part.replace("`", "``") + "`" for part in (catalog, schema, VIEW))


# COMMAND ----------

# Runs in the notebook (where __name__ is "__main__"), not when the tests import the functions above.
if __name__ == "__main__":
    from databricks.sdk.runtime import dbutils, display, spark

    dbutils.widgets.text("catalog", "", "Platform catalog (<env>_platform)")
    dbutils.widgets.text("schema", "reconciliation", "Reconciliation schema")
    dbutils.widgets.text("wave", "", "Wave (empty: all)")
    latest = spark.table(_view_name(dbutils.widgets.get("catalog"), dbutils.widgets.get("schema")))
    wave = dbutils.widgets.get("wave").strip()
    if wave:
        latest = latest.where(F.col("wave") == wave)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Tables

# COMMAND ----------

if __name__ == "__main__":
    display(table_status(latest))

# COMMAND ----------

# MAGIC %md
# MAGIC ## Differences of the failed checks
# MAGIC
# MAGIC `_status`: `only_in_source` (the migrated table lacks the row or group), `only_in_target`
# MAGIC (an extra row or group), `mismatched` (same key, different values). `column` names a column
# MAGIC whose checksum differs; `error` is why a table could not be checked.

# COMMAND ----------

if __name__ == "__main__":
    display(differences(latest))

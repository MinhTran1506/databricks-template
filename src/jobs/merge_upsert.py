"""Scenario 5b: the customer change feed MERGEd into a job-owned table (imperative CDC).

The declarative way is s05 (AUTO CDC in a pipeline). This job shows the imperative alternative for
targets a pipeline cannot own: a table other jobs also write, a table that must keep its name and
history while the platform migrates from ADF/Synapse, or logic MERGE expresses and AUTO CDC does
not. Auto Loader reads new change files (trigger availableNow: process what has landed, then stop),
and every micro-batch is applied with the idempotent MERGE of `dataplatform.cdc`:

- one row per customer per batch (the newest change), so MERGE never matches a row twice;
- a target row is only replaced by a strictly newer change. Changes are ordered by
  `_change_order = struct(changed_at, change_seq)`, one comparable value, so two changes with the
  same timestamp are ordered even when they arrive in different batches;
- `op = 'D'` deletes the customer. A hard delete keeps no tombstone: if an older change could
  arrive after the delete, soft-delete instead (see dataplatform.cdc.merge).

Re-running is safe: the checkpoint records which files were processed, and re-applying a batch
changes nothing. The checkpoint lives in a managed volume of the ops schema, which the job creates
(the run identity has CREATE_VOLUME; the deploying identity does not need it).
"""

from __future__ import annotations

import argparse
from typing import Any

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from dataplatform.cdc.merge import merge_upsert
from dataplatform.common.audit import add_audit_columns
from dataplatform.common.config import qualified
from dataplatform.common.logging import get_logger, log_event
from dataplatform.ingestion.autoloader import read_stream

_LOG = get_logger("merge_upsert")
TARGET_TABLE = "s05_customers_merged"
SCHEMA_HINTS = (
    "customer_id STRING, customer_name STRING, segment STRING, country_code STRING, "
    "credit_limit DECIMAL(12,2), op STRING, changed_at TIMESTAMP, change_seq INT"
)


def changes_to_apply(batch: DataFrame) -> DataFrame:
    """Changes that can be applied (key and change time present), with their order as one column."""
    keyed = batch.where(F.col("customer_id").isNotNull() & F.col("changed_at").isNotNull())
    return keyed.withColumn("_change_order", F.struct("changed_at", "change_seq"))


def apply_changes(spark: Any, batch: DataFrame, target: str) -> None:
    """MERGE one micro-batch of changes into `target` (created on first use)."""
    merge_upsert(
        spark,
        changes_to_apply(batch),
        target,
        keys=["customer_id"],
        sequence_by="_change_order",
        delete_condition="s.op = 'D'",
        # The change type drives the delete; rescued values stay in the landing files.
        except_columns=["op", "_rescued_data"],
        create_target=True,
    )


def ensure_checkpoint_volume(spark: Any, catalog: str, schema: str, volume: str) -> str:
    """Create the managed checkpoint volume if needed and return its path."""
    spark.sql(
        f"CREATE VOLUME IF NOT EXISTS {qualified(catalog, schema, volume)} "
        "COMMENT 'Streaming checkpoints and Auto Loader schemas of the reference jobs.'"
    )
    return f"/Volumes/{catalog}/{schema}/{volume}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--silver-schema", required=True, help="schema of the target table")
    parser.add_argument("--ops-schema", required=True, help="schema of the checkpoint volume")
    parser.add_argument("--landing-root", required=True, help="files landing folder (s05/customer_changes below it)")
    parser.add_argument("--checkpoint-volume", required=True, help="managed volume for checkpoints")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.getOrCreate()
    target = qualified(args.catalog, args.silver_schema, TARGET_TABLE)
    state = f"{ensure_checkpoint_volume(spark, args.catalog, args.ops_schema, args.checkpoint_volume)}/s05_merge"

    changes = read_stream(
        spark,
        f"{args.landing_root.rstrip('/')}/s05/customer_changes",
        "json",
        schema_hints=SCHEMA_HINTS,
        schema_evolution_mode="rescue",
        schema_location=f"{state}/schema",
    )
    query = (
        add_audit_columns(changes, "erp", from_files=True)
        .writeStream.foreachBatch(lambda batch, _batch_id: apply_changes(batch.sparkSession, batch, target))
        .option("checkpointLocation", f"{state}/checkpoint")
        .trigger(availableNow=True)
        .start()
    )
    query.awaitTermination()
    log_event(_LOG, "merge_done", target=target)


if __name__ == "__main__":
    main()

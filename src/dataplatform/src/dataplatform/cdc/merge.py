"""Idempotent upserts with Delta MERGE, for jobs outside Lakeflow pipelines.

Inside a pipeline use AUTO CDC (`dp.create_auto_cdc_flow`): it orders changes, handles deletes and
SCD type 2, and keeps state for you. MERGE is for the cases AUTO CDC does not cover: a job that
lands a JDBC extract into an existing table, a backfill that rewrites a slice, a target that other
writers also touch.

Two rules make the merge safe to re-run (after a retry, a replayed file, an overlapping window):
1. one source row per key: `latest_per_key` keeps the newest version, so MERGE never sees two
   matches for one target row (which it rejects);
2. a sequence guard: a target row is only overwritten by a strictly newer version, so applying
   the same batch twice, or an older batch after a newer one, changes nothing.

One limit: a hard delete leaves no row behind, so the guard has nothing to compare with. If an
older batch can be replayed after a newer delete (out-of-order files), it re-inserts the key.
Where that can happen, soft-delete instead (no `delete_condition`; keep an `is_deleted` column and
filter it in consumers), or use AUTO CDC, which keeps tombstones for exactly this reason.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from dataplatform.common.config import qualified


def latest_per_key(df: DataFrame, keys: Sequence[str], sequence_by: Sequence[str] | str) -> DataFrame:
    """The newest row per key, ordered by `sequence_by` (several columns = tie-breakers)."""
    order = [sequence_by] if isinstance(sequence_by, str) else list(sequence_by)
    if not keys or not order:
        raise ValueError("keys and sequence_by must not be empty")
    window = Window.partitionBy(*keys).orderBy(*[F.col(c).desc_nulls_last() for c in order])
    return df.withColumn("_rank", F.row_number().over(window)).where("_rank = 1").drop("_rank")


def build_merge_sql(
    target: str,
    source_view: str,
    keys: Sequence[str],
    columns: Sequence[str],
    sequence_by: str,
    *,
    delete_condition: str | None = None,
    schema_evolution: bool = False,
) -> str:
    """MERGE statement: insert new keys, update keys with a newer `sequence_by`, optionally delete.

    `target` is a (qualified) table name as written; `columns` are all columns to write (keys and
    sequence included). `delete_condition` is a SQL predicate on the source alias `s` marking
    deletes (e.g. `s._change_type = 'delete'`): matched rows are deleted, unmatched ones skipped.
    A row for which the predicate is NULL (a NULL change type) counts as an upsert: without the
    `coalesce`, `NOT (NULL)` would leave it out of every clause and drop the change silently.
    `schema_evolution` adds `WITH SCHEMA EVOLUTION`: new source columns are added to the target.
    """
    if not keys or not columns:
        raise ValueError("keys and columns must not be empty")
    missing = [c for c in [*keys, sequence_by] if c not in columns]
    if missing:
        raise ValueError(f"columns must include the keys and the sequence column; missing {missing}")
    q = {c: qualified(c) for c in columns}
    seq = q[sequence_by]
    # Plain equality: merge_upsert drops NULL keys (in pipelines, rule sets drop them earlier).
    on = " AND ".join(f"t.{q[k]} = s.{q[k]}" for k in keys)
    newer = f"(t.{seq} IS NULL OR s.{seq} > t.{seq})"
    updates = ", ".join(f"t.{q[c]} = s.{q[c]}" for c in columns if c not in keys)
    insert_columns = ", ".join(q[c] for c in columns)
    insert_values = ", ".join(f"s.{q[c]}" for c in columns)

    clauses = []
    not_deleted = ""
    if delete_condition:
        is_delete = f"coalesce(({delete_condition}), false)"
        clauses.append(f"WHEN MATCHED AND {newer} AND {is_delete} THEN DELETE")
        not_deleted = f" AND NOT {is_delete}"
    if updates:
        clauses.append(f"WHEN MATCHED AND {newer}{not_deleted} THEN UPDATE SET {updates}")
    clauses.append(f"WHEN NOT MATCHED{not_deleted} THEN INSERT ({insert_columns}) VALUES ({insert_values})")
    evolution = " WITH SCHEMA EVOLUTION" if schema_evolution else ""
    return f"MERGE{evolution} INTO {target} AS t\nUSING {source_view} AS s\nON {on}\n" + "\n".join(clauses)


def merge_upsert(
    spark: SparkSession,
    df: DataFrame,
    target: str,
    keys: Sequence[str],
    sequence_by: str,
    *,
    delete_condition: str | None = None,
    except_columns: Sequence[str] = (),
    schema_evolution: bool = False,
    create_target: bool = False,
) -> None:
    """Deduplicate `df` to one row per key and MERGE it into the Delta table `target`.

    Rows with a NULL key are skipped: they never match the row an earlier run inserted, so every
    re-run would insert them again. Quarantine them first if they must be kept.

    `sequence_by` is one column. When the source orders changes by several (a change time, then a
    sequence number for ties), combine them into one struct column first, as src/jobs/merge_upsert.py
    does with `_change_order`: the deduplication and the MERGE's sequence guard must compare the same
    order, or a later change that ties on the first column is ignored in the next batch.

    `except_columns` are read by the merge (typically the change type in `delete_condition`) but not
    written to the target, like `except_column_list` of AUTO CDC. `create_target` first creates a
    missing target as an empty managed table with the written columns and automatic liquid
    clustering, so a job needs no separate DDL step that could drift from the data.
    """
    with_keys = df.where(" AND ".join(f"{qualified(k)} IS NOT NULL" for k in keys)) if keys else df
    latest = latest_per_key(with_keys, keys, sequence_by)
    written = [c for c in latest.columns if c not in set(except_columns)]
    view = f"_merge_source_{uuid.uuid4().hex[:12]}"  # unique: parallel tasks may share the session
    statement = build_merge_sql(  # built first: invalid arguments fail before the view exists
        target,
        view,
        keys,
        written,
        sequence_by,
        delete_condition=delete_condition,
        schema_evolution=schema_evolution,
    )
    latest.createOrReplaceTempView(view)
    try:
        if create_target:
            columns = ", ".join(qualified(c) for c in written)
            spark.sql(
                f"CREATE TABLE IF NOT EXISTS {target} CLUSTER BY AUTO AS SELECT {columns} FROM {view} WHERE false"
            )
        spark.sql(statement)
    finally:
        spark.catalog.dropTempView(view)

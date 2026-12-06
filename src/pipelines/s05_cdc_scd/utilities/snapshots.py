"""Replay daily full snapshots (`<root>/snapshot_date=YYYY-MM-DD/`) into AUTO CDC FROM SNAPSHOT.

The master-data system exports its whole product list once a day. AUTO CDC FROM SNAPSHOT diffs
each snapshot with the previous one by key: new keys are inserts, missing keys are deletes (the
row's history is closed), changed values are updates. The flow calls the pipeline's function with
the last version it processed and applies the snapshots it returns one at a time, oldest first,
until the function returns None; so a pipeline that was paused for a week catches up in one update.

Versions are `yyyymmdd` integers: comparable, readable in the event log, and derived from the folder
name alone, so a re-exported snapshot of an old day is never applied twice.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Any

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from dataplatform.common.audit import add_audit_columns

PARTITION = "snapshot_date"


def version_of(day: dt.date) -> int:
    return day.year * 10_000 + day.month * 100 + day.day


def next_snapshot(available: Iterable[dt.date], latest_version: int | None) -> dt.date | None:
    """The oldest snapshot newer than `latest_version` (None on the first run), or None when caught up."""
    newer = [day for day in available if latest_version is None or version_of(day) > latest_version]
    return min(newer, default=None)


def available_snapshots(spark: Any, root: str) -> list[dt.date]:
    """Snapshot days present under `root`, oldest first.

    Lists the files under `root` and reads their partition column, one small scan per call: fine for
    years of daily snapshots; with many thousands of files keep a manifest instead. Fails with
    Spark's PATH_NOT_FOUND when `root` does not exist yet: run the seed job, or land the first export,
    before the first pipeline update.
    """
    days = spark.read.parquet(root).select(F.col(PARTITION).cast("date").alias("day")).distinct().collect()
    return sorted(row.day for row in days)


def read_snapshot(spark: Any, root: str, day: dt.date) -> DataFrame:
    """One day's snapshot with audit columns; the partition value is the version, not a product column.

    Reading the partition folder directly (no basePath) leaves `snapshot_date` out of the schema.
    """
    snapshot = spark.read.parquet(f"{root.rstrip('/')}/{PARTITION}={day.isoformat()}")
    return add_audit_columns(snapshot, "mdm", from_files=True)

"""Incremental JDBC extraction into a bronze Delta table, with the watermark kept in a control table.

Run order makes the extract at-least-once: rows are appended first, the watermark moves after. If a
run dies in between, the next run reads the same window again; silver deduplicates on the business
key. Credentials come from the secret scope (or use a Unity Catalog connection with Lakehouse
Federation / Lakeflow Connect instead, which need no credentials in code).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from dataplatform.common.audit import add_audit_columns
from dataplatform.common.logging import get_logger, log_event
from dataplatform.ingestion.jdbc.watermark import (
    Kind,
    WatermarkWindow,
    build_query,
    max_query,
    next_window,
    partition_options,
)

_LOG = get_logger(__name__)


class WatermarkStore(Protocol):
    def get(self, source_key: str) -> str | None: ...
    def set(self, source_key: str, high: str) -> None: ...


@dataclass
class DeltaWatermarkStore:
    """Watermarks in a Delta table, one row per source: `<catalog>.ops.jdbc_watermarks` for JDBC
    extracts; other incremental readers (src/jobs/dq_collector.py) use their own table and comment."""

    spark: SparkSession
    table: str
    comment: str = "High marks of incremental JDBC extracts (dataplatform.ingestion.jdbc)"

    def _ensure(self) -> None:
        # A COMMENT clause takes a string literal, not a parameter: the code's own constant, escaped.
        self.spark.sql(
            f"CREATE TABLE IF NOT EXISTS {self.table} "
            "(source_key STRING NOT NULL, high_mark STRING NOT NULL, updated_at TIMESTAMP NOT NULL) "
            f"CLUSTER BY AUTO COMMENT '{_text(self.comment)}'"
        )

    def get(self, source_key: str) -> str | None:
        self._ensure()
        rows = self.spark.table(self.table).where(F.col("source_key") == F.lit(source_key)).collect()
        return rows[0]["high_mark"] if rows else None

    def set(self, source_key: str, high: str) -> None:
        self._ensure()
        # Values as named parameters (`args`), never formatted into the statement.
        self.spark.sql(
            f"MERGE INTO {self.table} AS t "
            "USING (SELECT :source_key AS source_key, :high_mark AS high_mark) AS s "
            "ON t.source_key = s.source_key "
            "WHEN MATCHED THEN UPDATE SET high_mark = s.high_mark, updated_at = current_timestamp() "
            "WHEN NOT MATCHED THEN INSERT (source_key, high_mark, updated_at) "
            "VALUES (s.source_key, s.high_mark, current_timestamp())",
            args={"source_key": source_key, "high_mark": high},
        )


@dataclass
class MemoryWatermarkStore:
    """In-memory store for tests and dry runs."""

    marks: dict[str, str] = field(default_factory=dict)

    def get(self, source_key: str) -> str | None:
        return self.marks.get(source_key)

    def set(self, source_key: str, high: str) -> None:
        self.marks[source_key] = high


def _text(value: str) -> str:
    """Escape text placed inside a single-quoted SQL literal where no parameter is allowed (COMMENT)."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


@dataclass(frozen=True)
class JdbcSource:
    url: str  # jdbc:sqlserver://<host>:1433;database=<db>;encrypt=true
    table: str  # schema.table on the source
    watermark_column: str
    kind: Kind = "timestamp"
    columns: Sequence[str] = ()
    source_system: str = "erp"
    overlap: dt.timedelta | int | None = None
    # Parallel read over a numeric column: (column, lower, upper, partitions). None = one connection.
    partitioning: tuple[str, int, int, int] | None = None
    fetch_size: int = 10_000
    # Extra reader options that are not secret (driver class, encrypt, trustServerCertificate...).
    options: Mapping[str, str] = field(default_factory=dict)
    # Row of the watermark store. Default `<source_system>.<table>`; a job writing one bronze table
    # passes that table's name, so two extracts of the same source table never share a high mark.
    watermark_key: str | None = None

    @property
    def key(self) -> str:
        return self.watermark_key or f"{self.source_system}.{self.table}"


def _reader(spark: SparkSession, source: JdbcSource, credentials: Mapping[str, str], dbtable: str):
    reader = (
        spark.read.format("jdbc")
        .option("url", source.url)
        .option("dbtable", dbtable)
        .option("fetchsize", str(source.fetch_size))
    )
    for key, value in {**source.options, **credentials}.items():  # user / password from the secret scope
        reader = reader.option(key, value)
    return reader


def extract_increment(
    spark: SparkSession,
    source: JdbcSource,
    store: WatermarkStore,
    write: Callable[[DataFrame], None],
    *,
    credentials: Mapping[str, str] | None = None,
    load_id: str | None = None,
) -> WatermarkWindow | None:
    """Extract the rows changed since the last run, `write` them, then advance the watermark.

    Returns the window that was read, or None when the source had nothing new. Row counts come from
    the Delta commit metrics of the target table, not from a second read of the source.
    """
    credentials = credentials or {}
    stored = store.get(source.key)
    # preferTimestampNTZ: source DATETIME columns carry no zone; reading them as TIMESTAMP_NTZ keeps
    # the high mark as the source stores it, independent of the Spark session time zone. The JDBC
    # driver still converts through the JVM default zone, which is UTC on Databricks compute; do not
    # override `user.timezone` on clusters that run this extract, or the literals sent back drift.
    max_reader = _reader(spark, source, credentials, max_query(source.table, source.watermark_column))
    high_row = max_reader.option("preferTimestampNTZ", "true").load().first()
    window = next_window(stored, high_row[0] if high_row else None, source.kind, source.overlap)
    if window is None:
        log_event(_LOG, "jdbc_extract_skipped", source=source.key, reason="no new rows", high_mark=stored)
        return None

    reader = _reader(
        spark,
        source,
        credentials,
        build_query(source.table, source.columns, source.watermark_column, window, source.kind),
    )
    if source.partitioning:
        for key, value in partition_options(*source.partitioning).items():
            reader = reader.option(key, value)
    write(add_audit_columns(reader.load(), source.source_system, load_id=load_id))
    store.set(source.key, window.high)  # only after a successful write: at-least-once
    log_event(_LOG, "jdbc_extract_done", source=source.key, low=window.low, high=window.high, load_id=load_id)
    return window

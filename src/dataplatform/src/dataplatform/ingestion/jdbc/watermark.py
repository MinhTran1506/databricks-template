"""Watermark windows and pushed-down queries for incremental JDBC extraction.

Pattern: remember the highest value of a monotonically increasing column (a last-modified
timestamp or a rowversion/identity number) per source table; each run reads only the rows above
it, up to the source's current maximum. The query runs on the source database (pushdown), so only
changed rows cross the network.

Limits (documented in s02_relational/README.md): rows committed late with an older timestamp are
missed unless `overlap` re-reads a margin (the duplicates are harmless: silver keeps the latest
version per key), and deletes are invisible. When the source supports CDC or change tracking,
Lakeflow Connect is the better tool.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

Kind = Literal["timestamp", "integer"]
# Identifiers are interpolated into SQL that runs on the source: accept plain (optionally dotted)
# names only, never quoted or free text, so configuration cannot inject SQL.
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_$#]*(\.[A-Za-z_][A-Za-z0-9_$#]*)*")
_TS_FORMAT = "%Y-%m-%d %H:%M:%S.%f"


@dataclass(frozen=True)
class WatermarkWindow:
    """Rows with low < watermark <= high (low None = first load, everything up to high)."""

    low: str | None
    high: str


def check_identifier(name: str) -> str:
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"{name!r} is not a plain SQL identifier (letters, digits, _ $ #, dotted parts)")
    return name


def normalize(value: object, kind: Kind) -> str:
    """Canonical text of a watermark value: ISO-like timestamp with microseconds, or an integer."""
    if kind == "integer":
        return str(int(value))  # type: ignore[call-overload]
    if isinstance(value, dt.datetime):
        moment = value
    else:
        moment = dt.datetime.fromisoformat(str(value))  # 3.11+: accepts a trailing Z
    if moment.tzinfo is not None:  # sources store local or UTC timestamps without zone; compare as UTC
        moment = moment.astimezone(dt.UTC).replace(tzinfo=None)
    return moment.strftime(_TS_FORMAT)


def literal(value: str, kind: Kind) -> str:
    """SQL literal for a normalized watermark. Timestamps use the JDBC escape `{ts '...'}`, which
    every JDBC driver (SQL Server, Oracle, PostgreSQL, MySQL, Db2, Derby) translates to its dialect."""
    if kind == "integer":
        return str(int(value))
    # Milliseconds: SQL Server DATETIME rejects more fractional digits in a literal.
    moment = dt.datetime.strptime(value, _TS_FORMAT)
    return "{ts '" + moment.strftime(_TS_FORMAT)[:-3] + "'}"


def next_window(
    stored_high: str | None,
    source_high: object | None,
    kind: Kind,
    overlap: dt.timedelta | int | None = None,
) -> WatermarkWindow | None:
    """The window to read now, or None when the source has nothing new.

    `overlap` moves the lower bound back (a timedelta for timestamps, a number for integers) to pick
    up rows committed late; the re-read rows are deduplicated downstream.
    """
    if source_high is None:
        return None
    high = normalize(source_high, kind)
    if stored_high is None:
        return WatermarkWindow(None, high)
    low = normalize(stored_high, kind)
    if _compare(high, low, kind) <= 0:
        return None
    if overlap:
        if kind == "integer":
            low = str(int(low) - int(overlap))  # type: ignore[arg-type]
        else:
            delta = overlap if isinstance(overlap, dt.timedelta) else dt.timedelta(seconds=int(overlap))
            low = (dt.datetime.strptime(low, _TS_FORMAT) - delta).strftime(_TS_FORMAT)
    return WatermarkWindow(low, high)


def _compare(a: str, b: str, kind: Kind) -> int:
    left, right = (int(a), int(b)) if kind == "integer" else (a, b)  # fixed-width text sorts like time
    return (left > right) - (left < right)


def build_query(table: str, columns: Sequence[str], watermark_column: str, window: WatermarkWindow, kind: Kind) -> str:
    """Derived table for Spark's `dbtable` option: `(SELECT ... WHERE ...) src`.

    A derived table (not the `query` option) so partitioned reads work: Spark refuses `query`
    together with `partitionColumn`. No `AS` before the alias: Oracle rejects it.
    """
    check_identifier(table)
    check_identifier(watermark_column)
    select = ", ".join(check_identifier(c) for c in columns) if columns else "*"
    condition = f"{watermark_column} <= {literal(window.high, kind)}"
    if window.low is not None:
        condition = f"{watermark_column} > {literal(window.low, kind)} AND {condition}"
    return f"(SELECT {select} FROM {table} WHERE {condition}) src"


def max_query(table: str, watermark_column: str) -> str:
    """Derived table returning the source's current high mark (one row, one column)."""
    return f"(SELECT MAX({check_identifier(watermark_column)}) AS high_mark FROM {check_identifier(table)}) m"


def partition_options(column: str, lower: int, upper: int, num_partitions: int) -> dict[str, str]:
    """Options for a parallel read: Spark splits [lower, upper] of a numeric column into ranges.

    The bounds only shape the ranges; rows outside them are still read (by the first and last
    partition). Keep num_partitions modest: each is one connection to the source database.
    """
    if num_partitions < 1 or upper < lower:
        raise ValueError("need num_partitions >= 1 and upper >= lower")
    return {
        "partitionColumn": check_identifier(column),
        "lowerBound": str(lower),
        "upperBound": str(upper),
        "numPartitions": str(num_partitions),
    }

"""Reconciliation: prove that two datasets agree (migration parallel runs, source vs. bronze).

Three levels, cheapest first; stop at the first that fails and investigate:
1. `compare_counts`: row counts;
2. `compare_aggregates`: sums (and counts) of measures per group, e.g. per day and country;
3. `compare_rows`: row by row on keys, values compared through a hash of the chosen columns.

Both sides are DataFrames, so the left side can be a federated Synapse table
(Lakehouse Federation), a JDBC read, or a Delta table, and the right side the migrated table.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F

from dataplatform.common.audit import record_hash
from dataplatform.common.config import qualified


@dataclass(frozen=True)
class ReconcileResult:
    check: str
    matched: int
    missing_left: int = 0  # rows/groups only on the right
    missing_right: int = 0  # rows/groups only on the left
    mismatched: int = 0  # same key, different values
    sample: list[dict[str, Any]] = field(default_factory=list)  # a few differing keys, for the report

    @property
    def passed(self) -> bool:
        return self.missing_left == 0 and self.missing_right == 0 and self.mismatched == 0


def compare_counts(left: DataFrame, right: DataFrame, tolerance: int = 0) -> ReconcileResult:
    """Row counts; `tolerance` allows a known difference (e.g. rows still in flight)."""
    left_count, right_count = left.count(), right.count()
    difference = abs(left_count - right_count)
    return ReconcileResult(
        check="counts",
        matched=min(left_count, right_count),
        mismatched=int(difference > tolerance),
        sample=[] if difference <= tolerance else [{"left": left_count, "right": right_count}],
    )


def compare_aggregates(
    left: DataFrame,
    right: DataFrame,
    group_by: Sequence[str],
    measures: Sequence[str],
    tolerance: float = 0.0,
    sample_size: int = 20,
) -> ReconcileResult:
    """Per group: row counts must be equal and each measure's sum agree within `tolerance` (absolute).

    Decimal sums are exact; use a small tolerance for DOUBLE measures, whose sums depend on order.
    The tolerance never applies to row counts: a missing row is a defect, not rounding. A NULL group
    value is a group like any other, and a sum that is NULL (no values) on one side only differs.
    """
    aggregations = [F.count(F.lit(1)).alias("_rows"), *[F.sum(m).alias(m) for m in measures]]
    joined = _full_outer_join(
        left.groupBy(*group_by).agg(*aggregations), right.groupBy(*group_by).agg(*aggregations), group_by
    )
    differs = _side("l", "_rows") != _side("r", "_rows")
    for column in measures:
        l_sum, r_sum = _side("l", column), _side("r", column)
        outside = F.coalesce(F.abs(l_sum - r_sum) > F.lit(tolerance), F.lit(False))
        differs = differs | outside | (l_sum.isNull() != r_sum.isNull())
    status = (
        F.when(_side("l", "_rows").isNull(), "missing_left")
        .when(_side("r", "_rows").isNull(), "missing_right")
        .when(differs, "mismatched")
        .otherwise("matched")
    )
    return _summarize("aggregates", _with_keys(joined, group_by, status), list(group_by), sample_size)


def compare_rows(
    left: DataFrame,
    right: DataFrame,
    keys: Sequence[str],
    columns: Sequence[str] | None = None,
    sample_size: int = 20,
) -> ReconcileResult:
    """Row by row on `keys`; values compared by a hash of `columns` (default: common non-key columns).

    Counts are per key. Source tables often have unenforced primary keys, so a key may have several
    rows: its rows on the two sides are compared as a whole (number of rows and the set of their
    hashes), and a key duplicated on one side only is mismatched. A NULL key is a key like any other.
    Types must agree on both sides (cast first): the hash compares text renderings, so DECIMAL(10,2)
    `1.50` and DOUBLE `1.5` differ.
    """
    if columns is None:
        columns = [c for c in left.columns if c in right.columns and c not in keys]

    def hashed(df: DataFrame) -> DataFrame:
        values = df.select(*keys, *columns)
        rows = values.select(*keys, record_hash(values, exclude=keys).alias("_hash"))
        return rows.groupBy(*keys).agg(F.sort_array(F.collect_list("_hash")).alias("_hashes"))

    joined = _full_outer_join(hashed(left), hashed(right), keys)
    status = (
        F.when(_side("l", "_hashes").isNull(), "missing_left")
        .when(_side("r", "_hashes").isNull(), "missing_right")
        .when(_side("l", "_hashes") != _side("r", "_hashes"), "mismatched")
        .otherwise("matched")
    )
    return _summarize("rows", _with_keys(joined, keys, status), list(keys), sample_size)


def compare_column_hashes(left: DataFrame, right: DataFrame, columns: Sequence[str] | None = None) -> ReconcileResult:
    """Per column, an order-independent checksum (sum of a 64-bit hash of every value) on each side.

    One aggregation per side and no join, so it stays cheap on the largest tables. It says WHICH
    columns differ; `compare_rows` restricted to those columns then finds the rows. Types must agree
    on both sides (INT 1 and BIGINT 1 hash differently). Values swapped between rows keep the sums
    equal; only `compare_rows` catches that.
    """
    if columns is None:
        columns = [c for c in left.columns if c in right.columns]
    missing = [c for c in columns if c not in left.columns or c not in right.columns]
    if missing:
        raise ValueError(f"columns missing on one side: {missing}")

    def checksums(df: DataFrame) -> list[Any]:
        # DECIMAL(38,0) holds the sum of 10^19 64-bit hashes; a BIGINT sum would overflow.
        sums = [F.sum(F.xxhash64(F.col(f"`{c}`")).cast("decimal(38,0)")).alias(f"c{i}") for i, c in enumerate(columns)]
        return list(df.agg(*sums).first())

    differing = [c for c, a, b in zip(columns, checksums(left), checksums(right), strict=True) if a != b]
    return ReconcileResult(
        check="column_hashes",
        matched=len(columns) - len(differing),
        mismatched=len(differing),
        sample=[{"column": c} for c in differing],
    )


def _side(alias: str, column: str) -> Column:
    return F.col(qualified(alias, column))


def _full_outer_join(left: DataFrame, right: DataFrame, keys: Sequence[str]) -> DataFrame:
    """Full outer join on `keys` where NULL matches NULL (a plain join would report it missing twice)."""
    condition = [_side("l", k).eqNullSafe(_side("r", k)) for k in keys]
    return left.alias("l").join(right.alias("r"), condition, "full_outer")


def _with_keys(joined: DataFrame, keys: Sequence[str], status: Column) -> DataFrame:
    """The keys (from whichever side has the row) and the status: what `_summarize` reports."""
    return joined.select(*[F.coalesce(_side("l", k), _side("r", k)).alias(k) for k in keys], status.alias("_status"))


def _summarize(check: str, statuses: DataFrame, keys: list[str], sample_size: int) -> ReconcileResult:
    counts = {
        row["_status"]: row["n"] for row in statuses.groupBy("_status").agg(F.count(F.lit(1)).alias("n")).collect()
    }
    sample = [
        row.asDict()
        for row in statuses.where("_status <> 'matched'").select(*keys, "_status").limit(sample_size).collect()
    ]
    return ReconcileResult(
        check=check,
        matched=counts.get("matched", 0),
        missing_left=counts.get("missing_left", 0),
        missing_right=counts.get("missing_right", 0),
        mismatched=counts.get("mismatched", 0),
        sample=sample,
    )

"""Migration reconciliation: the tables of one wave, Synapse (through Lakehouse Federation) against the migrated tables.

A wave file (config/waves/<wave>.yml; schema src/config/schemas/reconciliation_wave.schema.json)
lists table pairs: the Synapse table, read through the foreign catalog of the Synapse connection
(`--source-catalog`, `<env>_synapse_dw`, Terraform layer 30), and the migrated table in a domain
catalog (`--target-catalog`). Both sides are prepared the same way (source columns renamed to the
target's names, the casts, the wave's filter), then compared with `dataplatform.reconcile`,
cheapest check first:

1. counts: row counts;
2. aggregates: row counts and measure sums per group (`group_by`, `measures`, `tolerance`);
3. column_hashes: one checksum per column, naming the columns that differ;
4. rows: row by row on `keys`, restricted to the columns column_hashes found different. It reads
   and joins both tables in full, so it runs only to explain a failed cheaper check (or when it is
   the only check of the table).

Results go to `<catalog>.<schema>.reconciliation_results` (the platform catalog's `reconciliation`
schema; a personal schema in dev), one row per table and check, written once per run with a MERGE
on the run id: a retried run replaces its own rows instead of adding a second copy. The view
`v_reconciliation_latest` reports the latest run of each table. The job fails after writing when a
table does not reconcile, so the run page shows it and the results stay for the report.

Cost: Federation pushes filters, projections and aggregates down to Synapse, so counts and
aggregates move little data. CAST is pushed down in filters only: a cast on a group_by column or a
measure makes Spark aggregate the filtered rows instead (Spark drops a cast to the type a column
already has, so casting to the Synapse side's type costs nothing there). column_hashes and rows
hash values in Spark and read the compared columns of every filtered row.

Lakebridge Reconcile does the same for the sources it supports (SQL Server, Oracle and others,
migration/lakebridge); Synapse is not one of them.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

import yaml
from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from dataplatform.common.config import qualified
from dataplatform.common.logging import get_logger, log_event
from dataplatform.reconcile.compare import (
    ReconcileResult,
    compare_aggregates,
    compare_column_hashes,
    compare_counts,
    compare_rows,
)

_LOG = get_logger("reconcile_wave")
RESULTS_TABLE = "reconciliation_results"
CHECKS = ("counts", "aggregates", "column_hashes", "rows")
_NAME = re.compile(r"[a-z][a-z0-9_]*")
# <schema>.<table>: the catalogs differ per environment and come from the job's arguments.
_TABLE = re.compile(r"[^.\s`]+\.[^.\s`]+")
_TABLE_KEYS = {
    "name",
    "source",
    "target",
    "filter",
    "column_mapping",
    "casts",
    "keys",
    "group_by",
    "measures",
    "tolerance",
    "columns",
    "checks",
}
_INCREMENT_VIEW = "_reconciliation_increment"
# The library names the sides left (source) and right (target); the report uses the side names.
_SIDE_KEYS = {"left": "source", "right": "target"}
_STATUSES = {"missing_right": "only_in_source", "missing_left": "only_in_target"}

_RESULT_DDL = (
    ("run_id", "STRING NOT NULL", "Job run that checked the table"),
    ("wave", "STRING NOT NULL", "Wave of the table (wave file name)"),
    ("table_name", "STRING NOT NULL", "Table entry of the wave file"),
    ("source", "STRING NOT NULL", "Source table, catalog.schema.table (Synapse foreign catalog)"),
    ("target", "STRING NOT NULL", "Migrated table, catalog.schema.table"),
    (
        "check_name",
        "STRING NOT NULL",
        "counts, aggregates, column_hashes, rows, or error when the table could not be read",
    ),
    ("passed", "BOOLEAN NOT NULL", "No differences beyond the tolerance"),
    ("matched", "BIGINT", "Rows, groups or columns that agree (counts: the smaller count)"),
    ("only_in_source", "BIGINT", "Rows or groups found only in the source"),
    ("only_in_target", "BIGINT", "Rows or groups found only in the migrated table"),
    ("mismatched", "BIGINT", "Rows, groups or columns that differ (counts: 1 when the counts differ)"),
    ("sample", "STRING", "JSON array of a few differing keys, groups or columns, or the error"),
    ("checked_at", "TIMESTAMP NOT NULL", "Start of the run"),
)
RESULT_COLUMNS = tuple(name for name, _, _ in _RESULT_DDL)
# Spark DDL of the rows handed to the MERGE (constraints are the table's business).
RESULTS_SCHEMA = ", ".join(f"{name} {kind.split()[0].lower()}" for name, kind, _ in _RESULT_DDL)


@dataclass(frozen=True)
class TableSpec:
    """One table pair of a wave; column names are the target's (the source is renamed first)."""

    name: str
    source: str
    target: str
    filter: str | None = None
    column_mapping: Mapping[str, str] = field(default_factory=dict)
    casts: Mapping[str, str] = field(default_factory=dict)
    keys: tuple[str, ...] = ()
    group_by: tuple[str, ...] = ()
    measures: tuple[str, ...] = ()
    tolerance: float = 0.0
    columns: tuple[str, ...] | None = None  # None: every column both sides have
    checks: tuple[str, ...] = ("counts", "column_hashes")


@dataclass(frozen=True)
class Wave:
    name: str
    description: str
    tables: tuple[TableSpec, ...]


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _names(where: str, raw: Mapping[str, Any], key: str, min_items: int = 0) -> tuple[str, ...]:
    value = raw.get(key, [])
    if not isinstance(value, list) or len(value) < min_items or not all(map(_text, value)):
        raise ValueError(f"{where}: {key} must be a list of column names, not {value!r}")
    if len(set(value)) != len(value):
        raise ValueError(f"{where}: {key} lists a column twice")
    return tuple(value)


def _mapping(where: str, raw: Mapping[str, Any], key: str) -> dict[str, str]:
    # Keys must be text too: YAML 1.1 reads an unquoted on, off, yes or no as a boolean.
    value = raw.get(key, {})
    if not isinstance(value, dict) or not all(_text(k) and _text(v) for k, v in value.items()):
        raise ValueError(f"{where}: {key} must map column names to text (quote on, off, yes, no), not {value!r}")
    return dict(value)


def _table_spec(wave: str, raw: Mapping[str, Any]) -> TableSpec:
    table = raw.get("name", "")
    if not isinstance(table, str) or not _NAME.fullmatch(table):
        raise ValueError(f"{wave}: table name {table!r} must be snake_case")
    where = f"{wave}.{table}"
    unknown = set(raw) - _TABLE_KEYS
    if unknown:
        raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
    for side in ("source", "target"):
        if not isinstance(raw.get(side), str) or not _TABLE.fullmatch(raw[side]):
            raise ValueError(
                f"{where}: {side} must be <schema>.<table> (the catalog is a job argument), not {raw.get(side)!r}"
            )
    row_filter = raw.get("filter")
    if "filter" in raw and not _text(row_filter):
        raise ValueError(f"{where}: filter must be an SQL predicate, not {row_filter!r} (leave it out for every row)")
    keys, group_by, measures = (_names(where, raw, key) for key in ("keys", "group_by", "measures"))
    tolerance = raw.get("tolerance", 0)
    if isinstance(tolerance, bool) or not isinstance(tolerance, int | float) or tolerance < 0:
        raise ValueError(f"{where}: tolerance must be a number >= 0, not {tolerance!r}")
    if tolerance and not measures:
        raise ValueError(f"{where}: tolerance applies to measures, and there are none")
    if "checks" in raw:
        checks = raw["checks"]
    else:
        checks = [check for check in CHECKS[:3] if check != "aggregates" or group_by or measures]
    if not isinstance(checks, list) or not checks or len(set(checks)) != len(checks) or not set(checks) <= set(CHECKS):
        raise ValueError(f"{where}: checks must be distinct values of {CHECKS}, not {checks!r}")
    if "rows" in checks and not keys:
        raise ValueError(f"{where}: the rows check needs keys")
    if "aggregates" in checks and not (group_by or measures):
        raise ValueError(f"{where}: the aggregates check needs group_by or measures")
    return TableSpec(
        name=table,
        source=raw["source"],
        target=raw["target"],
        filter=row_filter.strip() if row_filter else None,
        column_mapping=_mapping(where, raw, "column_mapping"),
        casts=_mapping(where, raw, "casts"),
        keys=keys,
        group_by=group_by,
        measures=measures,
        tolerance=float(tolerance),
        columns=_names(where, raw, "columns", min_items=1) if "columns" in raw else None,
        checks=tuple(check for check in CHECKS if check in checks),
    )


def wave_from_dict(document: Mapping[str, Any]) -> Wave:
    """Build and validate a wave (the JSON schema in src/config/schemas mirrors these checks)."""
    name = document.get("wave", "")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError(f"wave name {name!r} must be snake_case")
    unknown = set(document) - {"wave", "description", "tables"}
    if unknown:
        raise ValueError(f"{name}: unknown keys {sorted(unknown)}")
    description = document.get("description", "")
    if not isinstance(description, str):
        raise ValueError(f"{name}: description must be text, not {description!r}")  # noqa: TRY004 - one error type for a bad wave file
    entries = document.get("tables")
    if not isinstance(entries, list) or not entries or not all(isinstance(raw, dict) for raw in entries):
        raise ValueError(f"wave {name!r}: tables must be a non-empty list of table entries, not {entries!r}")
    tables: list[TableSpec] = []
    for raw in entries:
        spec = _table_spec(name, raw)
        if any(table.name == spec.name for table in tables):
            raise ValueError(f"{name}: table {spec.name!r} is defined twice")
        tables.append(spec)
    return Wave(name, description, tuple(tables))


def load_wave(path: str | Path) -> Wave:
    """Read a wave file (config/waves/<wave>.yml)."""
    return wave_from_dict(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def table_names(spec: TableSpec, source_catalog: str, target_catalog: str) -> tuple[str, str]:
    """Qualified source and target table names in this environment's catalogs."""
    return qualified(source_catalog, *spec.source.split(".")), qualified(target_catalog, *spec.target.split("."))


def prepare(df: DataFrame, spec: TableSpec, side: Literal["source", "target"]) -> DataFrame:
    """One side ready to compare: source columns renamed to the target's names, casts, the filter.

    The same casts on both sides make the hashes comparable (the library hashes text renderings:
    DOUBLE 1.5 and DECIMAL 1.50 differ), and the filter, applied after them, means the same thing
    on both sides.
    """
    if side == "source" and spec.column_mapping:
        # withColumnsRenamed skips a column that is not there: a misspelt name would leave the
        # Synapse column outside the comparison instead of failing.
        unknown = sorted(set(spec.column_mapping) - set(df.columns))
        if unknown:
            raise ValueError(f"{spec.name}: column_mapping names columns the source does not have: {unknown}")
        df = df.withColumnsRenamed(dict(spec.column_mapping))
    if spec.casts:
        df = df.withColumns({column: F.col(qualified(column)).cast(kind) for column, kind in spec.casts.items()})
    return df.where(spec.filter) if spec.filter else df


def error_result(error: Exception) -> ReconcileResult:
    """A check (or a whole table) that could not run: a failed result carrying the message."""
    return ReconcileResult(check="error", matched=0, mismatched=1, sample=[{"error": str(error)[:2000]}])


def _column_hashes(source: DataFrame, target: DataFrame, spec: TableSpec) -> ReconcileResult:
    """compare_column_hashes; without a `columns` list, a source column the target lacks fails it.

    The library compares the columns both sides have, so a column the migration dropped (or one
    renamed without a column_mapping) would drop out of the comparison and the table would pass.
    It is reported as only in the source; leaving a column out on purpose is a `columns` list.
    Columns only the target has (audit columns) are not differences.
    """
    result = compare_column_hashes(source, target, spec.columns)
    if spec.columns is not None:
        return result
    lost = [column for column in source.columns if column not in target.columns]
    if not lost:
        return result
    sample = result.sample + [{"column": column, "_status": "missing_right"} for column in lost]
    return replace(result, missing_right=result.missing_right + len(lost), sample=sample)


def _rows_columns(spec: TableSpec, results: list[ReconcileResult]) -> list[str] | None:
    """Columns the rows check hashes: those column_hashes found different, else the listed ones.

    Keys are compared by the join itself, so they never count; None means every common column.
    """

    def non_key(columns: Any) -> list[str]:
        return [column for column in columns if column not in spec.keys]

    differing = [
        item["column"]
        for result in results
        if result.check == "column_hashes"
        for item in result.sample
        if "_status" not in item  # a column only the source has cannot be compared row by row
    ]
    return non_key(differing) or non_key(spec.columns or ()) or None


def reconcile_table(
    spec: TableSpec, read: Callable[[str], DataFrame], source_catalog: str, target_catalog: str
) -> list[ReconcileResult]:
    """The table's checks, cheapest first; rows only when it explains a failure (or runs alone).

    A check that cannot run (a key or listed column missing, the source unreachable) ends the
    table with an `error` result after the results of the checks before it, which stay useful.
    """
    source_name, target_name = table_names(spec, source_catalog, target_catalog)
    source = prepare(read(source_name), spec, "source")
    target = prepare(read(target_name), spec, "target")
    checks: list[tuple[str, Callable[[], ReconcileResult]]] = [
        ("counts", lambda: compare_counts(source, target)),
        ("aggregates", lambda: compare_aggregates(source, target, spec.group_by, spec.measures, spec.tolerance)),
        ("column_hashes", lambda: _column_hashes(source, target, spec)),
        ("rows", lambda: compare_rows(source, target, spec.keys, _rows_columns(spec, results))),
    ]
    results: list[ReconcileResult] = []
    for check, compare in checks:
        if check not in spec.checks:
            continue
        if check == "rows" and results and all(result.passed for result in results):
            continue  # nothing to explain: rows reads and joins every filtered row
        try:
            results.append(compare())
        except Exception as error:  # noqa: BLE001 - recorded as an error result, the run fails at the end
            results.append(error_result(error))
            break
    return results


def _readable(result: ReconcileResult) -> list[dict[str, Any]]:
    """The sample in the report's words: source and target, not the library's left and right.

    Only the counts sample names the sides as keys; elsewhere a key is a column name, which may
    well be `left` or `right`.
    """
    return [
        {
            (_SIDE_KEYS.get(key, key) if result.check == "counts" else key): (
                _STATUSES.get(value, value) if key == "_status" else value
            )
            for key, value in item.items()
        }
        for item in result.sample
    ]


def result_rows(
    run_id: str,
    wave: str,
    spec: TableSpec,
    names: tuple[str, str],
    results: list[ReconcileResult],
    checked_at: dt.datetime,
) -> list[dict[str, Any]]:
    """One results-table row per check (RESULT_COLUMNS); the sample as JSON text."""
    source, target = names
    return [
        {
            "run_id": run_id,
            "wave": wave,
            "table_name": spec.name,
            "source": source,
            "target": target,
            "check_name": result.check,
            "passed": result.passed,
            "matched": result.matched,
            "only_in_source": result.missing_right,
            "only_in_target": result.missing_left,
            "mismatched": result.mismatched,
            "sample": json.dumps(_readable(result), default=str),  # dates, decimals as text
            "checked_at": checked_at,
        }
        for result in results
    ]


def run_wave(
    wave: Wave,
    read: Callable[[str], DataFrame],
    source_catalog: str,
    target_catalog: str,
    run_id: str,
    checked_at: dt.datetime,
) -> list[dict[str, Any]]:
    """Result rows of every table of the wave.

    A table that cannot be checked (not found, not readable by this identity, a column missing on
    one side) gets one `error` row with the message, and the other tables are still checked: one
    late table must not hide the state of the rest of the wave.
    """
    rows: list[dict[str, Any]] = []
    for spec in wave.tables:
        try:
            results = reconcile_table(spec, read, source_catalog, target_catalog)
        except Exception as error:  # noqa: BLE001 - isolate one table: recorded as an error row, the run fails at the end
            results = [error_result(error)]
        rows += result_rows(
            run_id, wave.name, spec, table_names(spec, source_catalog, target_catalog), results, checked_at
        )
        log_event(
            _LOG,
            "reconcile_table_checked",
            wave=wave.name,
            table=spec.name,
            passed=all(result.passed for result in results),
            checks=",".join(f"{result.check}:{'ok' if result.passed else 'failed'}" for result in results),
        )
    return rows


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", required=True, help="catalog of the results table (<env>_platform)")
    parser.add_argument("--schema", required=True, help="schema of the results table (reconciliation; personal in dev)")
    parser.add_argument("--source-catalog", required=True, help="foreign catalog of the Synapse connection")
    parser.add_argument("--target-catalog", required=True, help="catalog of the migrated tables (<env>_<domain>)")
    parser.add_argument("--wave-file", required=True, type=Path, help="wave definition (config/waves/<wave>.yml)")
    parser.add_argument("--run-id", required=True, help="identifies the run in the results (the job run id)")
    return parser.parse_args(argv)


def results_table_of(args: argparse.Namespace) -> str:
    return qualified(args.catalog, args.schema, RESULTS_TABLE)


def ensure_results_table(spark: Any, table: str) -> None:
    """Create the results table if needed: the report view reads it even before the first result."""
    columns = ", ".join(f"{name} {kind} COMMENT '{comment}'" for name, kind, comment in _RESULT_DDL)
    spark.sql(
        f"CREATE TABLE IF NOT EXISTS {table} ({columns}) CLUSTER BY AUTO "
        "COMMENT 'Migration reconciliation results, one row per run, table and check (migration/reconciliation)'"
    )


def write_results(spark: Any, rows: list[dict[str, Any]], table: str, run_id: str, wave: str) -> None:
    """Replace this run's results of this wave with `rows`, in one atomic MERGE."""
    values = [tuple(row[column] for column in RESULT_COLUMNS) for row in rows]
    spark.createDataFrame(values, RESULTS_SCHEMA).createOrReplaceTempView(_INCREMENT_VIEW)
    spark.sql(
        f"MERGE INTO {table} AS t USING {_INCREMENT_VIEW} AS s "
        "ON t.run_id = s.run_id AND t.wave = s.wave AND t.table_name = s.table_name AND t.check_name = s.check_name "
        "WHEN MATCHED THEN UPDATE SET * "
        "WHEN NOT MATCHED THEN INSERT * "
        # A check of an earlier attempt that this attempt did not run (rows) is not this run's result.
        "WHEN NOT MATCHED BY SOURCE AND t.run_id = :run_id AND t.wave = :wave THEN DELETE",
        args={"run_id": run_id, "wave": wave},
    )


def run(
    spark: Any,
    args: argparse.Namespace,
    read: Callable[[str], DataFrame] | None = None,
    checked_at: dt.datetime | None = None,
) -> list[dict[str, Any]]:
    """Check the wave, write the results, then fail if any table does not reconcile."""
    wave = load_wave(args.wave_file)  # an invalid wave file fails before anything is written
    table = results_table_of(args)
    ensure_results_table(spark, table)
    checked_at = checked_at or dt.datetime.now(dt.UTC)
    rows = run_wave(wave, read or spark.read.table, args.source_catalog, args.target_catalog, args.run_id, checked_at)
    write_results(spark, rows, table, args.run_id, wave.name)
    failed = sorted({row["table_name"] for row in rows if not row["passed"]})
    log_event(_LOG, "reconcile_wave_done", wave=wave.name, tables=len(wave.tables), failed=len(failed), results=table)
    if failed:
        raise RuntimeError(
            f"{wave.name}: {len(failed)} of {len(wave.tables)} table(s) do not reconcile: {', '.join(failed)} "
            f"(details in {qualified(args.catalog, args.schema, 'v_reconciliation_latest')})"
        )
    return rows


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    from pyspark.sql import SparkSession

    run(SparkSession.builder.getOrCreate(), args)


if __name__ == "__main__":
    main()

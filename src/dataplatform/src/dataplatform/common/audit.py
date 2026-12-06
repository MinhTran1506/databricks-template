"""Audit columns added to every ingested row, by one helper so every table looks the same.

| Column | Meaning |
|---|---|
| `_ingested_at` | when the platform loaded the row (not when the source changed it) |
| `_source_system` | source system code (`crm`, `erp`, ...) |
| `_source_file` | landing file the row came from (file sources), else NULL |
| `_source_file_modified_at` | modification time of that file: orders late files in CDC |
| `_load_id` | the load that wrote the row: job run id for jobs; pipeline rows trace back through the event log |
| `_record_hash` | SHA-256 of the business columns: change detection, dedup, reconciliation |
"""

from __future__ import annotations

from collections.abc import Sequence

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F
from pyspark.sql.types import ArrayType, BinaryType, MapType, StructType

AUDIT_COLUMNS = (
    "_ingested_at",
    "_source_system",
    "_source_file",
    "_source_file_modified_at",
    "_load_id",
    "_record_hash",
)
# Never part of the hash: technical columns that differ between two loads of the same record.
_NOT_HASHED = {*AUDIT_COLUMNS, "_metadata"}
# Separator and NULL marker that cannot appear in normal text, so ("a", "bc") and ("ab", "c") or
# NULL and "" never produce the same hash input.
_SEPARATOR = "\u001f"
_NULL = "\u0000"


def _as_text(df: DataFrame, name: str) -> Column:
    data_type = df.schema[name].dataType
    column = F.col(f"`{name}`")
    if isinstance(data_type, StructType | ArrayType | MapType):
        text = F.to_json(column)
    elif isinstance(data_type, BinaryType):
        text = F.base64(column)
    else:
        text = column.cast("string")
    return F.coalesce(text, F.lit(_NULL))


def record_hash(df: DataFrame, exclude: Sequence[str] = ()) -> Column:
    """SHA-256 (hex) of all business columns in name order; independent of column order."""
    names = sorted(c for c in df.columns if c not in _NOT_HASHED and c not in set(exclude))
    if not names:
        raise ValueError("no columns left to hash")
    return F.sha2(F.concat_ws(_SEPARATOR, *[_as_text(df, n) for n in names]), 256)


def add_audit_columns(
    df: DataFrame,
    source_system: str,
    *,
    from_files: bool = False,
    load_id: str | None = None,
    hash_exclude: Sequence[str] = (),
) -> DataFrame:
    """Append the audit columns (replacing any already present, so the helper is safe to re-apply).

    `from_files=True` reads the file path and modification time from Auto Loader's `_metadata`
    column, which exists only on file sources.
    """
    base = df.drop(*[c for c in AUDIT_COLUMNS if c in df.columns])
    if from_files:
        source_file = F.col("_metadata.file_path")
        modified_at = F.col("_metadata.file_modification_time")
    else:
        source_file = F.lit(None).cast("string")
        modified_at = F.lit(None).cast("timestamp")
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

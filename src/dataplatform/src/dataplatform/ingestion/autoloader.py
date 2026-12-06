"""Auto Loader stream readers with the platform's defaults per file format.

Auto Loader (`cloudFiles`) ingests new files incrementally: it remembers which files it has read,
infers and evolves the schema, and puts values that do not fit into `_rescued_data` instead of
failing. Inside a Lakeflow pipeline the schema and checkpoint locations are managed for you; a
plain job must pass `schema_location` (a folder in a volume, e.g. /Volumes/<cat>/ops/checkpoints).

Format notes (verified 2026-12):
- excel: Databricks Runtime 17.1+; streaming reads require `cloudFiles.schemaEvolutionMode=none`,
  one sheet per read (`dataAddress`), at most one header row.
- xml: needs `rowTag` (the element that wraps one record).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pyspark.sql import DataFrame, SparkSession

from dataplatform.common.config import setting

# Defaults per format. Values are strings: Spark options are strings.
FORMAT_DEFAULTS: dict[str, dict[str, str]] = {
    "csv": {"header": "true", "cloudFiles.inferColumnTypes": "true"},
    "json": {"cloudFiles.inferColumnTypes": "true"},
    "xml": {"cloudFiles.inferColumnTypes": "true"},
    "excel": {"headerRows": "1", "cloudFiles.schemaEvolutionMode": "none"},
    "parquet": {},
    "avro": {},
    "orc": {},
    "text": {},
    "binaryFile": {},
}
SCHEMA_EVOLUTION_MODES = ("addNewColumns", "none", "rescue", "failOnNewColumns")


def landing_path(spark: Any, folder: str) -> str:
    """`<landing_root>/<folder>`: landing_root (pipeline configuration) is the source's volume folder."""
    return f"{setting(spark, 'landing_root').rstrip('/')}/{folder}"


def file_event_options(spark: Any) -> dict[str, str]:
    """Discover new files from the external location's file events instead of listing folders.

    Listing a folder costs time and storage API calls that grow with the number of files ever
    landed; file events (enabled on the landing external location by Terraform layer 30) cost the
    same whatever the folder size. A pipeline whose external location has no file events sets
    `use_managed_file_events: "false"` in its configuration.
    """
    enabled = setting(spark, "use_managed_file_events", "true").lower() == "true"
    return {"cloudFiles.useManagedFileEvents": "true"} if enabled else {}


def options_for(
    fmt: str,
    *,
    schema_hints: str | None = None,
    options: Mapping[str, str] | None = None,
    schema_evolution_mode: str | None = None,
    schema_location: str | None = None,
) -> dict[str, str]:
    """The complete option set for one Auto Loader source (validated)."""
    if fmt not in FORMAT_DEFAULTS:
        raise ValueError(f"unsupported Auto Loader format {fmt!r}; use one of {sorted(FORMAT_DEFAULTS)}")
    if schema_evolution_mode is not None and schema_evolution_mode not in SCHEMA_EVOLUTION_MODES:
        raise ValueError(f"schema_evolution_mode must be one of {SCHEMA_EVOLUTION_MODES}")
    if fmt == "excel" and schema_evolution_mode not in (None, "none"):
        raise ValueError("streaming Excel reads require schema_evolution_mode 'none'")

    result = {"cloudFiles.format": fmt, **FORMAT_DEFAULTS[fmt]}
    if schema_hints:
        result["cloudFiles.schemaHints"] = schema_hints
    if schema_evolution_mode:
        result["cloudFiles.schemaEvolutionMode"] = schema_evolution_mode
    if schema_location:
        result["cloudFiles.schemaLocation"] = schema_location
    result.update({k: str(v) for k, v in (options or {}).items()})

    if fmt == "xml" and "rowTag" not in result:
        raise ValueError("XML sources need the rowTag option (the element that wraps one record)")
    return result


def read_stream(
    spark: SparkSession,
    path: str,
    fmt: str,
    *,
    schema_hints: str | None = None,
    options: Mapping[str, str] | None = None,
    schema_evolution_mode: str | None = None,
    schema_location: str | None = None,
) -> DataFrame:
    """`spark.readStream.format("cloudFiles")` with the defaults of `fmt`, loading `path`."""
    reader = spark.readStream.format("cloudFiles")
    for key, value in options_for(
        fmt,
        schema_hints=schema_hints,
        options=options,
        schema_evolution_mode=schema_evolution_mode,
        schema_location=schema_location,
    ).items():
        reader = reader.option(key, value)
    return reader.load(path)

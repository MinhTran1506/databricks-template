"""Source definitions for metadata-driven pipelines: one YAML file per source in src/config/sources.

Adding a file source becomes a reviewed YAML change instead of new pipeline code: the generator
(generator.py) turns each definition into a bronze Auto Loader table and a silver AUTO CDC table.
Sources that need custom logic (joins, unusual parsing) get hand-written transformations instead;
metadata-driven is for the long tail of similar feeds, not for everything.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from dataplatform.ingestion.autoloader import FORMAT_DEFAULTS, options_for

_NAME = re.compile(r"[a-z][a-z0-9_]*")
_FIELDS = {
    "name",
    "description",
    "source_system",
    "format",
    "path",
    "options",
    "schema_hints",
    "schema_evolution_mode",
    "keys",
    "sequence_by",
    "scd_type",
    "track_history_except",
    "rule_set",
    "enabled",
}


@dataclass(frozen=True)
class SourceDefinition:
    name: str  # silver table name; bronze is <source_system>_<name> in the bronze schema
    source_system: str
    format: str  # an Auto Loader format: csv, json, xml, excel, parquet, avro, orc
    path: str  # relative to the pipeline's landing_root (a Unity Catalog volume path)
    keys: tuple[str, ...]
    sequence_by: str  # source column that orders versions of a key (last-modified, version number)
    description: str = ""
    options: Mapping[str, str] = field(default_factory=dict)
    schema_hints: str | None = None
    schema_evolution_mode: str | None = None
    scd_type: int = 1
    track_history_except: tuple[str, ...] = ()
    rule_set: str | None = None
    enabled: bool = True

    @property
    def bronze_name(self) -> str:
        return f"{self.source_system}_{self.name}"

    def autoloader_options(self) -> dict[str, str]:
        return options_for(
            self.format,
            schema_hints=self.schema_hints,
            options=self.options,
            schema_evolution_mode=self.schema_evolution_mode,
        )


def _snake(document: Mapping[str, Any], key: str, where: str) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise ValueError(f"{where}: {key} {value!r} must be snake_case")
    return value


def source_from_dict(document: Mapping[str, Any]) -> SourceDefinition:
    """Build and validate one definition (src/config/schemas/source.schema.json mirrors these checks)."""
    where = f"source {document.get('name')!r}"
    unknown = set(document) - _FIELDS
    if unknown:
        raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
    name = _snake(document, "name", where)
    source_system = _snake(document, "source_system", where)
    if document.get("format") not in FORMAT_DEFAULTS:
        raise ValueError(f"{where}: format must be one of {sorted(FORMAT_DEFAULTS)}")
    path = str(document.get("path", "")).strip("/")
    if not path or ".." in path.split("/"):
        raise ValueError(f"{where}: path must be a relative folder below landing_root")
    keys = document.get("keys") or []
    if not keys or not all(isinstance(k, str) and _NAME.fullmatch(k) for k in keys):
        raise ValueError(f"{where}: keys must be a non-empty list of snake_case column names")
    sequence_by = _snake(document, "sequence_by", where)
    scd_type = document.get("scd_type", 1)
    if scd_type not in (1, 2):
        raise ValueError(f"{where}: scd_type must be 1 or 2")
    if document.get("track_history_except") and scd_type != 2:
        raise ValueError(f"{where}: track_history_except only applies to scd_type 2")
    rule_set = document.get("rule_set")
    if rule_set is not None:
        rule_set = _snake(document, "rule_set", where)

    source = SourceDefinition(
        name=name,
        source_system=source_system,
        format=document["format"],
        path=path,
        keys=tuple(keys),
        sequence_by=sequence_by,
        description=document.get("description", ""),
        options={k: str(v) for k, v in (document.get("options") or {}).items()},
        schema_hints=document.get("schema_hints"),
        schema_evolution_mode=document.get("schema_evolution_mode"),
        scd_type=scd_type,
        track_history_except=tuple(document.get("track_history_except") or ()),
        rule_set=rule_set,
        enabled=bool(document.get("enabled", True)),
    )
    source.autoloader_options()  # format-specific rules (excel evolution mode, xml rowTag)
    return source


def load_sources(directory: str | Path, *, include_disabled: bool = False) -> list[SourceDefinition]:
    """All definitions in a folder, sorted by name. File name must equal `name`; names are unique."""
    sources: list[SourceDefinition] = []
    for path in sorted(Path(directory).glob("*.yml")):
        source = source_from_dict(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
        if source.name != path.stem:
            raise ValueError(f"{path.name}: name {source.name!r} must match the file name")
        sources.append(source)
    bronze = [s.bronze_name for s in sources]
    duplicates = sorted({b for b in bronze if bronze.count(b) > 1})
    if duplicates:
        raise ValueError(f"bronze tables defined twice: {duplicates}")
    return [s for s in sources if include_disabled or s.enabled]

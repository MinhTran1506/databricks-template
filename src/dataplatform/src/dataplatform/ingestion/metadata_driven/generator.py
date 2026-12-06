"""Declare pipeline datasets from source definitions: bronze (Auto Loader) and silver (AUTO CDC).

Used from a pipeline source file (src/pipelines/s08_metadata_driven/transformations/sources.py):

    for source in load_sources(f"{config_root}/sources"):
        register(dp, spark, source, settings)

Each source gives three datasets:
- `<bronze_schema>.<source_system>_<name>`: streaming table, files as received plus audit columns;
- `<name>_changes`: temporary view, bronze rows that can be ordered (sequence column not NULL);
- `<name>`: streaming table in the pipeline's default (silver) schema, latest version per key
  (SCD type 1) or full history (SCD type 2), with the source's expectation rule set.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from dataplatform.common.audit import AUDIT_COLUMNS, add_audit_columns
from dataplatform.common.naming import standardize_column_names
from dataplatform.ingestion.metadata_driven.model import SourceDefinition
from dataplatform.quality.rules import RuleSet, streaming_table_expectations

# Never a reason for a new SCD2 version: load metadata changes on every load without the record
# changing, and `_record_hash` changes with any business column, the untracked ones included (it
# would turn a change of a `track_history_except` column into a new version anyway).
_UNTRACKED_COLUMNS = (*AUDIT_COLUMNS, "_rescued_data")


@dataclass(frozen=True)
class Settings:
    bronze_schema: str  # e.g. dev_sales.bronze (from the pipeline configuration)
    landing_root: str  # e.g. /Volumes/dev_sales/bronze/landing
    rule_sets: Mapping[str, RuleSet] = field(default_factory=dict)


def prepare_bronze(files: DataFrame, source: SourceDefinition) -> DataFrame:
    """Audit columns first (they read the hidden `_metadata` column), then snake_case names."""
    return standardize_column_names(add_audit_columns(files, source.source_system, from_files=True))


def register(dp: Any, spark: Any, source: SourceDefinition, settings: Settings) -> None:
    """Declare the bronze table, the changes view and the silver table of one source."""
    if source.rule_set and source.rule_set not in settings.rule_sets:
        raise ValueError(f"source {source.name!r} uses unknown rule set {source.rule_set!r}")
    bronze_table = f"{settings.bronze_schema}.{source.bronze_name}"
    landing_path = f"{settings.landing_root.rstrip('/')}/{source.path}"
    options = source.autoloader_options()

    @dp.table(
        name=bronze_table,
        comment=f"{source.name} from {source.source_system} as received ({source.format} files). {source.description}".strip(),
        cluster_by_auto=True,
    )
    def bronze():
        reader = spark.readStream.format("cloudFiles")
        for key, value in options.items():
            reader = reader.option(key, value)
        return prepare_bronze(reader.load(landing_path), source)

    @dp.temporary_view(name=f"{source.name}_changes")
    def changes():
        return spark.readStream.table(bronze_table).where(F.col(source.sequence_by).isNotNull())

    expectations = streaming_table_expectations(settings.rule_sets[source.rule_set]) if source.rule_set else {}
    dp.create_streaming_table(
        name=source.name,
        comment=f"{source.name}: {'latest version' if source.scd_type == 1 else 'history'} per "
        f"{', '.join(source.keys)} (silver). {source.description}".strip(),
        cluster_by_auto=True,
        **expectations,
    )
    if source.scd_type == 1:
        # Tie-breaker: two versions with the same source sequence -> the later landing file wins.
        sequence = F.struct(source.sequence_by, "_source_file_modified_at")
        history: dict[str, Any] = {}
    else:
        # SCD2 stores the sequence in __START_AT/__END_AT: a plain column keeps those comparable.
        sequence = F.col(source.sequence_by)
        # The sequence column changes with every change, tracked or not: tracking it would open a
        # version for each one. AUTO CDC records it in __START_AT / __END_AT.
        untracked = [*_UNTRACKED_COLUMNS, source.sequence_by, *source.track_history_except]
        history = {"track_history_except_column_list": list(dict.fromkeys(untracked))}
    dp.create_auto_cdc_flow(
        target=source.name,
        source=f"{source.name}_changes",
        keys=list(source.keys),
        sequence_by=sequence,
        stored_as_scd_type=source.scd_type,
        name=f"{source.name}_cdc",
        **history,
    )

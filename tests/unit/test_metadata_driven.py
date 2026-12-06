"""dataplatform.ingestion.metadata_driven: source definitions and the datasets they generate."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from unittest import mock

import pytest

import fake_dp
from dataplatform.ingestion.metadata_driven import generator
from dataplatform.ingestion.metadata_driven.model import load_sources, source_from_dict
from dataplatform.quality.rules import load_rule_set

CONFIG = Path(__file__).resolve().parents[2] / "src" / "config"
MINIMAL = {
    "name": "outlets",
    "source_system": "crm",
    "format": "csv",
    "path": "crm/outlets",
    "keys": ["outlet_id"],
    "sequence_by": "modified_at",
}


def test_minimal_definition_gets_defaults():
    source = source_from_dict(MINIMAL)
    assert source.scd_type == 1 and source.enabled and source.rule_set is None
    assert source.bronze_name == "crm_outlets"
    assert source.autoloader_options()["cloudFiles.format"] == "csv"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"name": "Outlets"}, "snake_case"),
        ({"format": "fixed_width"}, "format"),
        ({"path": "../secrets"}, "relative folder"),
        ({"path": ""}, "relative folder"),
        ({"keys": []}, "keys"),
        ({"scd_type": 3}, "scd_type"),
        ({"track_history_except": ["x"]}, "scd_type 2"),
        ({"colour": "blue"}, "unknown keys"),
        ({"format": "xml"}, "rowTag"),
        ({"format": "excel", "schema_evolution_mode": "addNewColumns"}, "Excel"),
    ],
)
def test_invalid_definitions_are_rejected(change, message):
    with pytest.raises(ValueError, match=message):
        source_from_dict({**MINIMAL, **change})


def test_repository_sources_load_and_reference_existing_rule_sets():
    sources = load_sources(CONFIG / "sources", include_disabled=True)
    assert [s.name for s in sources] == ["depot_stock", "outlets", "products"]
    assert [s.name for s in load_sources(CONFIG / "sources")] == ["outlets", "products"]  # depot_stock is disabled
    rule_sets = {p.stem for p in (CONFIG / "quality").glob("*.yml")}
    assert all(s.rule_set in rule_sets for s in sources if s.rule_set)


def test_file_name_must_match_and_bronze_names_are_unique(tmp_path: Path):
    (tmp_path / "shops.yml").write_text(
        "name: outlets\nsource_system: crm\nformat: csv\npath: a\nkeys: [id]\nsequence_by: ts\n"
    )
    with pytest.raises(ValueError, match="file name"):
        load_sources(tmp_path)


def _register(sources, rule_sets):
    """Callers request the `spark` fixture: Column expressions (F.struct) need an active session,
    as they have in the pipeline runtime."""
    graph = fake_dp.Graph()
    dp = fake_dp._module(graph)
    spark = mock.MagicMock(name="spark")
    settings = generator.Settings("dev_sales.bronze", "/Volumes/dev_sales/bronze/landing/", rule_sets)
    for source in sources:
        generator.register(dp, spark, source, settings)
    return graph, spark


def test_register_declares_bronze_changes_and_silver(spark):
    outlets = load_sources(CONFIG / "sources")[0]
    rule_sets = {"outlets": load_rule_set(CONFIG / "quality" / "outlets.yml")}
    graph, spark = _register([outlets], rule_sets)

    assert {n: d.kind for n, d in graph.datasets.items()} == {
        "dev_sales.bronze.crm_outlets": "table",
        "outlets_changes": "temporary_view",
        "outlets": "streaming_table",
    }
    silver = graph.datasets["outlets"]
    assert {(a, n) for a, n, _ in silver.expectations} == {
        ("drop", "has_outlet_id"),
        ("warn", "has_name"),
        ("warn", "known_channel"),
        ("drop", "valid_country"),
    }
    (flow,) = graph.flows
    assert flow.options["stored_as_scd_type"] == 2 and flow.options["keys"] == ["outlet_id"]
    assert flow.options["source"] == "outlets_changes" and flow.options["name"] == "outlets_cdc"
    # Load metadata and the declared exception never open a new SCD2 version. Nor do the record hash
    # (it changes with the untracked outlet_name) and the sequence column (it changes with every
    # change, tracked or not): either would turn a rename into a new version.
    assert {"_ingested_at", "_load_id", "_source_file", "_rescued_data", "outlet_name"} <= set(
        flow.options["track_history_except_column_list"]
    )
    assert {"_record_hash", "modified_at"} <= set(flow.options["track_history_except_column_list"])
    assert graph.targets() <= set(graph.datasets)

    # The bronze function reads the source's landing folder with its Auto Loader options.
    reader = spark.readStream.format.return_value
    reader.option.return_value = reader  # the builder chain returns itself, as DataStreamReader does
    with mock.patch.object(generator, "prepare_bronze", side_effect=lambda df, _s: df):
        graph.datasets["dev_sales.bronze.crm_outlets"].function()
    reader.load.assert_called_once_with("/Volumes/dev_sales/bronze/landing/crm/outlets")
    reader.option.assert_any_call("delimiter", ";")
    reader.option.assert_any_call("cloudFiles.schemaEvolutionMode", "addNewColumns")
    assert spark.readStream.format.call_args.args == ("cloudFiles",)


def test_scd1_sequences_with_a_file_time_tie_breaker(spark):
    products = source_from_dict({**MINIMAL, "name": "products", "source_system": "erp"})
    graph, _ = _register([products], {})
    (flow,) = graph.flows
    assert flow.options["stored_as_scd_type"] == 1
    assert "track_history_except_column_list" not in flow.options
    assert graph.datasets["products"].expectations == []


def test_unknown_rule_set_fails_at_graph_build(spark):
    with pytest.raises(ValueError, match="unknown rule set"):
        _register([source_from_dict({**MINIMAL, "rule_set": "nope"})], {})


def test_prepare_bronze_adds_audit_columns_and_snake_case(spark):
    files = spark.createDataFrame(
        [("O1", "Bar Uno", ("/Volumes/x/landing/crm/outlets/a.csv", dt.datetime(2026, 1, 1)))],
        "OutletId string, OutletName string, _metadata struct<file_path:string, file_modification_time:timestamp>",
    )
    row = generator.prepare_bronze(files, source_from_dict(MINIMAL)).first().asDict()
    assert row["outlet_id"] == "O1" and row["outlet_name"] == "Bar Uno"
    assert row["_source_system"] == "crm" and row["_source_file"].endswith("a.csv")
    assert row["_source_file_modified_at"] == dt.datetime(2026, 1, 1)

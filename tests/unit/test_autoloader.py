"""dataplatform.ingestion.autoloader: reader options per format, without a workspace."""

from __future__ import annotations

import types

import pytest

from dataplatform.common.config import MissingSettingError
from dataplatform.ingestion import autoloader


class _Reader:
    """Records the calls a DataStreamReader receives."""

    def __init__(self):
        self.format_name = None
        self.options: dict[str, str] = {}
        self.loaded = None

    def format(self, name):
        self.format_name = name
        return self

    def option(self, key, value):
        self.options[key] = value
        return self

    def options(self, **kwargs):  # pragma: no cover - not used by the library
        raise AssertionError("use .option() so every option is recorded")

    def load(self, path):
        self.loaded = path
        return self


class _Spark:
    def __init__(self):
        self.readStream = _Reader()


def _read(fmt, **kwargs):
    spark = _Spark()
    autoloader.read_stream(spark, "/Volumes/dev_reference/landing/files/outlets", fmt, **kwargs)
    return spark.readStream


def test_csv_defaults():
    reader = _read("csv")
    assert reader.format_name == "cloudFiles"
    assert reader.options["cloudFiles.format"] == "csv"
    assert reader.options["header"] == "true"
    assert reader.options["cloudFiles.inferColumnTypes"] == "true"
    assert reader.loaded == "/Volumes/dev_reference/landing/files/outlets"


def test_schema_hints_and_evolution_mode():
    reader = _read("json", schema_hints="outlet_id STRING, opened_on DATE", schema_evolution_mode="rescue")
    assert reader.options["cloudFiles.schemaHints"] == "outlet_id STRING, opened_on DATE"
    assert reader.options["cloudFiles.schemaEvolutionMode"] == "rescue"


def test_caller_options_override_defaults():
    reader = _read("csv", options={"header": "false", "sep": ";"})
    assert reader.options["header"] == "false"
    assert reader.options["sep"] == ";"


def test_excel_requires_no_schema_evolution():
    reader = _read("excel", options={"dataAddress": "'Price list'!A1"})
    assert reader.options["cloudFiles.schemaEvolutionMode"] == "none"
    assert reader.options["headerRows"] == "1"
    with pytest.raises(ValueError, match="none"):
        _read("excel", schema_evolution_mode="addNewColumns")


def test_xml_needs_a_row_tag():
    assert _read("xml", options={"rowTag": "shipment"}).options["rowTag"] == "shipment"
    with pytest.raises(ValueError, match="rowTag"):
        _read("xml")


def test_schema_location_only_outside_pipelines():
    assert "cloudFiles.schemaLocation" not in _read("parquet").options
    reader = _read("parquet", schema_location="/Volumes/dev_reference/ops/checkpoints/outlets/schema")
    assert reader.options["cloudFiles.schemaLocation"].endswith("/schema")


def test_unknown_format_is_rejected():
    with pytest.raises(ValueError, match="orc2"):
        _read("orc2")


class _ConfSpark:
    """Pipeline configuration as `spark.conf` exposes it."""

    def __init__(self, values):
        self.conf = types.SimpleNamespace(get=lambda key, default=None: values.get(key, default))


def test_landing_path_joins_the_configured_root():
    spark = _ConfSpark({"landing_root": "/Volumes/dev_reference/landing/files/"})
    assert (
        autoloader.landing_path(spark, "s01/order_lines_csv")
        == "/Volumes/dev_reference/landing/files/s01/order_lines_csv"
    )


def test_landing_path_needs_landing_root():
    with pytest.raises(MissingSettingError, match="'landing_root'"):
        autoloader.landing_path(_ConfSpark({}), "s01/order_lines_csv")


def test_file_events_are_on_unless_the_pipeline_turns_them_off():
    assert autoloader.file_event_options(_ConfSpark({})) == {"cloudFiles.useManagedFileEvents": "true"}
    assert autoloader.file_event_options(_ConfSpark({"use_managed_file_events": "true"})) == {
        "cloudFiles.useManagedFileEvents": "true"
    }
    assert autoloader.file_event_options(_ConfSpark({"use_managed_file_events": "False"})) == {}

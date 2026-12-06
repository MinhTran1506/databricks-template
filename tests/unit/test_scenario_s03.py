"""Scenario 3 (src/pipelines/s03_saas_api): raw API records in bronze, typed orders in silver."""

from __future__ import annotations

import decimal
import json
from pathlib import Path

import pytest

import fake_dp

PIPELINE_ROOT = Path(__file__).resolve().parents[2] / "src" / "pipelines" / "s03_saas_api"

CONFIGURATION = {
    "bronze_schema": "bronze_api",
    "secret_scope": "keyvault",
    "api_token_key": "orders-api-token",
    "api_base_url": "https://api.example.com/v1",
    "api_orders_path": "/orders",
    "api_records_path": "data",
    "api_pagination": '{"type": "cursor", "cursor_param": "cursor", "cursor_path": "next_cursor"}',
    "api_since_param": "updated_since",
    "api_requests_per_second": "2",
}


@pytest.fixture(scope="module")
def orders(scenario_module):
    return scenario_module("s03_saas_api", "orders")


RECORDS = [
    json.dumps(
        {
            "id": "A-1",
            "outlet_id": "O001",
            "status": "confirmed",
            "currency": "eur",
            "total_amount": "125.50",
            "created_at": "2026-01-05T08:00:00Z",
            "updated_at": "2026-01-05T09:30:00Z",
            "channel": "portal",  # a field silver does not know yet stays in bronze's raw record
        }
    ),
    json.dumps(
        {
            "id": " A-2 ",
            "outlet_id": "O002",
            "status": "CANCELLED",
            "currency": "GBP",
            "total_amount": 80,
            "created_at": "2026-01-05T08:10:00Z",
            "updated_at": "2026-01-05T08:15:00+01:00",
        }
    ),
    "not json",
]


def test_records_become_typed_orders_and_keep_the_audit_columns(spark, orders):
    bronze = spark.createDataFrame(
        [(record, "api") for record in RECORDS],
        "record STRING, _source_system STRING",
    )
    parsed = orders.parse_orders(bronze)
    # Timestamps as text in the session time zone (UTC): collect() would convert to the laptop's zone.
    rows = {
        r.order_id: r
        for r in parsed.selectExpr("*", "date_format(updated_at, 'yyyy-MM-dd HH:mm') AS updated").collect()
    }

    assert set(rows) == {"A-1", "A-2", None}  # the malformed record has no key: the view drops it
    first = rows["A-1"]
    assert (first.outlet_id, first.status, first.currency) == ("O001", "confirmed", "EUR")
    assert first.total_amount == decimal.Decimal("125.50")
    assert first.updated == "2026-01-05 09:30"
    assert rows["A-2"].status == "cancelled" and rows["A-2"].updated == "2026-01-05 07:15"  # +01:00 offset applied
    assert first._source_system == "api" and first.record.startswith("{")  # bronze columns follow


def test_pipeline_graph(orders):
    graph = fake_dp.load(PIPELINE_ROOT, CONFIGURATION)
    assert {name: d.kind for name, d in graph.datasets.items()} == {
        "bronze_api.s03_orders_api": "table",
        "s03_orders_parsed": "temporary_view",
        "s03_orders": "streaming_table",
    }
    view = graph.datasets["s03_orders_parsed"]
    assert {(action, name) for action, name, _ in view.expectations} == {
        ("drop", "has_order_id"),
        ("drop", "has_update_time"),
    }
    (flow,) = graph.flows
    assert (flow.kind, flow.target, flow.options["source"]) == ("auto_cdc", "s03_orders", "s03_orders_parsed")
    assert (flow.options["keys"], flow.options["sequence_by"], flow.options["stored_as_scd_type"]) == (
        ["order_id"],
        "updated_at",
        1,
    )
    assert graph.conf_keys == set(CONFIGURATION)


def test_bundle_pagination_setting_is_valid():
    """A wrong pagination block only fails on the first update, after deploy: build it here."""
    import yaml

    from dataplatform.ingestion.rest.pagination import Cursor, from_config

    resource = PIPELINE_ROOT.parents[2] / "bundles" / "reference-sources" / "resources" / "s03_api.pipeline.yml"
    pipeline = yaml.safe_load(resource.read_text(encoding="utf-8"))["resources"]["pipelines"]["reference_s03_api"]
    assert isinstance(from_config(json.loads(pipeline["configuration"]["api_pagination"])), Cursor)

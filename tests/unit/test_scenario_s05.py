"""s05_cdc_scd: walking daily snapshot folders for AUTO CDC FROM SNAPSHOT."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

import fake_dp
from dataplatform.common.audit import AUDIT_COLUMNS

PIPELINE_ROOT = Path(__file__).resolve().parents[2] / "src" / "pipelines" / "s05_cdc_scd"

DAY1, DAY2, DAY3 = dt.date(2026, 1, 5), dt.date(2026, 1, 6), dt.date(2026, 1, 7)


@pytest.fixture(scope="module")
def snapshots(scenario_module):
    return scenario_module("s05_cdc_scd", "snapshots")


def test_next_snapshot_walks_versions_oldest_first(snapshots):
    available = [DAY2, DAY1, DAY3]  # folder listing order is not guaranteed
    assert snapshots.version_of(DAY1) == 20260105
    assert snapshots.next_snapshot(available, None) == DAY1
    assert snapshots.next_snapshot(available, 20260105) == DAY2
    assert snapshots.next_snapshot(available, 20260106) == DAY3
    assert snapshots.next_snapshot(available, 20260107) is None  # caught up: the flow stops
    assert snapshots.next_snapshot([], None) is None


def test_snapshots_are_read_from_partition_folders(spark, snapshots, job_module, tmp_path):
    seed = job_module("seed_reference_data")
    seed.write_files(tmp_path.as_posix(), [f for f in seed.seed_files(2) if "product_snapshots" in f.path])
    root = (tmp_path / "s05" / "product_snapshots").as_posix()

    assert snapshots.available_snapshots(spark, root) == [DAY1, DAY2]
    day2 = snapshots.read_snapshot(spark, root, DAY2)
    skus = {row.sku for row in day2.collect()}
    assert "SKU-STOUT-12" not in skus and "SKU-RADLER-24" in skus  # delisted / launched
    assert "snapshot_date" not in day2.columns  # the version is not a column of the product
    assert day2.first()["_source_file"].endswith("products.parquet")


CONFIGURATION = {
    "landing_root": "/Volumes/test_reference/landing/files",
    "bronze_schema": "bronze_erp",
    "use_managed_file_events": "true",
}


@pytest.fixture(scope="module")
def graph():
    return fake_dp.load(PIPELINE_ROOT, CONFIGURATION)


def test_customer_flows_apply_deletes_in_change_order(graph):
    flows = {flow.target: flow.options for flow in graph.flows}
    current, history = flows["s05_customers_current"], flows["s05_customers_history"]
    assert current["source"] == history["source"] == "s05_customer_cdc_feed"
    assert current["keys"] == history["keys"] == ["customer_id"]
    assert (current["stored_as_scd_type"], history["stored_as_scd_type"]) == (1, 2)
    for options in (current, history):
        assert "op" in options["except_column_list"]  # the change type is not a customer attribute
        assert options["apply_as_deletes"] is not None
        assert options["sequence_by"] is not None  # struct(changed_at, change_seq): ties are ordered


def test_customer_history_ignores_load_columns(graph):
    history = next(f.options for f in graph.flows if f.target == "s05_customers_history")
    untracked = set(history["track_history_except_column_list"])
    # A reload or a new sequence value alone must not open a new version.
    assert set(AUDIT_COLUMNS) | {"changed_at", "change_seq"} <= untracked
    assert {"customer_name", "segment", "country_code", "credit_limit"}.isdisjoint(untracked)


def test_cdc_feeds_skip_rows_that_cannot_be_ordered(graph):
    bronze = graph.datasets["bronze_erp.s05_customer_changes"]
    assert {name for _, name, _ in bronze.expectations} == {"has_customer_id", "has_change_time"}
    assert {action for action, _, _ in bronze.expectations} == {"warn"}  # bronze keeps every row


def test_product_snapshots_keep_history_per_sku(graph):
    (snapshot,) = [f for f in graph.flows if f.kind == "auto_cdc_from_snapshot"]
    assert snapshot.options["keys"] == ["sku"]
    assert snapshot.options["stored_as_scd_type"] == 2
    assert callable(snapshot.options["source"])  # replays snapshot folders, oldest first

"""s06_silver: cleansing of the s01 order lines, and what the orders rule set does with the seed data."""

from __future__ import annotations

import datetime as dt
import decimal
from pathlib import Path

import pytest

import fake_dp
from dataplatform.quality import quarantine, rules

REPO_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_ROOT = REPO_ROOT / "src" / "pipelines" / "s06_silver"
# Bronze as s01 declares it (schema hints), before the column added by the second seed batch.
BRONZE_SCHEMA = (
    "OrderID STRING, LineNumber INT, OutletID STRING, SKU STRING, OrderDate DATE, QuantityCases INT, "
    "NetAmount DECIMAL(12,2), Currency STRING, ModifiedAt TIMESTAMP"
)


@pytest.fixture(scope="module")
def cleansing(scenario_module):
    return scenario_module("s06_silver", "cleansing")


def test_cleansing_names_trims_and_conforms(spark, cleansing):
    bronze = spark.createDataFrame(
        [(" SO-1 ", 1, "  ", "SKU-LAGER-24 ", dt.date(2026, 1, 5), 3, decimal.Decimal("54.00"), "eur ", None)],
        BRONZE_SCHEMA,
    )
    (row,) = cleansing.cleanse_order_lines(bronze).collect()
    assert row.asDict() == {
        "order_id": "SO-1",
        "line_number": 1,
        "outlet_id": None,  # blank is missing, so has_outlet catches it
        "sku": "SKU-LAGER-24",
        "order_date": dt.date(2026, 1, 5),
        "quantity_cases": 3,
        "net_amount": decimal.Decimal("54.00"),
        "currency": "EUR",
        "modified_at": None,
        "promotion_code": None,  # added before the source sends it: silver's schema does not move
    }


def test_cleansing_keeps_technical_columns_and_new_source_columns(spark, cleansing):
    bronze = spark.createDataFrame(
        [("SO-1", "PROMO-NY", "{}", dt.datetime(2026, 1, 6, 7, 45))],
        "OrderID STRING, PromotionCode STRING, _rescued_data STRING, _source_file_modified_at TIMESTAMP",
    )
    cleansed = cleansing.cleanse_order_lines(bronze)
    assert {"_rescued_data", "_source_file_modified_at"} <= set(cleansed.columns)
    assert cleansed.first()["promotion_code"] == "PROMO-NY"


def test_seed_order_lines_are_split_as_the_rule_set_intends(spark, cleansing, job_module, tmp_path):
    seed = job_module("seed_reference_data")
    seed.write_files(tmp_path.as_posix(), [f for f in seed.seed_files(1) if "order_lines_csv" in f.path])
    bronze = spark.read.csv(
        (tmp_path / "s01" / "order_lines_csv").as_posix(), schema=BRONZE_SCHEMA, header=True, sep=";"
    )
    orders = rules.load_rule_set(REPO_ROOT / "src" / "config" / "quality" / "orders.yml")

    valid, invalid = quarantine.split(cleansing.cleanse_order_lines(bronze), orders)

    reasons = {row.order_id: set(row._failed_rules) for row in invalid.collect()}
    assert reasons == {"SO-1005": {"has_outlet"}, "SO-1006": {"positive_quantity"}, "SO-1008": {"positive_quantity"}}
    assert "SO-1007" in {row.order_id for row in valid.collect()}  # CHF only warns: kept, counted


CONFIGURATION = {"bronze_schema": "bronze_files", "config_root": (REPO_ROOT / "src/config").as_posix()}


def test_order_lines_are_applied_by_key_in_change_order():
    graph = fake_dp.load(PIPELINE_ROOT, CONFIGURATION)
    (flow,) = graph.flows
    assert (flow.kind, flow.target, flow.options["source"]) == ("auto_cdc", "s06_order_lines", "s06_order_lines_typed")
    assert flow.options["keys"] == ["order_id", "line_number"]
    assert flow.options["stored_as_scd_type"] == 1
    assert "_rescued_data" in flow.options["except_column_list"]  # diagnostics stay in bronze and quarantine
    target = graph.datasets["s06_order_lines"]
    assert target.options["table_properties"]["delta.enableRowTracking"] == "true"

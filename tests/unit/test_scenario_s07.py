"""s07_gold: surrogate keys, SCD2 and late-arriving dimensions, and the order line facts."""

from __future__ import annotations

import datetime as dt
import decimal
from pathlib import Path

import pytest
from pyspark.sql import functions as F
from pyspark.sql.types import TimestampType

import fake_dp

PIPELINE_ROOT = Path(__file__).resolve().parents[2] / "src" / "pipelines" / "s07_gold"
OUTLET_HISTORY = (
    "outlet_id STRING, outlet_name STRING, channel STRING, country_code STRING, customer_id STRING, "
    "__START_AT STRING, __END_AT STRING"
)
PRODUCT_HISTORY = (
    "sku STRING, product_name STRING, brand STRING, category STRING, pack STRING, pack_volume_l DOUBLE, "
    "abv_percent DOUBLE, __START_AT INT, __END_AT INT"
)
ORDER_LINES = (
    "order_id STRING, line_number INT, outlet_id STRING, sku STRING, order_date DATE, quantity_cases INT, "
    "net_amount DECIMAL(12,2), currency STRING, modified_at TIMESTAMP, promotion_code STRING"
)
# Timestamps travel as text and are cast inside Spark (session time zone UTC): collect() converts
# timestamps through the local time zone, which fails on Windows for 1900 and 9999.
JAN2, JAN6 = "2026-01-02 08:00:00", "2026-01-06 08:00:00"


def _history(spark, rows):
    df = spark.createDataFrame(rows, OUTLET_HISTORY)
    return df.withColumns({c: F.col(c).cast("timestamp") for c in ("__START_AT", "__END_AT")})


def _collect(df):
    """Rows with every timestamp column as `yyyy-MM-dd HH:mm:ss` text."""
    text = [
        F.date_format(f.name, "yyyy-MM-dd HH:mm:ss").alias(f.name) if isinstance(f.dataType, TimestampType) else f.name
        for f in df.schema
    ]
    return df.select(*text).collect()


@pytest.fixture(scope="module")
def keys(scenario_module):
    return scenario_module("s07_gold", "keys")


@pytest.fixture(scope="module")
def star(scenario_module):
    return scenario_module("s07_gold", "star")


@pytest.fixture(scope="module")
def outlet_history(spark):
    return _history(
        spark,
        [
            ("O003", "QuickMart Leeds", "off_trade", "GB", "C003", JAN2, JAN6),
            ("O003", "QuickMart Leeds", "e_commerce", "GB", "C003", JAN6, None),
        ],
    )


def _order(spark, *lines):
    rows = [
        (f"SO-{i}", 1, outlet, sku, day, 2, decimal.Decimal("10.00"), "EUR", None, None)
        for i, (outlet, sku, day) in enumerate(lines)
    ]
    return spark.createDataFrame(rows, ORDER_LINES)


def test_hash_keys_are_deterministic_and_null_means_unknown(spark, keys):
    df = spark.createDataFrame([("O1", 1), ("O1", 1), ("O2", 1), (None, None)], "id STRING, n INT")
    values = [row.k for row in df.select(keys.hash_key("id", "n").alias("k")).collect()]
    assert values[0] == values[1] != values[2]
    assert values[3] == keys.UNKNOWN_KEY
    swapped = spark.createDataFrame([("1", "O1")], "a STRING, b STRING").select(keys.hash_key("a", "b").alias("k"))
    assert (
        swapped.first().k
        != spark.createDataFrame([("O1", "1")], "a STRING, b STRING")
        .select(keys.hash_key("a", "b").alias("k"))
        .first()
        .k
    )


def test_outlet_dimension_versions_inferred_and_unknown_members(spark, star, outlet_history):
    earliest, open_end = star.EARLIEST, star.OPEN_END
    orders = _order(spark, ("O003", "SKU-1", dt.date(2026, 1, 5)), ("O005", "SKU-1", dt.date(2026, 1, 5)))
    dim = {(r.outlet_id, r.channel): r for r in _collect(star.dim_outlet(outlet_history, orders))}

    first, second = dim[("O003", "off_trade")], dim[("O003", "e_commerce")]
    assert first.valid_from == earliest  # facts dated before the first recorded change still match
    assert (first.valid_to, second.valid_from, second.valid_to) == (JAN6, JAN6, open_end)
    assert (first.is_current, second.is_current) == (False, True)
    assert first.outlet_key != second.outlet_key  # one key per version

    inferred = dim[("O005", "Unknown")]  # ordered before the ERP sent the outlet
    assert (inferred.is_inferred, inferred.valid_from, inferred.valid_to) == (True, earliest, open_end)
    assert dim[(None, "Unknown")].outlet_key == -1  # target of facts that match no version

    # Once the outlet arrives, its first version takes the inferred member's key: facts keep their key.
    arrived = _history(spark, [("O005", "Harbour Club", "on_trade", "BE", "C001", JAN6, None)])
    (real,) = [
        r for r in _collect(star.dim_outlet(outlet_history.unionByName(arrived), orders)) if r.outlet_id == "O005"
    ]
    assert (real.outlet_key, real.channel, real.is_inferred) == (inferred.outlet_key, "on_trade", False)


def test_product_dimension_keeps_latest_attributes_per_sku(spark, star):
    history = spark.createDataFrame(
        [
            ("SKU-IPA-12", "Hop Trail IPA", "Hop Trail", "ipa", "12x44cl", 5.28, 6.2, 20260105, 20260106),
            ("SKU-IPA-12", "Hop Trail IPA", "Hop Trail", "ipa", "12x44cl", 5.28, 6.0, 20260106, None),
            ("SKU-STOUT-12", "Night Stout", "Night", "stout", "12x33cl", 3.96, 4.8, 20260105, 20260106),
        ],
        PRODUCT_HISTORY,
    )
    dim = {r.sku: r for r in star.dim_product(history, _order(spark, ("O1", "SKU-NEW", dt.date(2026, 1, 5)))).collect()}
    assert (dim["SKU-IPA-12"].abv_percent, dim["SKU-IPA-12"].is_active) == (6.0, True)
    assert dim["SKU-STOUT-12"].is_active is False  # delisted, kept for the facts that reference it
    assert dim["SKU-NEW"].is_inferred is True
    assert dim[None].product_key == -1


def test_facts_take_the_outlet_version_valid_on_the_order_date(spark, star, outlet_history):
    orders = _order(
        spark,
        ("O003", "SKU-IPA-12", dt.date(2026, 1, 6)),  # the change came at 08:00: the day starts on the old version
        ("O003", "SKU-IPA-12", dt.date(2026, 1, 7)),
        ("O005", "SKU-GONE", dt.date(2026, 1, 7)),
    )
    products = spark.createDataFrame(
        [("SKU-IPA-12", "Hop Trail IPA", "Hop Trail", "ipa", "12x44cl", 5.28, 6.0, 20260106, None)], PRODUCT_HISTORY
    )
    outlets, items = star.dim_outlet(outlet_history, orders), star.dim_product(products, orders)
    channel = {r.outlet_key: r.channel for r in _collect(outlets)}

    facts = sorted(_collect(star.order_line_facts(orders, outlets, items)), key=lambda r: r.order_id)

    assert [channel[f.outlet_key] for f in facts] == ["off_trade", "e_commerce", "Unknown"]
    assert facts[0].date_key == 20260106
    assert facts[0].volume_hl == pytest.approx(2 * 5.28 / 100)
    assert facts[2].product_key != -1  # SKU-GONE is an inferred product, not the unknown member


CONFIGURATION = {"silver_schema": "silver", "calendar_start": "2000-01-01", "calendar_end": "2035-12-31"}


def test_gold_datasets_are_materialized_views():
    graph = fake_dp.load(PIPELINE_ROOT, CONFIGURATION)
    assert {d.kind for d in graph.datasets.values()} == {"materialized_view"}
    assert graph.flows == []


def test_calendar_follows_iso_weeks(spark):
    text = (PIPELINE_ROOT / "transformations" / "dim_date.sql").read_text(encoding="utf-8")
    query = text[text.index("AS SELECT") + len("AS ") :].rstrip().rstrip(";")
    query = query.replace("${calendar_start}", "2024-12-28").replace("${calendar_end}", "2027-01-03")
    days = {row.date_key: row for row in spark.sql(query).collect()}

    assert len(days) == 737  # both ends included
    monday = days[20241230]  # belongs to ISO week 1 of 2025
    assert (monday.iso_year, monday.iso_week, monday.iso_day_of_week, monday.is_weekend) == (2025, 1, 1, False)
    assert (days[20270101].iso_year, days[20270101].iso_week) == (2026, 53)  # 2026 has 53 ISO weeks
    assert days[20260103].is_weekend and days[20260103].month_name == "January"

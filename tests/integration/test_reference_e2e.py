"""Table checks of the integration suite: the reference tables after each run of `reference_e2e`.

CI deploys bundles/reference to test and resets it, runs reference_e2e with seed_batches=1 and this module with
INTEGRATION_STAGE=1, then runs the job with seed_batches=2 (the next day's files) and this module with
INTEGRATION_STAGE=2. Every expected value is derived from the seed data (src/jobs/seed_reference_data.py) and the
code that processes it; the comment next to a value says why it holds. Fixtures: tests/integration/conftest.py.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from decimal import Decimal

import pytest

pytestmark = pytest.mark.integration


def _at[T](stage: int, after_batch_1: T, after_batch_2: T) -> T:
    """The value expected after seed batch 1, or after batches 1 and 2."""
    return after_batch_1 if stage == 1 else after_batch_2


def _ts(day: int, hour: int, minute: int = 0) -> dt.datetime:
    """A January 2026 time in UTC: the seed writes UTC times and the warehouse returns tz-aware UTC values."""
    return dt.datetime(2026, 1, day, hour, minute, tzinfo=dt.UTC)


def _tuples(rows: list[dict[str, object]], *names: str) -> list[tuple]:
    return [tuple(row[name] for name in names) for row in rows]


def _columns(warehouse, catalog: str, schema: str, name: str) -> set[str]:
    rows = warehouse.query(
        f"SELECT lower(column_name) AS name FROM {catalog}.information_schema.columns "
        "WHERE table_schema = :schema AND table_name = :name",
        {"schema": schema, "name": name},
    )
    return {row["name"] for row in rows}


@pytest.fixture
def table(catalog: str, schemas: dict[str, str]) -> Callable[[str, str], str]:
    """`table("silver", "s06_order_lines")` -> `<catalog>.<silver schema>.s06_order_lines`."""
    return lambda layer, name: f"{catalog}.{schemas[layer]}.{name}"


# Bronze appends every row it receives: (rows after batch 1, rows after batches 1 and 2).
BRONZE_ROWS = {
    ("bronze_files", "s01_order_lines_csv"): (9, 13),  # 9 day-1 lines, then 4 day-2 lines
    ("bronze_files", "s01_price_list_json"): (4, 5),  # 4 list prices, then the new LAGER price
    ("bronze_files", "s01_shipments_parquet"): (2, 4),  # SH-5001/5002, then SH-5003/5004
    ("bronze_files", "s01_promotions_xml"): (2, 3),  # one row per <promotion>: NY and ZERO, then CIDER
    ("bronze_erp", "s05_customer_changes"): (6, 11),  # 6 + 5 changes; the bronze expectations only warn
    ("bronze_erp", "s05_outlet_changes"): (4, 6),  # O001-O004, then the O003 update and O005
}


def test_bronze_row_counts_and_schema_evolution(warehouse, catalog, schemas, table, stage):
    counts = warehouse.query(
        " UNION ALL ".join(
            f"SELECT '{name}' AS dataset, count(*) AS row_count FROM {table(layer, name)}"
            for layer, name in BRONZE_ROWS
        )
    )
    assert {r["dataset"]: r["row_count"] for r in counts} == {
        name: _at(stage, *rows) for (_, name), rows in BRONZE_ROWS.items()
    }

    orders = table("bronze_files", "s01_order_lines_csv")
    (five,) = warehouse.query(
        f"SELECT QuantityCases AS cases, _rescued_data AS rescued FROM {orders} WHERE OrderID = 'SO-1008'"
    )
    # "five" does not fit the INT hint: the typed column is NULL and the text is kept in _rescued_data.
    assert five["cases"] is None and "five" in five["rescued"]
    # addNewColumns: PromotionCode, sent from the day-2 file on, becomes a bronze column.
    order_columns = _columns(warehouse, catalog, schemas["bronze_files"], "s01_order_lines_csv")
    assert ("promotioncode" in order_columns) == (stage == 2)

    prices = table("bronze_files", "s01_price_list_json")
    # rescue mode: the day-2 field discount_pct never becomes a column, it lands in _rescued_data.
    assert "discount_pct" not in _columns(warehouse, catalog, schemas["bronze_files"], "s01_price_list_json")
    (rescued,) = warehouse.query(f"SELECT count_if(contains(_rescued_data, 'discount_pct')) AS n FROM {prices}")
    assert rescued["n"] == _at(stage, 0, 1)

    (shipped,) = warehouse.query(f"SELECT sum(cases) AS cases FROM {table('bronze_files', 's01_shipments_parquet')}")
    assert shipped["cases"] == _at(stage, 39, 57)  # 14 + 25, then + 6 + 12
    promotions = warehouse.query(f"SELECT name FROM {table('bronze_files', 's01_promotions_xml')}")
    assert {r["name"] for r in promotions} == {"New Year", "Dry January", *_at(stage, [], ["Cider Week"])}


def test_s06_silver_applies_the_correction_and_quarantines_dropped_lines(warehouse, table, stage):
    rows = warehouse.query(
        "SELECT order_id, line_number, quantity_cases, net_amount, currency, promotion_code, modified_at "
        f"FROM {table('silver', 's06_order_lines')}"
    )
    lines = {(r["order_id"], r["line_number"]): r for r in rows}
    assert len(lines) == len(rows)  # AUTO CDC SCD1: one row per (order_id, line_number)
    assert {key: r["quantity_cases"] for key, r in lines.items()} == {
        ("SO-1001", 1): 10,
        ("SO-1001", 2): 4,
        ("SO-1002", 1): _at(stage, 25, 20),  # 25 -> 20: the day-2 correction has the later modified_at
        ("SO-1003", 1): 6,
        ("SO-1004", 1): 3,  # outlet O005 is unknown until day 2: silver does not check the outlet master
        ("SO-1007", 1): 5,  # CHF breaks known_currency, which only warns
        **_at(stage, {}, {("SO-1009", 1): 12, ("SO-1010", 1): 8, ("SO-1011", 1): 10}),
    }
    correction = lines[("SO-1002", 1)]
    assert (correction["net_amount"], correction["modified_at"]) == _at(
        stage, (Decimal("450.00"), _ts(5, 9, 30)), (Decimal("360.00"), _ts(6, 7, 45))
    )
    assert lines[("SO-1007", 1)]["currency"] == "CHF"
    # promotion_code is NULL until the day-2 file sends it; its blank values (SO-1002, SO-1010) stay NULL.
    promoted = {key[0]: r["promotion_code"] for key, r in lines.items() if r["promotion_code"] is not None}
    assert promoted == _at(stage, {}, {"SO-1009": "PROMO-NY", "SO-1011": "PROMO-NY"})

    quarantined = warehouse.query(
        "SELECT order_id, array_join(array_sort(_failed_rules), ',') AS failed_rules, quantity_cases, "
        f"_rescued_data AS rescued FROM {table('silver', 's06_order_lines_quarantine')}"
    )
    # Drop and fail rules only (warn rules never quarantine). No day-2 line breaks one: the table does not grow.
    assert len(quarantined) == 3
    assert {r["order_id"]: r["failed_rules"] for r in quarantined} == {
        "SO-1005": "has_outlet",  # blank OutletID is NULL after cleansing
        "SO-1006": "positive_quantity",  # zero cases
        "SO-1008": "positive_quantity",  # "five": the NULL quantity fails `quantity_cases IS NOT NULL AND ...`
    }
    five = next(r for r in quarantined if r["order_id"] == "SO-1008")
    assert five["quantity_cases"] is None and "five" in five["rescued"]  # the rescued text is kept for diagnosis


def test_s05_customers_latest_state_and_history(warehouse, table, stage):
    current = warehouse.query(
        f"SELECT customer_id, segment, credit_limit FROM {table('silver', 's05_customers_current')}"
    )
    assert {r["customer_id"]: (r["segment"], r["credit_limit"]) for r in current} == _at(
        stage,
        # Day 1: the 12:00 (C002) and 15:00 (C001) updates are newer than the 08:00 inserts.
        {
            "C001": ("wholesale", 60000),
            "C002": ("key_account", 25000),
            "C003": ("retail", 5000),
            "C004": ("events", 10000),
        },
        # Day 2: C001's 10:00 change is older than the applied 15:00 one (ignored); C003 is deleted; C004's two
        # 09:30 changes are ordered by change_seq, so 12000 wins; C005 is new.
        {
            "C001": ("wholesale", 60000),
            "C002": ("key_account", 25000),
            "C004": ("key_account", 12000),
            "C005": ("travel_retail", 15000),
        },
    )

    history = warehouse.query(
        "SELECT customer_id, segment, credit_limit, __END_AT IS NULL AS is_current "
        f"FROM {table('silver', 's05_customers_history')} "
        "ORDER BY customer_id, __START_AT.changed_at, __START_AT.change_seq"
    )
    versions: dict[str, list[tuple]] = {}
    for customer_id, *version in _tuples(history, "customer_id", "segment", "credit_limit", "is_current"):
        versions.setdefault(customer_id, []).append(tuple(version))
    assert versions == {
        # SCD2 slots the late 10:00 change in between the 08:00 and 15:00 versions (customers_scd.py).
        "C001": [
            ("wholesale", 50000, False),
            *_at(stage, [], [("wholesale", 55000, False)]),
            ("wholesale", 60000, True),
        ],
        "C002": [("key_account", 20000, False), ("key_account", 25000, True)],
        # The delete closes C003's version. Its exact __END_AT (a struct) is not asserted, only that it is set.
        "C003": [("retail", 5000, stage == 1)],
        # Two tracked changes at 09:30 (segment, then credit_limit): two new versions, in change_seq order.
        "C004": [
            ("events", 10000, stage == 1),
            *_at(stage, [], [("key_account", 10000, False), ("key_account", 12000, True)]),
        ],
        **_at(stage, {}, {"C005": [("travel_retail", 15000, True)]}),
    }


def test_s05_outlet_history_and_product_snapshots(warehouse, table, stage):
    outlets = warehouse.query(
        "SELECT outlet_id, outlet_name, channel, __START_AT AS started, __END_AT AS ended "
        f"FROM {table('silver', 's05_outlets_history')} ORDER BY outlet_id, __START_AT"
    )
    jan2 = _ts(2, 8)  # the day-1 feed's changed_at; SEQUENCE BY changed_at makes it __START_AT
    assert _tuples(outlets, "outlet_id", "outlet_name", "channel", "started", "ended") == [
        ("O001", "The Anchor", "on_trade", jan2, None),
        ("O002", "Cafe Central", "on_trade", jan2, None),
        ("O003", "QuickMart Leeds", "off_trade", jan2, _at(stage, None, _ts(6, 8))),  # closed by the channel change
        *_at(stage, [], [("O003", "QuickMart Leeds", "e_commerce", _ts(6, 8), None)]),
        ("O004", "Festival Bar Tent", "on_trade", jan2, None),
        *_at(stage, [], [("O005", "Harbour Club", "on_trade", _ts(6, 8), None)]),  # the late outlet arrives
    ]

    products = warehouse.query(
        "SELECT sku, abv_percent, __START_AT AS started, __END_AT AS ended "
        f"FROM {table('silver', 's05_products_history')} ORDER BY sku, __START_AT"
    )
    versions = _tuples(products, "sku", "abv_percent", "started", "ended")
    # Delisted: missing from the 2026-01-06 snapshot, so its only version is closed. Only "closed" is asserted:
    # the code does not show which version AUTO CDC FROM SNAPSHOT writes as the __END_AT of a delete.
    stout = [(abv, started, ended is None) for sku, abv, started, ended in versions if sku == "SKU-STOUT-12"]
    assert stout == [(4.8, 20260105, stage == 1)]
    # Versions are yyyymmdd of the snapshot folder (utilities/snapshots.py).
    assert [v for v in versions if v[0] != "SKU-STOUT-12"] == [
        ("SKU-CIDER-6", 4.5, 20260105, None),
        ("SKU-IPA-12", 6.2, 20260105, _at(stage, None, 20260106)),  # reformulated: 6.2 closes where 6.0 opens
        *_at(stage, [], [("SKU-IPA-12", 6.0, 20260106, None)]),
        ("SKU-LAGER-24", 5.0, 20260105, None),
        *_at(stage, [], [("SKU-RADLER-24", 2.0, 20260106, None)]),  # launched in the day-2 snapshot
        ("SKU-ZERO-24", 0.0, 20260105, None),
    ]


def test_s07_gold_late_outlet_and_totals(warehouse, table, stage):
    facts, outlets = table("gold", "fact_order_lines"), table("gold", "dim_outlet")
    (late,) = warehouse.query(
        "SELECT o.outlet_id, o.outlet_name, o.channel, o.is_inferred, o.outlet_key, "
        "o.outlet_key = xxhash64(o.outlet_id, o.valid_from) AS keyed_by_id_and_valid_from, "
        f"o.valid_from = (SELECT min(valid_from) FROM {outlets}) AS valid_from_earliest "
        f"FROM {facts} AS f INNER JOIN {outlets} AS o ON f.outlet_key = o.outlet_key WHERE f.order_id = 'SO-1004'"
    )
    # Batch 1: the inferred member (text attributes "Unknown"); batch 2: O005's real first version.
    assert _tuples([late], "outlet_id", "outlet_name", "channel", "is_inferred") == [
        _at(stage, ("O005", "Unknown", "Unknown", True), ("O005", "Harbour Club", "on_trade", False))
    ]
    # Both are keyed hash(outlet_id, EARLIEST) (utilities/star.py), so the fact keeps its key when the outlet
    # arrives. EARLIEST is compared through min(valid_from), not as a literal: it is cast in the session time zone.
    assert late["outlet_key"] != -1 and late["keyed_by_id_and_valid_from"] and late["valid_from_earliest"]

    members = warehouse.query(f"SELECT outlet_id, channel, is_current, is_inferred, outlet_key FROM {outlets}")
    assert len(members) == _at(stage, 6, 7)  # versions + inferred O005 (batch 1 only) + the Unknown member
    assert set(_tuples(members, "outlet_id", "channel", "is_current", "is_inferred")) == {
        ("O001", "on_trade", True, False),
        ("O002", "on_trade", True, False),
        *_at(
            stage,
            [("O003", "off_trade", True, False)],
            [("O003", "off_trade", False, False), ("O003", "e_commerce", True, False)],
        ),
        ("O004", "on_trade", True, False),
        _at(stage, ("O005", "Unknown", True, True), ("O005", "on_trade", True, False)),
        (None, "Unknown", True, True),  # the Unknown member takes the inferred-member defaults
    }
    assert [r["outlet_key"] for r in members if r["outlet_id"] is None] == [-1]

    totals = warehouse.query(
        "SELECT currency, count(*) AS lines, sum(quantity_cases) AS cases, sum(net_amount) AS amount, "
        f"count_if(outlet_key = -1 OR product_key = -1) AS unknown_keys FROM {facts} GROUP BY currency"
    )
    # The silver lines per currency; no fact needs the Unknown member (every silver line has an outlet and a SKU).
    assert {r["currency"]: (r["lines"], r["cases"], r["amount"], r["unknown_keys"]) for r in totals} == _at(
        stage,
        {"EUR": (4, 42, Decimal("739.20"), 0), "GBP": (1, 6, Decimal("54.00"), 0), "CHF": (1, 5, Decimal("95.00"), 0)},
        {
            "EUR": (6, 59, Decimal("985.20"), 0),
            "GBP": (2, 14, Decimal("178.80"), 0),
            "CHF": (1, 5, Decimal("95.00"), 0),
        },
    )
    (volume,) = warehouse.query(f"SELECT sum(volume_hl) AS hl FROM {facts}")
    # cases x litres per case / 100. Batch 1: 0.792 + 0.2112 + 1.98 + 0.18 + 0.1584 + 0.396; batch 2: SO-1002 is
    # 1.584 instead of 1.98, plus 0.9504 (SO-1009), 0.4224 (SO-1010) and 0.792 (SO-1011).
    assert volume["hl"] == pytest.approx(_at(stage, 3.7176, 5.4864), abs=1e-6)

    daily = warehouse.query(
        "SELECT date_key, country_code, channel, brand, category, currency, order_lines, quantity_cases, net_amount "
        f"FROM {table('gold', 'agg_sales_daily')}"
    )
    lager, ipa = ("Golden", "lager"), ("Hop Trail", "ipa")
    names = ("date_key", "country_code", "channel", "brand", "category", "currency")
    assert set(_tuples(daily, *names, "order_lines", "quantity_cases", "net_amount")) == {
        (20260105, "BE", "on_trade", *lager, "EUR", 1, 10, Decimal("180.00")),  # SO-1001/1
        (20260105, "BE", "on_trade", *lager, "CHF", 1, 5, Decimal("95.00")),  # SO-1007 at O004
        (20260105, "GB", "off_trade", "Orchard", "cider", "GBP", 1, 6, Decimal("54.00")),  # SO-1003
        # SO-1002 at O002: 25 cases / 450.00, corrected on day 2 to 20 cases / 360.00.
        (20260105, "NL", "on_trade", *lager, "EUR", 1, _at(stage, 25, 20), _at(stage, Decimal(450), Decimal(360))),
        *_at(
            stage,
            [  # SO-1001/2, and SO-1004 under the inferred member's "Unknown" country and channel
                (20260105, "BE", "on_trade", *ipa, "EUR", 1, 4, Decimal("62.40")),
                (20260105, "Unknown", "Unknown", *ipa, "EUR", 1, 3, Decimal("46.80")),
            ],
            [  # O005 is BE on_trade now: SO-1004 joins SO-1001/2's group
                (20260105, "BE", "on_trade", *ipa, "EUR", 2, 7, Decimal("109.20")),
                (20260106, "BE", "on_trade", *lager, "EUR", 1, 12, Decimal("216.00")),  # SO-1009 at O005
                (20260106, "BE", "on_trade", "Golden", "non_alcoholic", "EUR", 1, 10, Decimal("120.00")),  # SO-1011
                # SO-1010: O003 changed channel at 08:00, so the order day starts on the off_trade version.
                (20260106, "GB", "off_trade", *ipa, "GBP", 1, 8, Decimal("124.80")),
            ],
        ),
    }


def test_s08_metadata_driven_outlets_and_products(warehouse, table, stage):
    bronze = warehouse.query(
        f"SELECT 'crm_outlets' AS dataset, count(*) AS row_count FROM {table('bronze_files', 'crm_outlets')} "
        f"UNION ALL SELECT 'erp_products', count(*) FROM {table('bronze_files', 'erp_products')}"
    )
    # Bronze keeps the rows the rule sets drop (O009, SKU-BROKEN): 5 + 3 outlets, 3 + 1 products.
    assert {r["dataset"]: r["row_count"] for r in bronze} == {
        "crm_outlets": _at(stage, 5, 8),
        "erp_products": _at(stage, 3, 4),
    }

    outlets = warehouse.query(
        "SELECT outlet_id, outlet_name, channel, __END_AT IS NULL AS is_current "
        f"FROM {table('silver', 'outlets')} ORDER BY outlet_id, __START_AT"
    )
    # O009 never reaches silver: "BEL" is not two letters, so valid_country drops it.
    assert _tuples(outlets, "outlet_id", "outlet_name", "channel", "is_current") == [
        ("O001", "The Anchor", "on_trade", True),
        # outlet_name is in track_history_except: the rename updates the current version in place (no new version).
        ("O002", _at(stage, "Cafe Central", "Café Central"), "on_trade", True),
        ("O003", "QuickMart Leeds", "off_trade", stage == 1),  # channel is tracked: the change closes this version
        *_at(stage, [], [("O003", "QuickMart Leeds", "e_commerce", True)]),  # and opens a new one
        ("O004", "Festival Bar Tent", "pop_up", True),  # unknown channel: known_channel only warns
        *_at(stage, [], [("O005", "Harbour Club", "on_trade", True)]),
    ]

    products = warehouse.query(f"SELECT sku, abv_percent FROM {table('silver', 'products')}")
    # SKU-BROKEN has pack_volume_l 0: positive_pack_volume drops it. SCD1: the newer IPA change replaces 6.2.
    assert len(products) == 2
    assert {r["sku"]: r["abv_percent"] for r in products} == {"SKU-LAGER-24": 5.0, "SKU-IPA-12": _at(stage, 6.2, 6.0)}


def test_sales_metrics_metric_view(warehouse, table, stage):
    view = table("gold", "sales_metrics")
    by_currency = warehouse.query(
        "SELECT currency, MEASURE(order_lines) AS order_lines, MEASURE(orders) AS orders, MEASURE(cases) AS cases, "
        f"MEASURE(net_amount) AS net_amount FROM {view} GROUP BY currency"
    )
    # The facts per currency (see the gold test); orders counts distinct order_id, and SO-1001 has two lines.
    assert {r["currency"]: (r["order_lines"], r["orders"], r["cases"], r["net_amount"]) for r in by_currency} == _at(
        stage,
        {"EUR": (4, 3, 42, Decimal("739.20")), "GBP": (1, 1, 6, Decimal("54.00")), "CHF": (1, 1, 5, Decimal("95.00"))},
        {
            "EUR": (6, 5, 59, Decimal("985.20")),
            "GBP": (2, 2, 14, Decimal("178.80")),
            "CHF": (1, 1, 5, Decimal("95.00")),
        },
    )
    by_outlet = warehouse.query(f"SELECT outlet, MEASURE(cases) AS cases FROM {view} GROUP BY outlet")
    # The name of the outlet version each fact points at: O005 is "Unknown" until its master data arrives.
    assert {r["outlet"]: r["cases"] for r in by_outlet} == _at(
        stage,
        {"The Anchor": 14, "Cafe Central": 25, "QuickMart Leeds": 6, "Festival Bar Tent": 5, "Unknown": 3},
        {"The Anchor": 14, "Cafe Central": 20, "QuickMart Leeds": 14, "Festival Bar Tent": 15, "Harbour Club": 15},
    )


def test_s09_backfill_logs_both_windows_and_rebuilds_them(warehouse, table, stage):
    # backfill_driver.py logs the target as qualified(catalog, gold, name): the dotted name for plain identifiers.
    target = table("gold", "s09_sales_by_outlet_day")
    logged = warehouse.query(
        f"SELECT window_start, window_end, run_id FROM {table('ops', 'backfill_log')} WHERE target = :target "
        "ORDER BY window_start",
        {"target": target},
    )
    # [2026-01-05, 2026-01-07) in windows of 1 day; restart=true redoes and logs both on every run, and the log's
    # MERGE updates a window's row instead of adding one. The run id is only checked to be present.
    assert _tuples(logged, "window_start", "window_end") == [
        (dt.date(2026, 1, 5), dt.date(2026, 1, 6)),
        (dt.date(2026, 1, 6), dt.date(2026, 1, 7)),
    ]
    assert all(r["run_id"] for r in logged)

    rows = warehouse.query(
        "SELECT order_date, outlet_id, country_code, channel, currency, order_lines, quantity_cases, net_amount "
        f"FROM {target}"
    )
    jan5, jan6 = dt.date(2026, 1, 5), dt.date(2026, 1, 6)
    expected = {
        (jan5, "O001", "BE", "on_trade", "EUR", 2, 14, Decimal("242.40")),  # SO-1001 lines 1 and 2
        # SO-1002, corrected on day 2; SO-1004 at O005 has the inferred member's attributes until O005 arrives.
        (jan5, "O002", "NL", "on_trade", "EUR", 1, _at(stage, 25, 20), _at(stage, Decimal(450), Decimal(360))),
        (jan5, "O003", "GB", "off_trade", "GBP", 1, 6, Decimal("54.00")),
        (jan5, "O004", "BE", "on_trade", "CHF", 1, 5, Decimal("95.00")),
        (jan5, "O005", *_at(stage, ("Unknown", "Unknown"), ("BE", "on_trade")), "EUR", 1, 3, Decimal("46.80")),
        # The 2026-01-06 window is empty after batch 1 and holds the three day-2 orders after batch 2.
        *_at(
            stage,
            [],
            [
                (jan6, "O003", "GB", "off_trade", "GBP", 1, 8, Decimal("124.80")),
                (jan6, "O004", "BE", "on_trade", "EUR", 1, 10, Decimal("120.00")),
                (jan6, "O005", "BE", "on_trade", "EUR", 1, 12, Decimal("216.00")),
            ],
        ),
    }
    columns = ("order_date", "outlet_id", "country_code", "channel", "currency")
    assert len(rows) == len(expected)  # one row per group: a window is replaced, never appended
    assert set(_tuples(rows, *columns, "order_lines", "quantity_cases", "net_amount")) == expected


def test_s05_merge_target_matches_the_auto_cdc_latest_state(warehouse, table, stage):
    merged, current = table("silver", "s05_customers_merged"), table("silver", "s05_customers_current")
    rows = warehouse.query(f"SELECT customer_id, segment, credit_limit, changed_at, change_seq FROM {merged}")
    assert len(rows) == len({r["customer_id"] for r in rows})  # latest_per_key: MERGE writes one row per customer
    assert {
        r["customer_id"]: tuple(r[c] for c in ("segment", "credit_limit", "changed_at", "change_seq")) for r in rows
    } == _at(
        stage,
        {  # the newest change per customer of the day-1 file
            "C001": ("wholesale", 60000, _ts(5, 15), 1),
            "C002": ("key_account", 25000, _ts(5, 12), 1),
            "C003": ("retail", 5000, _ts(5, 8), 1),
            "C004": ("events", 10000, _ts(5, 8), 1),
        },
        {
            "C001": ("wholesale", 60000, _ts(5, 15), 1),  # the day-2 10:00 change is older: the order guard skips it
            "C002": ("key_account", 25000, _ts(5, 12), 1),
            # C003: the newer delete removes it. C004: both changes at 09:30, change_seq 2 is the newest.
            "C004": ("key_account", 12000, _ts(6, 9, 30), 2),
            "C005": ("travel_retail", 15000, _ts(6, 10), 1),
        },
    )
    # The imperative MERGE and the declarative AUTO CDC (SCD1) reach the same state from the same files.
    columns = "customer_id, customer_name, segment, country_code, credit_limit"
    (difference,) = warehouse.query(
        f"SELECT count(*) AS n FROM ((SELECT {columns} FROM {merged} EXCEPT SELECT {columns} FROM {current}) "
        f"UNION ALL (SELECT {columns} FROM {current} EXCEPT SELECT {columns} FROM {merged})) AS difference"
    )
    assert difference["n"] == 0

"""The shipped rule sets (src/config/quality) classify sample rows as their authors intended.

Each case is a row and the rules it must violate. A rule set change that silently stops catching a
known-bad row (or starts rejecting a good one) fails here, before it reaches a pipeline.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from dataplatform.quality import quarantine, rules

QUALITY = Path(__file__).resolve().parents[2] / "src" / "config" / "quality"
TODAY = dt.date.today()

CASES = {
    "orders": (
        "order_id string, line_number int, outlet_id string, quantity_cases int, currency string, order_date date",
        [
            (("SO-1", 1, "OUT-1", 10, "EUR", dt.date(2026, 1, 5)), set()),
            ((None, 1, "OUT-1", 10, "EUR", dt.date(2026, 1, 5)), {"has_order_key"}),
            (("SO-1", None, "OUT-1", 10, "EUR", dt.date(2026, 1, 5)), {"has_order_key"}),
            (("SO-2", 1, None, 10, "EUR", dt.date(2026, 1, 5)), {"has_outlet"}),
            (("SO-3", 1, "OUT-1", 0, "EUR", dt.date(2026, 1, 5)), {"positive_quantity"}),
            (("SO-4", 1, "OUT-1", None, "EUR", dt.date(2026, 1, 5)), {"positive_quantity"}),
            (("SO-5", 1, "OUT-1", 3, "JPY", dt.date(2026, 1, 5)), {"known_currency"}),
            (("SO-6", 1, "OUT-1", 3, "EUR", dt.date(1999, 12, 31)), {"plausible_order_date"}),
            (("SO-7", 1, "OUT-1", 3, "EUR", TODAY + dt.timedelta(days=30)), {"plausible_order_date"}),
        ],
    ),
    "outlets": (
        "outlet_id string, outlet_name string, channel string, country_code string",
        [
            (("OUT-1", "Corner Pub", "on_trade", "NL"), set()),
            ((None, "Corner Pub", "on_trade", "NL"), {"has_outlet_id"}),
            (("OUT-2", "  ", "off_trade", "BE"), {"has_name"}),
            (("OUT-3", "Shop", "vending", "BE"), {"known_channel"}),
            (("OUT-4", "Shop", "off_trade", "BEL"), {"valid_country"}),
            (("OUT-5", "Shop", "off_trade", None), {"valid_country"}),
        ],
    ),
    "products": (
        "sku string, pack_volume_l double, abv_percent double",
        [
            (("SKU-1", 7.92, 5.0), set()),
            (("SKU-2", 7.92, None), set()),
            ((None, 7.92, 5.0), {"has_sku"}),
            (("SKU-3", 0.0, 5.0), {"positive_pack_volume"}),
            (("SKU-4", 7.92, 85.0), {"plausible_abv"}),
        ],
    ),
}


def test_every_rule_set_has_cases():
    assert {p.stem for p in QUALITY.glob("*.yml")} == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_rule_set_verdicts(spark, name):
    rule_set = rules.load_rule_set(QUALITY / f"{name}.yml")
    schema, cases = CASES[name]
    df = spark.createDataFrame([row for row, _ in cases], schema)
    verdicts = quarantine.evaluate(df, rule_set).collect()
    for (row, expected), verdict in zip(cases, verdicts, strict=True):
        failed = {rule.name for rule in rule_set.rules if not verdict[f"_dq_{rule.name}"]}
        assert failed == expected, f"{name}: row {row} violated {failed or 'nothing'}, expected {expected or 'nothing'}"


@pytest.mark.parametrize("name", sorted(CASES))
def test_every_rule_is_exercised(name):
    """Each rule has at least one case that violates it, so a broken constraint cannot go unnoticed."""
    rule_set = rules.load_rule_set(QUALITY / f"{name}.yml")
    covered = set().union(*(expected for _, expected in CASES[name][1]))
    assert {r.name for r in rule_set.rules} == covered

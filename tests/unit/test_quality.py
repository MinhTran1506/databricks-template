"""dataplatform.quality: rule sets, pipeline wiring, quarantine split, event-log parsing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pyspark.sql import functions as F

import fake_dp
from dataplatform.quality import event_log, quarantine, rules

RULE_SET = rules.RuleSet(
    name="orders",
    rules=(
        rules.Rule("has_key", "order_id IS NOT NULL", "drop"),
        rules.Rule("positive_quantity", "quantity IS NOT NULL AND quantity > 0", "drop"),
        rules.Rule("known_currency", "currency IN ('EUR', 'USD')", "warn"),
        rules.Rule("sane_date", "order_date >= DATE'2000-01-01'", "fail"),
    ),
)


def test_expectations_by_action():
    assert RULE_SET.expectations("drop") == {
        "has_key": "order_id IS NOT NULL",
        "positive_quantity": "quantity IS NOT NULL AND quantity > 0",
    }
    assert RULE_SET.expectations("warn") == {"known_currency": "currency IN ('EUR', 'USD')"}


def test_rule_set_from_dict_validates():
    good = {"name": "x", "rules": [{"name": "a", "constraint": "a > 0", "action": "warn"}]}
    assert rules.rule_set_from_dict(good).rules[0].action == "warn"
    with pytest.raises(ValueError, match="action"):
        rules.rule_set_from_dict({"name": "x", "rules": [{"name": "a", "constraint": "a > 0", "action": "block"}]})
    with pytest.raises(ValueError, match="twice"):
        rules.rule_set_from_dict(
            {"name": "x", "rules": [{"name": "a", "constraint": "1=1", "action": "warn"}] * 2},
        )
    with pytest.raises(ValueError, match="no rules"):
        rules.rule_set_from_dict({"name": "x", "rules": []})


def test_load_rule_set_reads_yaml(tmp_path: Path):
    path = tmp_path / "orders.yml"
    path.write_text("name: orders\nrules:\n  - name: has_key\n    constraint: id IS NOT NULL\n    action: drop\n")
    assert rules.load_rule_set(path).expectations("drop") == {"has_key": "id IS NOT NULL"}


def test_apply_stacks_the_expectation_decorators():
    graph = fake_dp.Graph()
    dp = fake_dp._module(graph)

    @dp.table(name="orders")
    @rules.apply(dp, RULE_SET)
    def orders():
        return None

    actions = sorted((a, n) for a, n, _ in graph.datasets["orders"].expectations)
    assert actions == [
        ("drop", "has_key"),
        ("drop", "positive_quantity"),
        ("fail", "sane_date"),
        ("warn", "known_currency"),
    ]


def test_streaming_table_arguments():
    kwargs = rules.streaming_table_expectations(RULE_SET)
    assert set(kwargs) == {"expect_all", "expect_all_or_drop", "expect_all_or_fail"}
    assert kwargs["expect_all_or_fail"] == {"sane_date": "order_date >= DATE'2000-01-01'"}
    only_warn = rules.RuleSet("w", (rules.Rule("a", "a > 0", "warn"),))
    assert rules.streaming_table_expectations(only_warn) == {"expect_all": {"a": "a > 0"}}


def _orders(spark):
    return spark.createDataFrame(
        [
            (1, 5, "EUR", "2026-01-01"),
            (None, 5, "EUR", "2026-01-01"),
            (3, 0, "CHF", "2026-01-01"),
            (4, None, "USD", "2026-01-01"),
        ],
        "order_id int, quantity int, currency string, order_date string",
    ).withColumn("order_date", F.to_date("order_date"))


def test_split_separates_dropped_rows_with_reasons(spark):
    valid, invalid = quarantine.split(_orders(spark), RULE_SET)
    assert [r.order_id for r in valid.collect()] == [1]
    reasons = {r.order_id: r._failed_rules for r in invalid.collect()}
    assert reasons == {None: ["has_key"], 3: ["positive_quantity"], 4: ["positive_quantity"]}
    assert "_quarantined_at" in invalid.columns
    # Warn-only violations (currency CHF) do not quarantine a row on their own; row 3 is out for quantity.


def test_split_treats_null_verdicts_as_failures(spark):
    rule_set = rules.RuleSet("x", (rules.Rule("positive", "quantity > 0", "drop"),))
    valid, invalid = quarantine.split(_orders(spark), rule_set)
    assert {r.order_id for r in valid.collect()} == {None, 1}
    assert sorted(r.order_id for r in invalid.collect()) == [3, 4]  # quantity NULL -> NULL verdict -> invalid


def test_evaluate_reports_every_rule(spark):
    verdicts = quarantine.evaluate(_orders(spark), RULE_SET).collect()
    first = verdicts[0].asDict()
    assert {k: v for k, v in first.items() if k.startswith("_dq_")} == {
        "_dq_has_key": True,
        "_dq_positive_quantity": True,
        "_dq_known_currency": True,
        "_dq_sane_date": True,
    }
    assert verdicts[2]["_dq_known_currency"] is False


def test_expectation_results_from_event_log(spark):
    details = {
        "flow_progress": {
            "status": "COMPLETED",
            "data_quality": {
                "dropped_records": 3,
                "expectations": [
                    {"name": "has_key", "dataset": "orders", "passed_records": 97, "failed_records": 3},
                    {"name": "known_currency", "dataset": "orders", "passed_records": 99, "failed_records": 1},
                ],
            },
        }
    }
    rows = [
        ("e1", "2026-12-01 10:00:00", "flow_progress", ("p1", "sales_orders", "u1", "orders"), json.dumps(details)),
        (
            "e2",
            "2026-12-01 10:00:01",
            "flow_progress",
            ("p1", "sales_orders", "u1", "orders"),
            json.dumps({"flow_progress": {"status": "RUNNING"}}),
        ),
        ("e3", "2026-12-01 10:00:02", "update_progress", ("p1", "sales_orders", "u1", None), "{}"),
    ]
    df = spark.createDataFrame(
        rows,
        "id string, timestamp string, event_type string, "
        "origin struct<pipeline_id:string, pipeline_name:string, update_id:string, flow_name:string>, details string",
    ).withColumn("timestamp", F.to_timestamp("timestamp"))

    result = sorted(event_log.expectation_results(df).collect(), key=lambda r: r.expectation)
    assert [(r.expectation, r.dataset, r.passed_records, r.failed_records) for r in result] == [
        ("has_key", "orders", 97, 3),
        ("known_currency", "orders", 99, 1),
    ]
    assert result[0].pipeline_name == "sales_orders" and result[0].update_id == "u1"
    # The event's id identifies a result together with dataset and expectation: collecting an
    # event twice (an overlapping re-read) must not count it twice.
    assert {r.event_id for r in result} == {"e1"}
    assert set(event_log.RESULT_COLUMNS) == set(event_log.expectation_results(df).columns)

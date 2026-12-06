"""dataplatform.common: settings, naming, audit columns, logging."""

from __future__ import annotations

import datetime as dt
import logging

import pytest

from dataplatform.common import audit, config, naming
from dataplatform.common.logging import get_logger, log_event


class _Conf:
    def __init__(self, values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


class _Spark:
    def __init__(self, values):
        self.conf = _Conf(values)


# --- config -----------------------------------------------------------------------------------


def test_setting_returns_the_configured_value():
    assert config.setting(_Spark({"catalog": "dev_sales"}), "catalog") == "dev_sales"


def test_setting_falls_back_to_the_default():
    assert config.setting(_Spark({}), "landing_path", default="/Volumes/x") == "/Volumes/x"


def test_missing_setting_names_the_key():
    with pytest.raises(config.MissingSettingError, match="'gold_schema'"):
        config.setting(_Spark({}), "gold_schema")


def test_blank_setting_counts_as_missing():
    with pytest.raises(config.MissingSettingError):
        config.setting(_Spark({"catalog": "  "}), "catalog")


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (("dev_sales", "silver", "orders"), "dev_sales.silver.orders"),
        (("dev_sales", "silver"), "dev_sales.silver"),
        (("dev-sales", "silver", "my orders"), "`dev-sales`.silver.`my orders`"),
        (("c", "s", "we`ird"), "c.s.`we``ird`"),
    ],
)
def test_qualified_quotes_only_when_needed(parts, expected):
    assert config.qualified(*parts) == expected


def test_qualified_rejects_empty_parts():
    with pytest.raises(ValueError):
        config.qualified("dev_sales", "", "orders")


# --- naming -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("OrderID", "order_id"),
        ("Order Date", "order_date"),
        ("customerName", "customer_name"),
        ("already_snake", "already_snake"),
        ("_rescued_data", "_rescued_data"),
        ("HTTPStatusCode", "http_status_code"),
        ("PAID", "paid"),
        ("IsPAIDFlag", "is_paid_flag"),
        ("Address2Line", "address2_line"),
        ("Unit Price (EUR)", "unit_price_eur"),
    ],
)
def test_snake_case(raw, expected):
    assert naming.snake_case(raw) == expected


def test_standardize_column_names(spark):
    df = spark.createDataFrame([(1, "a")], ["OrderID", "Customer Name"])
    assert naming.standardize_column_names(df).columns == ["order_id", "customer_name"]


def test_standardize_column_names_rejects_collisions(spark):
    df = spark.createDataFrame([(1, 2)], ["OrderId", "order_id"])
    with pytest.raises(ValueError, match="order_id"):
        naming.standardize_column_names(df)


# --- audit ------------------------------------------------------------------------------------


def test_audit_columns_are_added(spark):
    df = spark.createDataFrame([(1, "a")], ["id", "name"])
    result = audit.add_audit_columns(df, "crm", load_id="run-42")
    assert result.columns == ["id", "name", *audit.AUDIT_COLUMNS]
    row = result.collect()[0]
    assert row._source_system == "crm"
    assert row._load_id == "run-42"
    assert row._source_file is None
    assert isinstance(row._ingested_at, dt.datetime)
    assert len(row._record_hash) == 64


def test_record_hash_ignores_column_order(spark):
    left = spark.createDataFrame([(1, "a", 2.5)], ["id", "name", "price"])
    right = left.select("price", "name", "id")
    hash_of = lambda df: audit.add_audit_columns(df, "crm").collect()[0]._record_hash
    assert hash_of(left) == hash_of(right)


def test_record_hash_changes_with_any_value(spark):
    df = spark.createDataFrame([(1, "a"), (1, "b")], ["id", "name"])
    hashes = [r._record_hash for r in audit.add_audit_columns(df, "crm").collect()]
    assert hashes[0] != hashes[1]


def test_record_hash_distinguishes_null_from_empty_and_shifted_values(spark):
    df = spark.createDataFrame([(None, "x"), ("", "x"), ("a", "bc"), ("ab", "c")], "a string, b string")
    hashes = [r._record_hash for r in audit.add_audit_columns(df, "crm").collect()]
    assert len(set(hashes)) == 4


def test_record_hash_covers_nested_values_and_honours_exclusions(spark):
    df = spark.createDataFrame(
        [(1, {"k": "v1"}, "x"), (1, {"k": "v2"}, "y")], "id int, attrs map<string,string>, n string"
    )
    nested = [r._record_hash for r in audit.add_audit_columns(df, "crm").collect()]
    assert nested[0] != nested[1]
    excluded = [r._record_hash for r in audit.add_audit_columns(df, "crm", hash_exclude=("attrs", "n")).collect()]
    assert excluded[0] == excluded[1]


def test_record_hash_ignores_audit_columns_already_present(spark):
    df = spark.createDataFrame([(1, "a")], ["id", "name"])
    once = audit.add_audit_columns(df, "crm", load_id="run-1")
    twice = audit.add_audit_columns(once.drop(*audit.AUDIT_COLUMNS[1:]), "crm", load_id="run-2")
    assert once.collect()[0]._record_hash == twice.collect()[0]._record_hash


# --- logging ----------------------------------------------------------------------------------


def test_log_event_formats_fields_and_redacts_secrets(caplog):
    logger = get_logger("dataplatform.test")
    with caplog.at_level(logging.INFO, logger="dataplatform.test"):
        log_event(logger, "extract_done", table="erp.orders", rows=12, password="s3cret", api_token="t0ken")
    message = caplog.records[-1].getMessage()
    assert message.startswith("extract_done ")
    assert "table=erp.orders" in message and "rows=12" in message
    assert "s3cret" not in message and "t0ken" not in message
    assert "password=***" in message

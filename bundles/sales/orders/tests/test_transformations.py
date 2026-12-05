"""Unit tests of orders_lib.transformations on local Spark."""

from __future__ import annotations

import datetime as dt

import pytest

from orders_lib.transformations import daily_counts, snake_case, standardize_columns


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("OrderID", "order_id"),
        ("Order Date", "order_date"),
        ("customerName", "customer_name"),
        ("already_snake", "already_snake"),
        ("_rescued_data", "_rescued_data"),
        ("HTTPStatusCode", "http_status_code"),
        ("PAID", "paid"),  # an all-caps word is one word
        ("IsPAIDFlag", "is_paid_flag"),
        ("Address2Line", "address2_line"),
    ],
)
def test_snake_case(raw, expected):
    assert snake_case(raw) == expected


def test_standardize_columns_renames_trims_and_nulls_blanks(spark):
    df = spark.createDataFrame([("  A-1 ", "", 3)], ["RecordID", "Customer Name", "Qty"])

    result = standardize_columns(df)

    assert result.columns == ["record_id", "customer_name", "qty"]
    row = result.collect()[0]
    assert row.record_id == "A-1"
    assert row.customer_name is None
    assert row.qty == 3


def test_daily_counts_counts_records_and_distinct_keys_per_day(spark):
    df = spark.createDataFrame(
        [
            ("k1", dt.datetime(2026, 1, 1, 8)),
            ("k1", dt.datetime(2026, 1, 1, 9)),
            ("k2", dt.datetime(2026, 1, 1, 10)),
            ("k3", dt.datetime(2026, 1, 2, 10)),
            ("k4", None),
        ],
        "order_id string, order_date timestamp",
    )

    result = {r.day: (r.records, r.distinct_keys) for r in daily_counts(df, "order_date", "order_id").collect()}

    assert result == {dt.date(2026, 1, 1): (3, 2), dt.date(2026, 1, 2): (1, 1), None: (1, 1)}

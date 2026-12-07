"""migration/synapse/examples: each T-SQL pattern and its Databricks SQL, run on the local session.

Every example is a pair: `synapse.sql` (what the dedicated SQL pool runs today) and `databricks.sql`
(the converted script, ready for a SQL file task). The sample tables come from
`examples/sample_data.sql`, loaded here as temporary views: the same rows the workspace job
`reference_sql_examples` loads before it runs the examples. The expected rows are what the T-SQL
returns for them, worked out with the T-SQL rules that differ from Databricks: DATEDIFF counts
boundaries crossed, LEN ignores trailing spaces, `+` propagates NULL while CONCAT does not,
comparisons are case-insensitive (the default collation), `/` on integers truncates, TOP WITH TIES
keeps ties, STRING_SPLIT keeps empty parts.

Examples that need Databricks (Delta DML, CLUSTER BY AUTO, GET DIAGNOSTICS, RESIGNAL) are listed
in WORKSPACE: their query runs here where they have one, and the whole file runs in the workspace
(the job, then tests/integration/test_sql_examples.py). The contract test parses every file.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from sql_script import run, statements

EXAMPLES = Path(__file__).resolve().parents[2] / "migration" / "synapse" / "examples"
LOCAL = {"02_scalar_functions", "03_top_apply_string_agg", "06_dynamic_sql", "07_loop_over_tables"}
WORKSPACE = {"01_ctas_distribution", "04_upsert_merge", "05_stored_procedure", "08_identity_keys"}

D = dt.date
SAMPLE_DATA = EXAMPLES / "sample_data.sql"
SAMPLE_TABLES = {
    "outlets": "outlet_id INT, outlet_name STRING, region STRING, city STRING, opened_on DATE, closed_on DATE",
    "orders": (
        "order_id BIGINT, outlet_id INT, product_id INT, order_date DATE, qty INT, "
        "amount DECIMAL(18,2), channel STRING, channel_code STRING, promo_codes STRING"
    ),
    "products": "product_id INT, product_name STRING, brand STRING, category STRING",
    "invoices": "invoice_id INT, outlet_id INT, invoice_date DATE, amount DECIMAL(18,2)",
    "load_checks": "table_name STRING, date_column STRING, row_filter STRING, is_active BOOLEAN",
    "outlets_extract": "outlet_id INT, outlet_name STRING, region STRING, city STRING",
    "dim_outlet": "outlet_id INT, outlet_name STRING, region STRING, city STRING, updated_at TIMESTAMP",
}


@pytest.fixture(scope="module")
def synapse(spark):
    """The sample tables of sample_data.sql as temporary views, under the names the scripts use."""
    run(spark, SAMPLE_DATA.read_text(encoding="utf-8"), {"catalog": "unused", "schema": "default"})
    return spark


def test_sample_data_has_the_synapse_column_types(synapse):
    """The casts give each table the types of its Synapse table, which the expected rows rely on."""
    for name, schema in SAMPLE_TABLES.items():
        assert synapse.table(name).schema.simpleString() == synapse.createDataFrame([], schema).schema.simpleString()


def test_sample_data_runs_as_a_sql_file_task():
    """Parameters catalog and schema only, and the examples' own outputs are reset."""
    text = SAMPLE_DATA.read_text(encoding="utf-8")
    assert [s.splitlines()[-1] for s in statements(text)[:2]] == [
        "USE CATALOG IDENTIFIER(:catalog)",
        "USE SCHEMA IDENTIFIER(:schema)",
    ]
    # The last line of each statement: a statement carries the comments above it.
    assert [s.splitlines()[-1] for s in statements(text)[-2:]] == [
        "DROP TABLE IF EXISTS load_log",
        "DROP TABLE IF EXISTS dim_product",
    ]


def _text(example: str) -> str:
    return (EXAMPLES / example / "databricks.sql").read_text(encoding="utf-8")


def _run(spark, example: str, **parameters) -> list:
    """Run the example as its SQL file task would, with :catalog/:schema bound to the local schema."""
    return run(spark, _text(example), {"catalog": "unused", "schema": "default", **parameters})


def _query_of(example: str) -> str:
    """The query of the example's `CREATE OR REPLACE TABLE ... AS` statement."""
    (create,) = [s for s in statements(_text(example)) if s.lstrip().upper().startswith("CREATE OR REPLACE TABLE")]
    return create[create.index("\nAS\n") + len("\nAS\n") :]


def _merge_source_of(example: str) -> str:
    """The source query of the example's `MERGE INTO ... USING (<query>) AS s` statement."""
    (merge,) = [s for s in statements(_text(example)) if s.lstrip().upper().startswith("MERGE INTO")]
    return merge[merge.index("USING (\n") + len("USING (\n") : merge.index("\n) AS s")]


def _sorted(rows) -> list[tuple]:
    return sorted((tuple(r) for r in rows), key=repr)


def test_every_example_is_a_pair_in_exactly_one_list():
    folders = {p.name for p in EXAMPLES.iterdir() if p.is_dir()}
    assert folders == LOCAL | WORKSPACE and not LOCAL & WORKSPACE
    for folder in folders:
        assert {p.name for p in (EXAMPLES / folder).iterdir()} == {"synapse.sql", "databricks.sql"}, folder
        # SQL-file-task ready: the task passes catalog and schema, nothing is hard-coded. (The first
        # statement carries the header comment, so its last line is compared.)
        first = [s.splitlines()[-1] for s in statements(_text(folder))[:2]]
        assert first == ["USE CATALOG IDENTIFIER(:catalog)", "USE SCHEMA IDENTIFIER(:schema)"], folder


def test_01_ctas_query_aggregates_per_day_outlet_and_product(synapse):
    rows = synapse.sql(_query_of("01_ctas_distribution")).collect()
    assert _sorted(rows) == _sorted(
        [
            (D(2025, 2, 1), 1, 10, 120, Decimal("360.00"), 1),
            (D(2026, 1, 15), 1, 20, 24, Decimal("96.00"), 1),
            (D(2026, 1, 15), 2, 10, 10, Decimal("30.00"), 2),
            (D(2026, 1, 16), 2, 30, 12, Decimal("100.00"), 1),
            (D(2026, 1, 16), 4, 20, 1, Decimal("4.00"), 1),
        ]
    )


def test_02_scalar_functions_keep_the_t_sql_results(synapse):
    _run(synapse, "02_scalar_functions")
    view = synapse.table("v_outlet_orders")
    assert tuple(view.columns) == (  # the columns of the T-SQL view, in its order
        "order_id", "outlet_name", "outlet_name_length", "location", "location_label", "order_day_key",
        "order_month", "month_end", "payment_due", "outlet_age_months", "order_size", "full_cases",
        "promo_position", "is_online", "channel_number",
    )  # fmt: skip
    assert [tuple(r) for r in view.orderBy("order_id").collect()] == [
        # LEN ignores the trailing spaces; DATEDIFF(MONTH, Jan 31, Feb 1) = 1 (a boundary, not a month);
        # CHARINDEX and = ignore case; TRY_CONVERT accepts leading spaces.
        (101, "Corner Shop  ", 11, "North / Leeds", "North / Leeds", "20250201", "2025-02", D(2025, 2, 28),
         D(2025, 3, 3), 1, "bulk", 10, 8, 1, 7),
        (102, "Corner Shop  ", 11, "North / Leeds", "North / Leeds", "20260115", "2026-01", D(2026, 1, 31),
         D(2026, 2, 14), 12, "standard", 2, None, 0, None),
        # `+` with a NULL city is NULL, CONCAT treats it as ''; 6 / 12 is 0 on integers.
        (103, "Metro Market", 12, None, "South / ", "20260115", "2026-01", D(2026, 1, 31), D(2026, 2, 14), 13,
         "standard", 0, 0, 1, 12),
        # TRY_CONVERT(INT, '') is 0 in T-SQL (try_cast gives NULL).
        (104, "Metro Market", 12, None, "South / ", "20260116", "2026-01", D(2026, 1, 31), D(2026, 2, 15), 13,
         "standard", 1, 0, 0, 0),
        # No outlet row: ISNULL gives 'unknown', LEN and DATEDIFF of NULL are NULL, CONCAT of NULLs is ' / '.
        (105, "unknown", None, None, " / ", "20260116", "2026-01", D(2026, 1, 31), D(2026, 2, 15), None,
         "standard", 0, 1, 0, 3),
        # = ignores trailing spaces in T-SQL: 'online ' is online.
        (106, "Metro Market", 12, None, "South / ", "20260115", "2026-01", D(2026, 1, 31), D(2026, 2, 14), 13,
         "standard", 0, None, 1, 12),
    ]  # fmt: skip


def test_03_top_with_ties_apply_and_string_aggregation(synapse):
    _run(synapse, "03_top_apply_string_agg")
    # TOP (2) WITH TIES: products 20 and 30 tie for second place, both are kept.
    assert _sorted(synapse.table("v_top_products").collect()) == _sorted(
        [(10, Decimal("390.00")), (20, Decimal("100.00")), (30, Decimal("100.00"))]
    )
    # CROSS APPLY (TOP 1 ... ORDER BY order_date DESC): outlets without orders drop out.
    assert _sorted(synapse.table("v_outlet_latest_order").collect()) == _sorted(
        [
            (1, "Corner Shop  ", 102, D(2026, 1, 15), Decimal("96.00")),
            (2, "Metro Market", 104, D(2026, 1, 16), Decimal("100.00")),
        ]
    )
    # OUTER APPLY STRING_SPLIT: NULL keeps the order with a NULL code, empty parts stay empty strings.
    assert _sorted(synapse.table("v_order_promos").collect()) == _sorted(
        [(101, "SPRING"), (101, "promo10"), (102, None), (103, "A"), (103, ""), (103, "B"), (104, ""),
         (105, "PROMO"), (106, None)]
    )  # fmt: skip
    # STRING_AGG over distinct product names, ordered.
    assert _sorted(synapse.table("v_outlet_products").collect()) == _sorted(
        # ORDER BY and DISTINCT follow the case-insensitive collation, as in T-SQL.
        [(1, "cola 330ml, Crisps Salted"), (2, "cola 330ml, Water 1l"), (4, "Crisps Salted")]
    )


@pytest.mark.parametrize(
    ("channel", "expected"),
    [
        ("", 5),  # every channel: orders 102 to 106
        ("store", 3),  # case-insensitive, as in Synapse: 102, 104 ('Store') and 105
    ],
)
def test_06_parameterized_identifiers_replace_dynamic_sql(synapse, channel, expected):
    rows = _run(
        synapse, "06_dynamic_sql", table_name="orders", date_column="order_date", since="2026-01-15", channel=channel
    )
    assert [r.row_count for r in rows] == [expected]


def test_07_loop_checks_every_active_table(synapse):
    rows = _run(synapse, "07_loop_over_tables", load_date="2026-01-16")
    assert _sorted(rows) == [("invoices", 1), ("orders", 2)]


def test_07_loop_fails_naming_the_empty_tables(synapse):
    with pytest.raises(Exception, match="No rows for 2026-01-15 in: invoices") as raised:
        _run(synapse, "07_loop_over_tables", load_date="2026-01-15")
    assert "orders" not in str(raised.value).split("in:")[1].split("SQLSTATE")[0]
    with pytest.raises(Exception, match="No rows for 2026-01-17 in: invoices, orders"):
        _run(synapse, "07_loop_over_tables", load_date="2026-01-17")


def test_08_hash_keys_match_the_gold_pipeline(synapse, scenario_module):
    """The SQL key is the key s07 computes in Python: facts loaded by the pipeline join to this dimension."""
    keys = scenario_module("s07_gold", "keys")
    rows = {r.product_id: r.product_key for r in synapse.sql(_merge_source_of("08_identity_keys")).collect()}
    expected = synapse.table("products").select("product_id", keys.hash_key("product_id").alias("k")).collect()
    assert rows == {None: keys.UNKNOWN_KEY} | {r.product_id: r.k for r in expected}

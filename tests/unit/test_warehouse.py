"""tests/warehouse.py: the integration suite's SQL client, against a scripted Statement Execution API.

The fakes return the SDK's own response classes, so a renamed field of databricks-sdk fails here
and not in the first CD run.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import pytest
from databricks.sdk.service.sql import (
    ColumnInfo,
    ResultData,
    ResultManifest,
    ResultSchema,
    ServiceError,
    StatementResponse,
    StatementState,
    StatementStatus,
)

from warehouse import StatementFailed, Warehouse, parameter_items


def _response(state, rows=None, columns=(), *, statement_id="s1", next_chunk=None, message=None):
    manifest = ResultManifest(schema=ResultSchema(columns=[ColumnInfo(name=n, type_text=t) for n, t in columns]))
    return StatementResponse(
        statement_id=statement_id,
        status=StatementStatus(state=state, error=ServiceError(message=message) if message else None),
        manifest=manifest if columns else None,
        result=ResultData(data_array=rows, next_chunk_index=next_chunk) if rows is not None else None,
    )


class FakeStatements:
    """Answers execute_statement with the first response, get_statement with the next ones."""

    def __init__(self, *responses, chunks=None):
        self.responses = list(responses)
        self.chunks = chunks or {}
        self.executed, self.polled, self.cancelled = [], [], []

    def execute_statement(self, statement, warehouse_id, **options):
        self.executed.append({"statement": statement, "warehouse_id": warehouse_id, **options})
        return self.responses.pop(0)

    def get_statement(self, statement_id):
        self.polled.append(statement_id)
        return self.responses.pop(0)

    def get_statement_result_chunk_n(self, statement_id, chunk_index):
        return self.chunks[chunk_index]

    def cancel_execution(self, statement_id):
        self.cancelled.append(statement_id)


def _warehouse(statements, **options):
    client = SimpleNamespace(statement_execution=statements)
    return Warehouse(client, "wh1", "test_reference", sleep=lambda _seconds: None, **options)


def test_rows_are_dicts_of_typed_values():
    columns = [
        ("id", "BIGINT"),
        ("small", "INT"),
        ("amount", "DECIMAL(18,2)"),
        ("ratio", "DOUBLE"),
        ("active", "BOOLEAN"),
        ("day", "DATE"),
        ("at", "TIMESTAMP"),
        ("local_at", "TIMESTAMP_NTZ"),
        ("tags", "ARRAY<STRING>"),
        ("name", "STRING"),
        ("missing", "STRING"),
    ]
    row = ["7", "3", "12.50", "0.25", "true", "2026-01-05", "2026-01-05T08:00:00.000Z", "2026-01-05T08:00:00"]
    row += ['["a","b"]', "Harbour Club", None]
    statements = FakeStatements(_response(StatementState.SUCCEEDED, [row], columns))
    (result,) = _warehouse(statements).query("SELECT 1")
    assert result == {
        "id": 7,
        "small": 3,
        "amount": Decimal("12.50"),
        "ratio": 0.25,
        "active": True,
        "day": dt.date(2026, 1, 5),
        "at": dt.datetime(2026, 1, 5, 8, tzinfo=dt.UTC),  # the warehouse returns UTC instants
        "local_at": dt.datetime(2026, 1, 5, 8),  # TIMESTAMP_NTZ has no zone
        "tags": ["a", "b"],
        "name": "Harbour Club",
        "missing": None,
    }


def test_statements_run_in_the_catalog_with_typed_parameters():
    statements = FakeStatements(_response(StatementState.SUCCEEDED, [], [("n", "BIGINT")]))
    _warehouse(statements).query("SELECT :day", {"day": dt.date(2026, 1, 5), "name": "x"}, schema="gold")
    (call,) = statements.executed
    assert (call["warehouse_id"], call["catalog"], call["schema"]) == ("wh1", "test_reference", "gold")
    assert [(p.name, p.value, p.type) for p in call["parameters"]] == [
        ("day", "2026-01-05", "DATE"),
        ("name", "x", None),
    ]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-01-15", ("2026-01-15", None)),  # STRING, the default type
        (3, ("3", "BIGINT")),
        (2.5, ("2.5", "DOUBLE")),
        (Decimal("1.10"), ("1.10", "DECIMAL(3,2)")),
        (True, ("true", "BOOLEAN")),
        (dt.date(2026, 1, 5), ("2026-01-05", "DATE")),
        (dt.datetime(2026, 1, 5, 8, tzinfo=dt.UTC), ("2026-01-05T08:00:00+00:00", "TIMESTAMP")),
        (None, (None, None)),
    ],
)
def test_parameter_types_follow_the_python_value(value, expected):
    (item,) = parameter_items({"p": value})
    assert (item.value, item.type) == expected


def test_a_running_statement_is_polled_until_it_succeeds():
    statements = FakeStatements(
        _response(StatementState.PENDING),
        _response(StatementState.RUNNING),
        _response(StatementState.SUCCEEDED, [["1"]], [("n", "INT")]),
    )
    assert _warehouse(statements).query("SELECT 1") == [{"n": 1}]
    assert statements.polled == ["s1", "s1"]


def test_every_result_chunk_is_read():
    statements = FakeStatements(
        _response(StatementState.SUCCEEDED, [["1"]], [("n", "INT")], next_chunk=1),
        chunks={1: ResultData(data_array=[["2"]], next_chunk_index=2), 2: ResultData(data_array=[["3"]])},
    )
    assert [r["n"] for r in _warehouse(statements).query("SELECT n")] == [1, 2, 3]


def test_a_statement_without_a_result_returns_no_rows():
    statements = FakeStatements(_response(StatementState.SUCCEEDED))
    assert _warehouse(statements).query("CREATE TABLE t (a INT)") == []


@pytest.mark.parametrize("state", [StatementState.FAILED, StatementState.CANCELED, StatementState.CLOSED])
def test_a_failed_statement_raises_with_the_warehouse_message(state):
    statements = FakeStatements(_response(state, message="[USER_RAISED_EXCEPTION] No rows for 2026-01-15"))
    with pytest.raises(StatementFailed, match=r"No rows for 2026-01-15") as raised:
        _warehouse(statements).query("SELECT 1")
    assert raised.value.state == state


def test_a_statement_that_runs_too_long_is_cancelled():
    clock = iter(range(0, 1000, 10))
    statements = FakeStatements(*[_response(StatementState.RUNNING) for _ in range(20)])
    warehouse = _warehouse(statements, timeout_seconds=30, clock=lambda: next(clock))
    with pytest.raises(TimeoutError, match="30 s"):
        warehouse.query("SELECT 1")
    assert statements.cancelled == ["s1"]


def test_a_script_runs_statement_by_statement_without_use():
    """The API runs one statement per call and keeps no session: catalog and schema go with each call."""
    responses = [_response(StatementState.SUCCEEDED, [], [("x", "INT")]) for _ in range(2)]
    statements = FakeStatements(*responses[:-1], _response(StatementState.SUCCEEDED, [["5"]], [("n", "INT")]))
    script = (
        "USE CATALOG IDENTIFIER(:catalog);\nUSE SCHEMA IDENTIFIER(:schema);\n"
        "CREATE TABLE IF NOT EXISTS t (d DATE);\nSELECT count(*) AS n FROM t WHERE d = :load_date;"
    )
    rows = _warehouse(statements).run_script(
        script, {"catalog": "c", "schema": "sql_examples", "load_date": "2026-01-15"}, schema="sql_examples"
    )
    assert rows == [{"n": 5}]
    assert [c["statement"] for c in statements.executed] == [
        "CREATE TABLE IF NOT EXISTS t (d DATE)",
        "SELECT count(*) AS n FROM t WHERE d = :load_date",
    ]
    # Each statement gets only the parameters it reads.
    assert [[p.name for p in c["parameters"] or []] for c in statements.executed] == [[], ["load_date"]]
    assert {c["schema"] for c in statements.executed} == {"sql_examples"}


def test_the_warehouse_is_found_by_name():
    warehouses = [SimpleNamespace(name="test-adhoc", id="a1"), SimpleNamespace(name="test-etl", id="e1")]
    client = SimpleNamespace(warehouses=SimpleNamespace(list=lambda: iter(warehouses)), statement_execution=None)
    assert Warehouse.named(client, "test-etl", "test_reference").warehouse_id == "e1"
    with pytest.raises(LookupError, match=r"no SQL warehouse named 'prod-etl'.*test-adhoc, test-etl"):
        Warehouse.named(client, "prod-etl", "test_reference")

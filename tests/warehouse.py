"""SQL on a Databricks SQL warehouse through the Statement Execution API, for the integration suite.

The integration tests (tests/integration) check what the reference jobs wrote in a workspace. They
need no Spark and no cluster: each statement runs on the target's serverless SQL warehouse
(`<target>-etl`, created by Terraform layer 30) and comes back as dicts of typed Python values,
so tests compare with plain literals (`Decimal("12.50")`, `date(2026, 1, 5)`).

The API runs one statement per call and keeps no session between calls, so the catalog and schema
travel with every call and `run_script` leaves out a script's `USE` statements. A top-level helper
module (like sql_script.py): tests/ is on sys.path, and the unit tests import it too.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any

from databricks.sdk.service.sql import (
    Disposition,
    ExecuteStatementRequestOnWaitTimeout,
    Format,
    StatementParameterListItem,
    StatementResponse,
    StatementState,
)

from sql_script import steps

_RUNNING = (StatementState.PENDING, StatementState.RUNNING)
# Result values arrive as strings (JSON_ARRAY); the column's type text says how to read them back.
_INTEGERS = {"TINYINT", "BYTE", "SMALLINT", "SHORT", "INT", "INTEGER", "BIGINT", "LONG"}
_FLOATS = {"FLOAT", "REAL", "DOUBLE"}
_NESTED = {"ARRAY", "MAP", "STRUCT"}


class StatementFailed(RuntimeError):
    """The warehouse failed, cancelled or closed a statement; the message is the warehouse's error."""

    def __init__(self, state: StatementState, message: str, statement: str) -> None:
        super().__init__(f"{state.value}: {message}\n--- statement ---\n{statement}")
        self.state = state
        self.message = message


def parameter_items(parameters: Mapping[str, object]) -> list[StatementParameterListItem]:
    """Named parameters for the API: a string value plus the SQL type the warehouse casts it to.

    Strings go untyped (STRING, the API default), so a marker used in IDENTIFIER(...) or try_cast
    receives the text as the file's SQL expects. bool is checked before int (bool is an int).
    """
    items = []
    for name, value in parameters.items():
        if value is None:
            items.append(StatementParameterListItem(name=name))
        elif isinstance(value, bool):
            items.append(StatementParameterListItem(name=name, value=str(value).lower(), type="BOOLEAN"))
        elif isinstance(value, int):
            items.append(StatementParameterListItem(name=name, value=str(value), type="BIGINT"))
        elif isinstance(value, float):
            items.append(StatementParameterListItem(name=name, value=repr(value), type="DOUBLE"))
        elif isinstance(value, Decimal):
            exponent = value.as_tuple().exponent
            scale = -exponent if isinstance(exponent, int) and exponent < 0 else 0
            precision = max(len(value.as_tuple().digits), scale)
            items.append(StatementParameterListItem(name=name, value=str(value), type=f"DECIMAL({precision},{scale})"))
        elif isinstance(value, dt.datetime):  # before date: a datetime is a date
            items.append(StatementParameterListItem(name=name, value=value.isoformat(), type="TIMESTAMP"))
        elif isinstance(value, dt.date):
            items.append(StatementParameterListItem(name=name, value=value.isoformat(), type="DATE"))
        else:
            items.append(StatementParameterListItem(name=name, value=str(value)))
    return items


def _converter(type_text: str) -> Callable[[str], Any]:
    base = type_text.upper().split("(", 1)[0].split("<", 1)[0].strip()
    if base == "BOOLEAN":
        return lambda text: text == "true"
    if base in _INTEGERS:
        return int
    if base in _FLOATS:
        return float
    if base == "DECIMAL":
        return Decimal
    if base == "DATE":
        return dt.date.fromisoformat
    if base == "TIMESTAMP":
        # An instant: returned with its offset (Z), normalized to UTC for comparisons.
        return lambda text: dt.datetime.fromisoformat(text).astimezone(dt.UTC)
    if base == "TIMESTAMP_NTZ":
        return dt.datetime.fromisoformat
    if base in _NESTED:
        return json.loads
    return str


class Warehouse:
    """One SQL warehouse and the catalog the tests read (`query`, `run_script`)."""

    def __init__(
        self,
        client: Any,
        warehouse_id: str,
        catalog: str,
        *,
        timeout_seconds: float = 900,
        poll_seconds: float = 2,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self.warehouse_id = warehouse_id
        self.catalog = catalog
        self._timeout = timeout_seconds
        self._poll = poll_seconds
        self._sleep = sleep
        self._clock = clock

    @classmethod
    def named(cls, client: Any, name: str, catalog: str, **options: Any) -> Warehouse:
        """The warehouse called `name` (the bundles look it up by the same name, var.warehouse_id)."""
        warehouses = list(client.warehouses.list())
        for warehouse in warehouses:
            if warehouse.name == name:
                return cls(client, warehouse.id, catalog, **options)
        visible = ", ".join(sorted(w.name for w in warehouses)) or "none"
        raise LookupError(f"no SQL warehouse named {name!r} (visible to this identity: {visible})")

    def query(
        self, statement: str, parameters: Mapping[str, object] | None = None, *, schema: str | None = None
    ) -> list[dict[str, Any]]:
        """Run one statement in the catalog (and `schema`); its rows, or [] when it returns none."""
        response = self._client.statement_execution.execute_statement(
            statement,
            self.warehouse_id,
            catalog=self.catalog,
            schema=schema,
            parameters=parameter_items(parameters or {}) or None,
            disposition=Disposition.INLINE,
            format=Format.JSON_ARRAY,
            # Wait up to 30 s in the call, then poll: DDL and MERGE on a cold warehouse take longer.
            wait_timeout="30s",
            on_wait_timeout=ExecuteStatementRequestOnWaitTimeout.CONTINUE,
        )
        response = self._finished(response)
        state = response.status.state
        if state != StatementState.SUCCEEDED:
            error = response.status.error
            raise StatementFailed(state, (error.message if error else None) or "no message", statement)
        return self._rows(response)

    def run_script(
        self, text: str, parameters: Mapping[str, object] | None = None, *, schema: str
    ) -> list[dict[str, Any]]:
        """Run a SQL file statement by statement, as its SQL file task does; the rows of the last."""
        rows: list[dict[str, Any]] = []
        for statement, used in steps(text, parameters, skip=("USE CATALOG", "USE SCHEMA")):
            rows = self.query(statement, used, schema=schema)
        return rows

    def _finished(self, response: StatementResponse) -> StatementResponse:
        deadline = self._clock() + self._timeout
        while response.status.state in _RUNNING:
            if self._clock() >= deadline:
                self._client.statement_execution.cancel_execution(response.statement_id)
                raise TimeoutError(f"statement {response.statement_id} still running after {self._timeout:g} s")
            self._sleep(self._poll)
            response = self._client.statement_execution.get_statement(response.statement_id)
        return response

    def _rows(self, response: StatementResponse) -> list[dict[str, Any]]:
        if response.manifest is None or response.manifest.schema is None or response.result is None:
            return []
        columns = [
            (c.name, _converter(c.type_text or str(c.type_name.value))) for c in response.manifest.schema.columns
        ]
        rows, chunk = [], response.result
        while True:
            for values in chunk.data_array or []:
                rows.append(
                    {
                        name: None if v is None else convert(v)
                        for (name, convert), v in zip(columns, values, strict=True)
                    }
                )
            if chunk.next_chunk_index is None:
                return rows
            chunk = self._client.statement_execution.get_statement_result_chunk_n(
                response.statement_id, chunk.next_chunk_index
            )

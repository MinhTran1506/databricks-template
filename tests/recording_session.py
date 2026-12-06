"""A Spark session stand-in that records SQL instead of running it, for code that needs Delta.

Local Spark has no Delta Lake (delta-spark lags PySpark releases), so MERGE, CLUSTER BY AUTO and
other Databricks SQL cannot run in unit tests. Code under test gets this wrapper: DataFrame work
(temp views, catalog lookups, reads) runs on the real local session, and `sql()` statements are
recorded, with their named parameters, for the test to assert on. The workspace integration tests
(Phase 6) run the same statements on Databricks.
"""

from __future__ import annotations

from typing import Any


class RecordingSession:
    def __init__(self, spark: Any) -> None:
        self._spark = spark
        self.statements: list[str] = []
        self.args: list[dict[str, Any] | None] = []

    def sql(self, text: str, args: dict[str, Any] | None = None) -> None:
        self.statements.append(text)
        self.args.append(args)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._spark, name)

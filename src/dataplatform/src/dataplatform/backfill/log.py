"""Completion log of backfill windows: which slices of which table are already rewritten.

A backfill run records every window it finishes in `<catalog>.ops.backfill_log`. A later run
(`restart` false, the default) re-plans the same range and skips the logged windows (`planner.pending_windows`), so a run
that failed after hours does not start again from the first window. Within one run, a repair run
of the job's for_each task achieves the same for the failed iterations.

Values (target names, windows, run ids) travel as named parameters (`spark.sql(text, args=...)`),
never as SQL text, so they cannot inject SQL. The log table's own name is part of the statement:
callers pass it through `qualified(...)`, which quotes each part.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pyspark.sql import functions as F

from dataplatform.backfill.planner import Window


@dataclass
class DeltaBackfillLog:
    spark: Any  # SparkSession
    table: str  # qualified name, e.g. dev_reference.ops.backfill_log

    def _ensure(self) -> None:
        self.spark.sql(
            f"CREATE TABLE IF NOT EXISTS {self.table} ("
            "target STRING NOT NULL, window_start DATE NOT NULL, window_end DATE NOT NULL, "
            "run_id STRING, completed_at TIMESTAMP NOT NULL) "
            "CLUSTER BY AUTO COMMENT 'Backfill windows already rewritten, per target table (dataplatform.backfill)'"
        )

    def completed(self, target: str) -> set[Window]:
        """Windows of `target` already done; empty before the first backfill created the log."""
        if not self.spark.catalog.tableExists(self.table):
            return set()
        rows = (
            self.spark.table(self.table)
            .where(F.col("target") == F.lit(target))
            .select("window_start", "window_end")
            .collect()  # one small row per window: a few hundred at most
        )
        return {Window(row["window_start"], row["window_end"]) for row in rows}

    def record(self, target: str, window: Window, run_id: str | None) -> None:
        """Log a finished window (re-recording it updates the run id and time)."""
        self._ensure()
        self.spark.sql(
            f"MERGE INTO {self.table} AS t "
            "USING (SELECT :target AS target, :window_start AS window_start, :window_end AS window_end, "
            ":run_id AS run_id) AS s "
            "ON t.target = s.target AND t.window_start = s.window_start AND t.window_end = s.window_end "
            "WHEN MATCHED THEN UPDATE SET run_id = s.run_id, completed_at = current_timestamp() "
            "WHEN NOT MATCHED THEN INSERT (target, window_start, window_end, run_id, completed_at) "
            "VALUES (s.target, s.window_start, s.window_end, s.run_id, current_timestamp())",
            args={"target": target, "window_start": window.start, "window_end": window.end, "run_id": run_id},
        )

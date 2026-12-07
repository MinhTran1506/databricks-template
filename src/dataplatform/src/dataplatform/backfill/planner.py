"""Backfill windows: split a historical date range into slices a job can process one by one.

The backfill job (src/jobs/backfill_driver.py) takes `start_date` and `end_date` parameters, plans
half-open windows [start, end) and processes each with a `replaceWhere` overwrite: re-running a
window replaces its data instead of duplicating it, and a failure costs one window, not the whole
range. Its `plan` task hands the windows to a `for_each` task as a task value (JSON); a repair run
re-runs only the failed iterations, and a new run (`restart` false, the default) skips the windows
already logged as done (`pending_windows`).

Tables owned by a Lakeflow pipeline are not backfilled this way: use a ONCE append flow
(`@dp.append_flow(once=True)`) for a one-off historical load, or a selective full refresh.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Window:
    """Half-open date range [start, end): adjacent windows never overlap or leave gaps."""

    start: dt.date
    end: dt.date

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ValueError(f"end ({self.end}) must be after start ({self.start})")

    def predicate(self, column: str) -> str:
        """SQL filter for this window, e.g. for `replaceWhere` or a source query."""
        return f"{column} >= DATE'{self.start.isoformat()}' AND {column} < DATE'{self.end.isoformat()}'"

    def to_dict(self) -> dict[str, str]:
        """JSON-ready form, as passed between job tasks (task values, for_each inputs)."""
        return {"start": self.start.isoformat(), "end": self.end.isoformat()}

    @classmethod
    def from_dict(cls, document: Mapping[str, str]) -> Window:
        try:
            return cls(parse_iso_date(document["start"], "start"), parse_iso_date(document["end"], "end"))
        except (KeyError, TypeError):
            raise ValueError(f"a window needs 'start' and 'end' dates, got {document!r}") from None

    @classmethod
    def parse(cls, text: str) -> Window:
        """Window from its JSON text, e.g. the `{{input}}` of a for_each iteration."""
        try:
            document = json.loads(text)
        except json.JSONDecodeError:
            raise ValueError(f"a window must be JSON like {{'start': ..., 'end': ...}}, got {text!r}") from None
        return cls.from_dict(document)


def parse_iso_date(text: str, name: str = "date") -> dt.date:
    """`2026-01-31` -> date; a clear error naming the parameter otherwise (job parameters are text)."""
    try:
        return dt.date.fromisoformat(text.strip())
    except (AttributeError, ValueError):
        raise ValueError(f"{name} must be an ISO date (YYYY-MM-DD), got {text!r}") from None


def plan_windows(start: dt.date, end: dt.date, days: int = 1) -> list[Window]:
    """Windows of `days` days covering [start, end); the last one is shorter if needed.

    `end` is exclusive: plan_windows(2026-01-01, 2026-02-01, 7) covers all of January.
    """
    if days < 1:
        raise ValueError("days must be at least 1")
    if end <= start:
        raise ValueError(f"end ({end}) must be after start ({start})")
    windows = []
    cursor = start
    while cursor < end:
        upper = min(cursor + dt.timedelta(days=days), end)
        windows.append(Window(cursor, upper))
        cursor = upper
    return windows


def pending_windows(windows: Iterable[Window], completed: set[Window]) -> list[Window]:
    """The planned windows not yet completed, in order (resume after a failed or cancelled run).

    Only identical windows count as done: re-planning with another `days` re-processes the range,
    which is safe because every window overwrites its own slice.
    """
    return [w for w in windows if w not in completed]

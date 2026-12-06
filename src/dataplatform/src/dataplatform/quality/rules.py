"""Expectation rule sets: data-quality rules kept in YAML (src/config/quality), applied in pipelines.

A rule is a SQL boolean expression plus what to do with a row that violates it:

- `warn`: keep the row, count the violation in the pipeline event log;
- `drop`: remove the row (s06 also writes it to a quarantine table with the reasons);
- `fail`: stop the update: the data would be wrong for every consumer.

Rules live in YAML rather than code so data stewards can review them, the same rule set serves
several pipelines, and tests (tests/data_quality) pin what each rule catches. Note: expectations on
a materialized view force a full refresh of that view; put them on streaming tables.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

Action = Literal["warn", "drop", "fail"]
ACTIONS: tuple[Action, ...] = ("warn", "drop", "fail")
_NAME = re.compile(r"[a-z][a-z0-9_]*")
# dp decorator / create_streaming_table argument per action.
_DECORATORS = {"warn": "expect_all", "drop": "expect_all_or_drop", "fail": "expect_all_or_fail"}


@dataclass(frozen=True)
class Rule:
    name: str
    constraint: str
    action: Action
    description: str = ""


@dataclass(frozen=True)
class RuleSet:
    name: str
    rules: tuple[Rule, ...]
    description: str = ""

    def expectations(self, action: Action) -> dict[str, str]:
        """{rule name: constraint} of the rules with this action (the shape `dp.expect_all*` takes)."""
        return {r.name: r.constraint for r in self.rules if r.action == action}


def rule_set_from_dict(document: Mapping[str, Any]) -> RuleSet:
    """Build and validate a rule set (the JSON schema in src/config/schemas mirrors these checks)."""
    name = document.get("name", "")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError(f"rule set name {name!r} must be snake_case")
    raw_rules = document.get("rules") or []
    if not raw_rules:
        raise ValueError(f"rule set {name!r} has no rules")
    parsed: list[Rule] = []
    for raw in raw_rules:
        rule_name = raw.get("name", "")
        if not _NAME.fullmatch(str(rule_name)):
            raise ValueError(f"{name}: rule name {rule_name!r} must be snake_case")
        if raw.get("action") not in ACTIONS:
            raise ValueError(f"{name}.{rule_name}: action must be one of {ACTIONS}, not {raw.get('action')!r}")
        if not str(raw.get("constraint", "")).strip():
            raise ValueError(f"{name}.{rule_name}: constraint is empty")
        if any(r.name == rule_name for r in parsed):
            raise ValueError(f"{name}: rule {rule_name!r} is defined twice")
        parsed.append(Rule(rule_name, str(raw["constraint"]).strip(), raw["action"], raw.get("description", "")))
    return RuleSet(name, tuple(parsed), document.get("description", ""))


def load_rule_set(path: str | Path) -> RuleSet:
    """Read a rule set YAML file (e.g. src/config/quality/orders.yml)."""
    return rule_set_from_dict(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def apply(dp: Any, rule_set: RuleSet) -> Callable[[Callable], Callable]:
    """Decorator that attaches every rule of the set to a `@dp.table` / `@dp.materialized_view` function.

    Usage (place it below the dataset decorator):

        @dp.table(name="orders")
        @rules.apply(dp, ORDERS_RULES)
        def orders(): ...
    """

    def decorate(function: Callable) -> Callable:
        for action in ACTIONS:
            expectations = rule_set.expectations(action)
            if expectations:
                function = getattr(dp, _DECORATORS[action])(expectations)(function)
        return function

    return decorate


def streaming_table_expectations(rule_set: RuleSet) -> dict[str, dict[str, str]]:
    """Keyword arguments for `dp.create_streaming_table(...)` (only the non-empty groups)."""
    return {_DECORATORS[action]: rule_set.expectations(action) for action in ACTIONS if rule_set.expectations(action)}

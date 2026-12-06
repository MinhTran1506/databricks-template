"""Quarantine: keep the rows a rule set drops, with the reasons, instead of losing them.

`expect_all_or_drop` removes bad rows and only counts them. For data that someone must fix at the
source (or reprocess later), the pipeline also writes the rejected rows to a `<table>_quarantine`
table with `_failed_rules`. `split` produces both sides from one input with the same verdicts.

Verdict semantics: a rule passes only if its constraint is TRUE; FALSE and NULL fail. Rule sets
write constraints NULL-explicitly (`qty IS NOT NULL AND qty > 0`) so the verdict never depends on
how NULL is treated.
"""

from __future__ import annotations

from collections.abc import Sequence

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F

from dataplatform.quality.rules import Action, RuleSet

_PREFIX = "_dq_"


def _passed(constraint: str) -> Column:
    return F.coalesce(F.expr(constraint), F.lit(False))


def evaluate(df: DataFrame, rule_set: RuleSet) -> DataFrame:
    """Add one boolean column `_dq_<rule>` per rule (TRUE = passed). Used by data-quality tests."""
    return df.withColumns({f"{_PREFIX}{r.name}": _passed(r.constraint) for r in rule_set.rules})


def failed_rules(rule_set: RuleSet, actions: Sequence[Action] = ("drop", "fail")) -> Column:
    """Array of the names of the rules (with the given actions) that a row violates."""
    checks = [F.when(~_passed(r.constraint), F.lit(r.name)) for r in rule_set.rules if r.action in actions]
    if not checks:
        return F.array().cast("array<string>")
    return F.filter(F.array(*checks), lambda name: name.isNotNull())


def split(
    df: DataFrame, rule_set: RuleSet, actions: Sequence[Action] = ("drop", "fail")
) -> tuple[DataFrame, DataFrame]:
    """(valid rows, invalid rows + `_failed_rules` + `_quarantined_at`) for the rules with `actions`.

    Warn rules never quarantine a row on their own: they are tracked by the pipeline's expectation
    metrics. Both outputs come from the same input; compute them in two datasets of a pipeline.
    """
    with_reasons = df.withColumn("_failed_rules", failed_rules(rule_set, actions))
    valid = with_reasons.where(F.size("_failed_rules") == 0).drop("_failed_rules")
    invalid = with_reasons.where(F.size("_failed_rules") > 0).withColumn("_quarantined_at", F.current_timestamp())
    return valid, invalid

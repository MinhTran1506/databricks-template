"""Run a SQL file on the local Spark session the way a SQL file task runs it: statement by statement.

`spark.sql` takes one statement, so a file is split first. A `;` ends a statement only at the top
level: not inside quotes or comments, and not inside a SQL script block (`BEGIN ... END`, which runs
as one compound statement) or a `CASE ... END`. The closing words of control statements (`END IF`,
`END WHILE`, `END FOR`, `END LOOP`, `END REPEAT`) close nothing that was counted, because those
statements only exist inside a block.

Before splitting, `run` adapts the file to the local session (`for_local_spark`): the few rewrites
are listed there, each for a gap of local Spark that Databricks does not have.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

_TOKEN = re.compile(
    r"""
    (?P<comment>--[^\n]*|/\*.*?\*/)
    |(?P<string>'(?:[^'\\]|\\.|'')*'|"(?:[^"\\]|\\.|"")*"|`[^`]*`)
    |(?P<word>[A-Za-z_][A-Za-z0-9_]*)
    |(?P<semicolon>;)
    |(?P<other>\s+|.)
    """,
    re.DOTALL | re.VERBOSE,
)
_CONTROL_ENDINGS = {"IF", "WHILE", "FOR", "LOOP", "REPEAT"}
# A named parameter marker (`:name`), not the `::` cast operator.
_MARKER = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")
# Rewrites for the local session, applied with strings and comments hidden (see for_local_spark).
_HIDDEN = re.compile(r"\x00(\d+)\x00")
_VIEW = re.compile(r"\b(CREATE\s+(?:OR\s+REPLACE\s+)?)VIEW\b", re.IGNORECASE)
# A plain CTAS: name, optionally CLUSTER BY AUTO, then AS. Tables with more clauses are left alone.
_TABLE_AS = re.compile(
    r"\bCREATE\s+OR\s+REPLACE\s+TABLE\s+([A-Za-z_]\w*)\s+(?:CLUSTER\s+BY\s+AUTO\s+)?AS\b", re.IGNORECASE
)
_SIGNAL_TEXT = re.compile(
    r"\bSIGNAL\s+SQLSTATE\s+(?:VALUE\s+)?\x00\d+\x00\s+SET\s+MESSAGE_TEXT\s*=\s*(\x00\d+\x00)", re.IGNORECASE
)
_SIGNAL_ARGUMENTS = re.compile(
    r"\bSIGNAL\s+USER_RAISED_EXCEPTION\s+SET\s+MESSAGE_ARGUMENTS\s*=\s*([A-Za-z_]\w*)", re.IGNORECASE
)


def _significant(tokens: list[re.Match]) -> bool:
    """True when the tokens hold more than blanks and comments."""
    return any(t.lastgroup != "comment" and t.group().strip() for t in tokens)


def statements(text: str) -> list[str]:
    """Top-level statements of `text`, stripped, without their `;` (comments stay with the next one)."""
    tokens = list(_TOKEN.finditer(text))
    # The word right after each word, with only blanks or comments between (`END IF`, not `END; IF`).
    next_word: dict[int, str] = {}
    previous = None
    for i, token in enumerate(tokens):
        if token.lastgroup == "word":
            if previous is not None:
                next_word[previous] = token.group().upper()
            previous = i
        elif token.lastgroup != "comment" and token.group().strip():
            previous = None
    found, open_blocks, start, pending, closing_word = [], [], 0, [], False
    for i, token in enumerate(tokens):
        pending.append(token)
        if token.lastgroup == "word":
            word = token.group().upper()
            if closing_word:  # the CASE of `END CASE` opens nothing
                closing_word = False
            elif word in ("BEGIN", "CASE"):
                open_blocks.append(word)
            elif word == "END" and next_word.get(i) not in _CONTROL_ENDINGS and open_blocks:
                open_blocks.pop()  # `END`, `END CASE`, or the end of a CASE expression
                closing_word = next_word.get(i) == "CASE"
        elif token.lastgroup == "semicolon" and not open_blocks:
            if _significant(pending[:-1]):
                found.append(text[start : token.start()].strip())
            start, pending = token.end(), []
    if _significant(pending):
        found.append(text[start:].strip())
    return found


def for_local_spark(text: str) -> str:
    """`text` with the rewrites the local session needs (strings and comments are left alone).

    - Persistent views become temporary views: test data is registered as temporary views, and a
      persistent view may not reference one.
    - A plain `CREATE OR REPLACE TABLE <name> [CLUSTER BY AUTO] AS <query>` (the sample data of the
      Synapse examples) becomes a temporary view: local Spark has no Delta to replace a table with,
      and on Windows cannot write table files at all. A table with more clauses (COMMENT, columns)
      is an example's own output and stays as it is; its query is run on its own instead.
    - `SIGNAL` becomes `SELECT raise_error(<message>)`: Spark 4.3 does not parse SIGNAL (Databricks
      SQL and DBR 16.3+ do). Both forms the examples use are covered, `SQLSTATE ... SET MESSAGE_TEXT`
      and `USER_RAISED_EXCEPTION SET MESSAGE_ARGUMENTS = <map variable>` (its `errorMessage`); the
      error is raised with the same message, only the SQLSTATE differs.
    """
    hidden: list[str] = []

    def hide(token: re.Match) -> str:
        if token.lastgroup not in ("string", "comment"):
            return token.group()
        hidden.append(token.group())
        return f"\x00{len(hidden) - 1}\x00"

    masked = _TOKEN.sub(hide, text)
    masked = _VIEW.sub(r"\1TEMPORARY VIEW", masked)
    masked = _TABLE_AS.sub(r"CREATE OR REPLACE TEMPORARY VIEW \1 AS", masked)
    masked = _SIGNAL_TEXT.sub(r"SELECT raise_error(\1)", masked)
    masked = _SIGNAL_ARGUMENTS.sub(r"SELECT raise_error(\1['errorMessage'])", masked)
    return _HIDDEN.sub(lambda marker: hidden[int(marker.group(1))], masked)


def _leading_code(statement: str) -> str:
    """The statement without its leading comments, for prefix checks."""
    return re.sub(r"\A(?:\s|--[^\n]*|/\*.*?\*/)*", "", statement, flags=re.DOTALL)


def steps(
    text: str, args: Mapping[str, object] | None = None, skip: tuple[str, ...] = ()
) -> Iterator[tuple[str, dict[str, object]]]:
    """Each statement of `text` to execute, with the parameters it references.

    Statements starting with a `skip` prefix (case-insensitive, after leading comments) are left
    out. A statement receives only the parameters it references: both the local session and the
    Statement Execution API run one statement per call.
    """
    prefixes = tuple(p.upper() for p in skip)
    for statement in statements(text):
        if prefixes and _leading_code(statement).upper().startswith(prefixes):
            continue
        referenced = set(_MARKER.findall(statement))
        yield statement, {name: value for name, value in (args or {}).items() if name in referenced}


def run(spark: Any, text: str, args: dict[str, object] | None = None, skip: tuple[str, ...] = ("USE CATALOG",)) -> list:
    """Execute every statement of `text` (except those starting with a `skip` prefix); rows of the last.

    The text is adapted with `for_local_spark` first. `USE CATALOG` is skipped by default: the local
    session has one catalog, so tests bind `:schema` to a local schema and the catalog statement has
    nothing to switch to.
    """
    rows: list = []
    for statement, used in steps(for_local_spark(text), args, skip):
        rows = spark.sql(statement, used or None).collect()
    return rows

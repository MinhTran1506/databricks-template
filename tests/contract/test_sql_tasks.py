"""Every SQL file task of every bundle passes exactly the parameters its SQL file reads.

A SQL file task binds its `parameters` to the file's named markers (`:catalog`). A marker the task
does not pass fails the run on the warehouse, after deploy; a parameter the file never reads is
usually a renamed marker. The resource files are read as plain YAML (no CLI needed); the file path
is resolved the way the bundle resolves it, relative to the resource file.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
# Same marker rule as the placeholder templater in .sqlfluff: `:name` not preceded by `:` or a word
# character, so `::` casts do not count. Comments and string literals are removed first ('12:30').
_MARKER = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")
_NOT_CODE = re.compile(r"--[^\n]*|'(?:[^']|'')*'")


def _tasks(job: dict):
    for task in job.get("tasks", []):
        yield task
        if "for_each_task" in task:
            yield task["for_each_task"]["task"]


def _sql_file_tasks():
    resource_files = [*REPO_ROOT.glob("bundles/**/resources/*.yml"), *REPO_ROOT.glob("migration/**/resources/*.yml")]
    for resource_file in sorted(resource_files):
        content = yaml.safe_load(resource_file.read_text(encoding="utf-8")) or {}
        for job_key, job in (content.get("resources") or {}).get("jobs", {}).items():
            for task in _tasks(job):
                if "file" in task.get("sql_task", {}):
                    yield f"{job_key}.{task['task_key']}", resource_file, task["sql_task"]


SQL_FILE_TASKS = list(_sql_file_tasks())


def markers(sql: str) -> set[str]:
    return set(_MARKER.findall(_NOT_CODE.sub(" ", sql)))


def test_markers_ignore_casts_comments_and_strings():
    sql = "-- reads :not_this\nSELECT x::INT, '12:30', IDENTIFIER(:catalog).t WHERE d = :day"
    assert markers(sql) == {"catalog", "day"}


def test_reference_bundle_reports_table_maintenance():
    assert "reference_table_maintenance.report" in [key for key, _, _ in SQL_FILE_TASKS]


def test_reconciliation_bundle_creates_its_report_view():
    assert "reconciliation_wave_01_sales.report_view" in [key for key, _, _ in SQL_FILE_TASKS]


@pytest.mark.parametrize(("key", "resource_file", "sql_task"), SQL_FILE_TASKS, ids=[t[0] for t in SQL_FILE_TASKS])
def test_sql_file_task_parameters_match_the_file(key, resource_file, sql_task):
    path = (resource_file.parent / sql_task["file"]["path"]).resolve()
    assert path.is_file(), f"{key}: {path} does not exist"
    assert set(sql_task.get("parameters", {})) == markers(path.read_text(encoding="utf-8")), key


# `IDENTIFIER(:a || '.' || :b)` (a string expression) is deprecated from Databricks Runtime 18.0;
# Databricks SQL and Runtime 18.0+ take one IDENTIFIER per name part instead. The argument is read to
# its closing parenthesis, so `IDENTIFIER(concat(:a, '.', :b))` and `IDENTIFIER(coalesce(:a) || '.')`
# are found too.
_IDENTIFIER_CALL = re.compile(r"IDENTIFIER\s*\(", re.IGNORECASE)
_STRING_EXPRESSION = re.compile(r"\|\||\bconcat(?:_ws)?\s*\(", re.IGNORECASE)


def string_expression_identifiers(sql: str) -> list[str]:
    """The IDENTIFIER(...) calls whose argument is more than one parameter marker or name."""
    found = []
    for call in _IDENTIFIER_CALL.finditer(sql):
        depth, end = 1, call.end()
        while end < len(sql) and depth:
            depth += {"(": 1, ")": -1}.get(sql[end], 0)
            end += 1
        argument = sql[call.end() : end - 1]
        if _STRING_EXPRESSION.search(argument):
            found.append(sql[call.start() : end])
    return found


def test_the_identifier_check_reads_nested_calls():
    assert string_expression_identifiers("SELECT 1 FROM IDENTIFIER(:a || '.' || :b)") != []
    assert string_expression_identifiers("FROM IDENTIFIER(concat(:a, '.', :b))") != []
    assert string_expression_identifiers("FROM IDENTIFIER(coalesce(:a) || '.' || :b).t") != []
    assert string_expression_identifiers("FROM identifier(CONCAT_WS('.', :a, :b))") != []
    assert string_expression_identifiers("FROM IDENTIFIER(:catalog).IDENTIFIER(:schema).t") == []
    assert string_expression_identifiers("USE SCHEMA IDENTIFIER(:schema); SELECT a || b FROM t") == []


def _sql_texts() -> dict[str, str]:
    """SQL files with comments and string literals removed; SQL kept in Python or YAML as written."""
    texts = {}
    for pattern in ("bundles/**/*.sql", "src/**/*.sql", "migration/**/*.sql", "templates/**/*.sql*"):
        for path in REPO_ROOT.glob(pattern):
            texts[path.relative_to(REPO_ROOT).as_posix()] = _NOT_CODE.sub(" ", path.read_text(encoding="utf-8"))
    for pattern in ("src/**/*.py", "bundles/**/*.py", "migration/**/*.py", "bundles/**/*.yml", "templates/**/*.tmpl"):
        for path in REPO_ROOT.glob(pattern):
            texts[path.relative_to(REPO_ROOT).as_posix()] = path.read_text(encoding="utf-8")
    return texts


def test_identifiers_are_not_concatenated():
    offenders = {name: found for name, text in _sql_texts().items() if (found := string_expression_identifiers(text))}
    assert offenders == {}, "write IDENTIFIER(:catalog).IDENTIFIER(:schema).name"

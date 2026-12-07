"""tests/sql_script.py: SQL files split into statements and run on the local session."""

from __future__ import annotations

import pytest

from sql_script import for_local_spark, run, statements


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("SELECT 1; SELECT 2;", ["SELECT 1", "SELECT 2"]),
        ("SELECT 1", ["SELECT 1"]),  # the last statement needs no `;`
        ("SELECT 'a;b'; SELECT \"c;d\"", ["SELECT 'a;b'", 'SELECT "c;d"']),
        ("SELECT 'it''s; fine'; SELECT 2", ["SELECT 'it''s; fine'", "SELECT 2"]),
        ("-- a; comment\nSELECT 1; /* b; c */ SELECT 2", ["-- a; comment\nSELECT 1", "/* b; c */ SELECT 2"]),
        ("SELECT 1;\n-- only a comment\n", ["SELECT 1"]),  # trailing comments are not a statement
    ],
)
def test_statements_split_on_top_level_semicolons(text, expected):
    assert statements(text) == expected


def test_a_script_block_is_one_statement():
    script = """USE SCHEMA IDENTIFIER(:schema);
BEGIN
  DECLARE n INT DEFAULT 0;
  IF n = 0 THEN
    SET n = 1;
  END IF;
  WHILE n < 3 DO
    SET n = n + 1;
  END WHILE;
  BEGIN
    SELECT n;
  END;
  CASE WHEN n > 1 THEN SELECT 'big'; ELSE SELECT 'small'; END CASE;
END;
SELECT 2;"""
    parts = statements(script)
    assert [p.split(None, 1)[0] for p in parts] == ["USE", "BEGIN", "SELECT"]
    assert parts[1].rstrip().endswith("END")


def test_case_expressions_do_not_close_a_block():
    script = "BEGIN\n  SELECT CASE WHEN 1 = 1 THEN 'a' END AS x;\n  SELECT 2;\nEND;\nSELECT 3"
    assert len(statements(script)) == 2


def test_run_skips_use_catalog_and_binds_parameters(spark):
    # `default` exists already: creating a schema writes a folder, which needs winutils on Windows.
    rows = run(
        spark,
        "USE CATALOG IDENTIFIER(:catalog);\nUSE SCHEMA IDENTIFIER(:schema);\nSELECT current_schema() AS s, :n + 1 AS v;",
        {"catalog": "unused", "schema": "default", "n": 41},
    )
    assert [(r.s, r.v) for r in rows] == [("default", 42)]


@pytest.mark.parametrize(
    ("databricks", "local"),
    [
        ("CREATE OR REPLACE VIEW v AS SELECT 1", "CREATE OR REPLACE TEMPORARY VIEW v AS SELECT 1"),
        ("create view v as select 1", "create TEMPORARY VIEW v as select 1"),
        (
            "SIGNAL SQLSTATE '22023' SET MESSAGE_TEXT = 'load_date must be a past date';",
            "SELECT raise_error('load_date must be a past date');",
        ),
        (
            "SIGNAL USER_RAISED_EXCEPTION\n    SET MESSAGE_ARGUMENTS = error_arguments;",
            "SELECT raise_error(error_arguments['errorMessage']);",
        ),
        ("SELECT 'CREATE VIEW' AS s", "SELECT 'CREATE VIEW' AS s"),  # strings stay as they are
        # Sample tables (CTAS): temporary views, with or without CLUSTER BY AUTO.
        ("CREATE OR REPLACE TABLE t\nCLUSTER BY AUTO\nAS\nSELECT 1", "CREATE OR REPLACE TEMPORARY VIEW t AS\nSELECT 1"),
        ("create or replace table t as select 1", "CREATE OR REPLACE TEMPORARY VIEW t AS select 1"),
        # A table with more clauses (COMMENT) is the example's own output: left for the workspace.
        (
            "CREATE OR REPLACE TABLE f\nCLUSTER BY AUTO\nCOMMENT 'x'\nAS\nSELECT 1",
            "CREATE OR REPLACE TABLE f\nCLUSTER BY AUTO\nCOMMENT 'x'\nAS\nSELECT 1",
        ),
    ],
)
def test_for_local_spark_rewrites_what_local_spark_lacks(databricks, local):
    assert for_local_spark(databricks) == local


def test_run_raises_the_signalled_message(spark):
    script = """BEGIN
  DECLARE error_arguments MAP<STRING, STRING>;
  SET error_arguments = map('errorMessage', 'no rows for ' || :load_date);
  IF true THEN
    SIGNAL USER_RAISED_EXCEPTION SET MESSAGE_ARGUMENTS = error_arguments;
  END IF;
END"""
    with pytest.raises(Exception, match="no rows for 2026-01-15"):
        run(spark, script, {"load_date": "2026-01-15"})

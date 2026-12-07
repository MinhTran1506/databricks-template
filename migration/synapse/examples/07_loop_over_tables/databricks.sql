-- 07 WHILE loop over a control table with sp_executesql -> FOR loop with EXECUTE IMMEDIATE.
--
-- Run as a SQL file task with parameters catalog, schema and load_date (yyyy-MM-dd). load_checks has
-- one row per table to check: table_name (a name in this schema, or schema.table), date_column,
-- row_filter (an extra SQL predicate, '' or NULL for none) and is_active.
--
-- What changes:
-- - The numbered temp table and WHILE loop -> FOR c AS (query) DO ... END FOR: the loop reads the rows
--   of the query, columns as c.<name> (DBR 16.3+; cursors also exist from DBR 18.1, FOR is simpler).
-- - The statement is still built, because row_filter is SQL text from the control table. Everything
--   else travels as parameters: names through IDENTIFIER, values through USING, as in example 06.
--   row_filter must come from a governed table (reviewed, written by the platform team), never
--   from user input. Migrated control rows still hold T-SQL ([brackets], ISNULL, GETDATE(),
--   comparisons that relied on the case-insensitive collation): convert them like code, a
--   transpiler does not read table contents.
-- - sp_executesql ... @rows OUTPUT -> EXECUTE IMMEDIATE ... INTO row_count (one-row result).
--   USING takes the loop's columns (expressions, not literals or variables): DBR 17.3+.
--   [STATUS UNCONFIRMED] INTO a variable declared in the script is not shown in the documentation;
--   the workspace integration suite runs this file unmodified.
-- - THROW with a computed message -> SIGNAL USER_RAISED_EXCEPTION SET MESSAGE_ARGUMENTS: MESSAGE_TEXT
--   takes only a literal, the errorMessage argument takes the variable.
-- - The script ends with the counts it checked: the task output shows them.
-- - With many tables, or checks that take minutes, prefer a for_each job task over the control rows
--   (parallel, retried per table, one run page each); the loop suits quick checks.

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

-- The SQL linter (sqlfluff 4.6) parses SQL scripting but not its layout: it reads `SET x = ...` in a
-- block as a configuration SET (VAR is not allowed there) and script variables as columns.
-- noqa: disable=LT01,LT02,RF03
BEGIN
    DECLARE row_count BIGINT;
    DECLARE checked ARRAY<STRUCT<table_name: STRING, row_count: BIGINT>> DEFAULT array();
    DECLARE empty_tables ARRAY<STRING> DEFAULT array();
    DECLARE error_arguments MAP<STRING, STRING>;

    -- Each control row brings its count statement: a fixed text plus the row's extra predicate.
    FOR c AS (
        SELECT
            table_name,
            date_column,
            'SELECT count(*) FROM IDENTIFIER(:table_name) WHERE IDENTIFIER(:date_column) = :load_date'
            || if(coalesce(row_filter, '') = '', '', ' AND (' || row_filter || ')') AS count_statement
        FROM load_checks
        WHERE is_active
        ORDER BY table_name
    ) DO
        EXECUTE IMMEDIATE c.count_statement
            INTO row_count
            USING c.table_name AS table_name, c.date_column AS date_column, :load_date AS load_date;
        SET checked = array_append(checked, named_struct('table_name', c.table_name, 'row_count', row_count));
        IF row_count = 0 THEN
            SET empty_tables = array_append(empty_tables, c.table_name);
        END IF;
    END FOR;

    IF size(empty_tables) > 0 THEN
        SET error_arguments = map(
            'errorMessage', 'No rows for ' || :load_date || ' in: ' || array_join(empty_tables, ', ')
        );
        SIGNAL USER_RAISED_EXCEPTION SET MESSAGE_ARGUMENTS = error_arguments;
    END IF;

    SELECT inline(checked);
END;
-- noqa: enable=LT01,LT02,RF03

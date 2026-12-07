-- 05 Stored procedure -> SQL script (BEGIN ... END) run by a SQL file task.
--
-- Run as a SQL file task with parameters catalog, schema and load_date (yyyy-MM-dd), a job parameter
-- (the backfill pattern, reference scenario s09, runs such a task once per day of a range). An empty
-- load_date is the day before today, so a scheduled run needs no date; today or later is refused.
-- Loads one day of fact_sales_daily (the table of example 01) and writes a row to load_log either way.
--
-- What changes:
-- - The procedure's parameter becomes a parameter marker, checked and typed once (try_cast); an
--   empty value falls back to yesterday, because the job passes one on every scheduled run.
-- - THROW 50001, '...' -> SIGNAL SQLSTATE '22023' (literal message; for a computed message see
--   example 07, SIGNAL USER_RAISED_EXCEPTION SET MESSAGE_ARGUMENTS).
-- - BEGIN TRY / BEGIN CATCH -> DECLARE EXIT HANDLER FOR SQLEXCEPTION: GET DIAGNOSTICS reads the
--   message (ERROR_MESSAGE()), RESIGNAL raises the error again (THROW;) so the task and the job run fail.
--   The handler covers the whole script, the validation too: a rejected load_date is logged as
--   failed (load_date NULL when it is not a date), where the T-SQL THROW, outside TRY, logs nothing.
-- - #day_orders + DELETE + INSERT in a transaction -> one INSERT INTO ... REPLACE WHERE: Delta replaces
--   the rows matching the predicate and inserts the new ones in one atomic commit, so there is no
--   transaction to roll back and no temporary table. (When an intermediate result is reused by
--   several statements, use a temporary view, or a temporary table on DBSQL / DBR 18.1+.)
-- - @@ROWCOUNT -> count the rows of the day after the replace.
-- - Scripting (SIGNAL, RESIGNAL, GET DIAGNOSTICS, handlers): Databricks SQL and DBR 16.3+.
--   [STATUS UNCONFIRMED] the jobs documentation does not state that a SQL file task runs a compound
--   statement; the workspace integration suite runs this file. Fallback: a notebook task with the
--   script alone in a SQL cell.
--
-- Alternative: keep a procedure (Databricks SQL / DBR 17.0+, Unity Catalog):
--   CREATE OR REPLACE PROCEDURE load_daily_sales(load_date DATE)
--   LANGUAGE SQL SQL SECURITY INVOKER AS BEGIN ... END;   -- the body below
--   CALL load_daily_sales(DATE'2026-01-15');
-- Choose it when other SQL (scripts, analysts, other procedures) must call the logic by name. For a
-- step of a job the file is simpler: versioned and deployed with the bundle, no object to keep in sync.
-- Needs Delta and scripting statements local Spark lacks: runs in the workspace integration suite.

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

CREATE TABLE IF NOT EXISTS load_log (
    procedure_name STRING NOT NULL,
    load_date DATE,
    row_count BIGINT,
    status STRING NOT NULL,
    message STRING,
    logged_at TIMESTAMP NOT NULL
)
CLUSTER BY AUTO
COMMENT 'One row per run of a converted load procedure (Synapse migration example 05).';

-- The SQL linter (sqlfluff 4.6) parses SQL scripting but not its layout: it reads `SET x = ...` in a
-- block as a configuration SET (VAR is not allowed there), script variables as columns, and REPLACE
-- WHERE as a WHERE clause that should start a line.
-- noqa: disable=LT01,LT02,LT14,RF03
BEGIN
    DECLARE load_date DATE DEFAULT
        CASE WHEN trim(:load_date) = '' THEN date_sub(current_date(), 1) ELSE try_cast(:load_date AS DATE) END;
    DECLARE row_count BIGINT;
    DECLARE error_message STRING;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        GET DIAGNOSTICS CONDITION 1 error_message = MESSAGE_TEXT;
        INSERT INTO load_log (procedure_name, load_date, row_count, status, message, logged_at)
        VALUES ('load_daily_sales', load_date, NULL, 'failed', error_message, current_timestamp());
        RESIGNAL;
    END;

    IF load_date IS NULL OR load_date >= current_date() THEN
        SIGNAL SQLSTATE '22023' SET MESSAGE_TEXT = 'load_date must be a date before today (yyyy-MM-dd)';
    END IF;

    INSERT INTO fact_sales_daily
    REPLACE WHERE order_date = load_date
    SELECT
        o.order_date,
        o.outlet_id,
        o.product_id,
        sum(o.qty) AS qty,
        sum(o.amount) AS amount,
        count(*) AS order_lines
    FROM orders AS o
    WHERE o.order_date = load_date
    GROUP BY o.order_date, o.outlet_id, o.product_id;

    SET row_count = (SELECT count(*) FROM fact_sales_daily WHERE order_date = load_date);

    INSERT INTO load_log (procedure_name, load_date, row_count, status, message, logged_at)
    VALUES ('load_daily_sales', load_date, row_count, 'succeeded', NULL, current_timestamp());
END;
-- noqa: enable=LT01,LT02,LT14,RF03

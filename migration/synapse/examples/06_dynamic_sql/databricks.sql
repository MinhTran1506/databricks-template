-- 06 Dynamic SQL for object names and optional filters -> one static, parameterized query.
--
-- Run as a SQL file task with parameters catalog, schema, table_name, date_column, since (yyyy-MM-dd)
-- and channel ('' for every channel). Task parameters arrive as strings; since is compared to a DATE
-- column and cast implicitly.
--
-- What changes:
-- - Most T-SQL dynamic SQL exists to put a name into a statement. IDENTIFIER(:name) does that in a
--   static statement (DBR 13.3+): the name is a parameter, never text, so nothing can be injected and
--   no QUOTENAME is needed. It works for tables, columns, functions, schemas and catalogs.
-- - An optional filter needs no statement building either: (:channel = '' OR channel = :channel).
-- - The Synapse collation's match (case-insensitive, trailing spaces ignored) is kept with COLLATE
--   UNICODE_CI_RTRIM (DBR 16.2+).
-- - Build a statement with EXECUTE IMMEDIATE only when its text is data, for example predicates kept
--   in a control table (example 07), or for statements IDENTIFIER is not accepted in.

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

SELECT count(*) AS row_count
FROM IDENTIFIER(:table_name)
WHERE
    IDENTIFIER(:date_column) >= :since
    AND (:channel = '' OR channel COLLATE UNICODE_CI_RTRIM = :channel);

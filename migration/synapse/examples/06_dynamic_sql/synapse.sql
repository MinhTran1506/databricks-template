-- 06 Dynamic SQL for object names and optional filters: sp_executesql (Synapse).
--
-- Counts the rows of any table since a date, optionally for one sales channel. The names are
-- concatenated into the statement (QUOTENAME against injection), the values are sp_executesql
-- parameters.
-- Converted: databricks.sql in this folder.

CREATE PROCEDURE dw.usp_count_rows_since
    @schema_name SYSNAME,
    @table_name SYSNAME,
    @date_column SYSNAME,
    @since DATE,
    @channel NVARCHAR(20)  -- NULL for every channel: dedicated SQL pools have no parameter defaults
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @sql NVARCHAR(4000) =
        N'SELECT COUNT_BIG(*) AS row_count FROM ' + QUOTENAME(@schema_name) + N'.' + QUOTENAME(@table_name)
        + N' WHERE ' + QUOTENAME(@date_column) + N' >= @since';

    IF @channel IS NOT NULL
        SET @sql = @sql + N' AND channel = @channel';

    EXEC sp_executesql
        @sql,
        N'@since DATE, @channel NVARCHAR(20)',
        @since = @since,
        @channel = @channel;
END;

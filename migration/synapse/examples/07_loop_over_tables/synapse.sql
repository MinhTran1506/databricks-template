-- 07 Loop over a control table with dynamic SQL: WHILE + sp_executesql (Synapse).
--
-- Checks that every active table of dw.load_checks received rows for the load date (rows matching
-- the table's optional extra predicate, row_filter) and fails naming the empty ones. Dedicated SQL
-- pools have no cursors, so the loop walks a numbered temp table.
-- Converted: databricks.sql in this folder.

CREATE PROCEDURE dw.usp_check_daily_loads
    @load_date DATE
AS
BEGIN
    SET NOCOUNT ON;

    IF OBJECT_ID('tempdb..#checks') IS NOT NULL
        DROP TABLE #checks;

    CREATE TABLE #checks
    WITH (DISTRIBUTION = ROUND_ROBIN)
    AS
    SELECT
        ROW_NUMBER() OVER (ORDER BY c.table_name) AS seq,
        c.schema_name,
        c.table_name,
        c.date_column,
        ISNULL(c.row_filter, N'') AS row_filter
    FROM dw.load_checks AS c
    WHERE c.is_active = 1;

    DECLARE @i INT = 1;
    DECLARE @n INT;
    DECLARE @sql NVARCHAR(4000);
    DECLARE @rows BIGINT;
    DECLARE @empty NVARCHAR(4000) = N'';
    DECLARE @message NVARCHAR(4000);

    SET @n = (SELECT COUNT(*) FROM #checks);

    WHILE @i <= @n
    BEGIN
        SET @sql = (
            SELECT
                N'SET @rows = (SELECT COUNT_BIG(*) FROM ' + QUOTENAME(schema_name) + N'.' + QUOTENAME(table_name)
                + N' WHERE ' + QUOTENAME(date_column) + N' = @load_date'
                + CASE WHEN row_filter = N'' THEN N'' ELSE N' AND (' + row_filter + N')' END
                + N')'
            FROM #checks
            WHERE seq = @i
        );

        EXEC sp_executesql
            @sql,
            N'@load_date DATE, @rows BIGINT OUTPUT',
            @load_date = @load_date,
            @rows = @rows OUTPUT;

        IF @rows = 0
            SET @empty = @empty + CASE WHEN @empty = N'' THEN N'' ELSE N', ' END
                + (SELECT table_name FROM #checks WHERE seq = @i);

        SET @i = @i + 1;
    END;

    IF @empty <> N''
    BEGIN
        SET @message = N'No rows for ' + CONVERT(NCHAR(10), @load_date, 23) + N' in: ' + @empty;
        THROW 50002, @message, 1;
    END;
END;

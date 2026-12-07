-- 05 Stored procedure: parameter check, temp table, delete + insert of one day, error log (Synapse).
--
-- Loads one day of dw.fact_sales_daily (the table of example 01) and writes a row to dw.load_log
-- either way. Written for a dedicated SQL pool: INSERT ... VALUES takes literals and variables only
-- (hence @now and @message), @@ROWCOUNT is not available (the rows are counted), and the temp table
-- is created with CTAS.
-- Converted: databricks.sql in this folder.

CREATE PROCEDURE dw.usp_load_daily_sales
    @load_date DATE
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @now DATETIME2 = GETDATE();
    DECLARE @rows BIGINT;
    DECLARE @message NVARCHAR(4000);

    IF @load_date IS NULL OR @load_date >= CAST(@now AS DATE)
        THROW 50001, 'load_date must be a date before today', 1;

    BEGIN TRY
        IF OBJECT_ID('tempdb..#day_orders') IS NOT NULL
            DROP TABLE #day_orders;

        CREATE TABLE #day_orders
        WITH (DISTRIBUTION = ROUND_ROBIN)
        AS
        SELECT
            o.outlet_id,
            o.product_id,
            SUM(o.qty) AS qty,
            SUM(o.amount) AS amount,
            COUNT_BIG(*) AS order_lines
        FROM dw.orders AS o
        WHERE o.order_date = @load_date
        GROUP BY o.outlet_id, o.product_id;

        SET @rows = (SELECT COUNT_BIG(*) FROM #day_orders);

        BEGIN TRANSACTION;

        DELETE FROM dw.fact_sales_daily
        WHERE order_date = @load_date;

        INSERT INTO dw.fact_sales_daily (order_date, outlet_id, product_id, qty, amount, order_lines)
        SELECT
            @load_date,
            d.outlet_id,
            d.product_id,
            d.qty,
            d.amount,
            d.order_lines
        FROM #day_orders AS d;

        COMMIT TRANSACTION;

        INSERT INTO dw.load_log (procedure_name, load_date, row_count, status, message, logged_at)
        VALUES ('usp_load_daily_sales', @load_date, @rows, 'succeeded', NULL, @now);
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;

        SET @message = ERROR_MESSAGE();
        INSERT INTO dw.load_log (procedure_name, load_date, row_count, status, message, logged_at)
        VALUES ('usp_load_daily_sales', @load_date, NULL, 'failed', @message, @now);

        THROW;
    END CATCH;
END;

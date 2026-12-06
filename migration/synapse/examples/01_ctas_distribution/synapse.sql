-- 01 CTAS with distribution, columnstore and statistics (Synapse dedicated SQL pool).
--
-- The usual rebuild pattern of a dedicated pool: CTAS into a new table (hash-distributed on the
-- join key, clustered columnstore), swap it in with RENAME OBJECT so readers never see a half-built
-- table, drop the old one, then create the statistics the optimizer needs.
-- Converted: databricks.sql in this folder.

IF OBJECT_ID('dw.fact_sales_daily_new') IS NOT NULL
    DROP TABLE dw.fact_sales_daily_new;

CREATE TABLE dw.fact_sales_daily_new
WITH (
    DISTRIBUTION = HASH(outlet_id),
    CLUSTERED COLUMNSTORE INDEX
)
AS
SELECT
    o.order_date,
    o.outlet_id,
    o.product_id,
    SUM(o.qty) AS qty,
    SUM(o.amount) AS amount,
    COUNT_BIG(*) AS order_lines
FROM dw.orders AS o
GROUP BY o.order_date, o.outlet_id, o.product_id;

IF OBJECT_ID('dw.fact_sales_daily') IS NOT NULL
    RENAME OBJECT dw.fact_sales_daily TO fact_sales_daily_old;

RENAME OBJECT dw.fact_sales_daily_new TO fact_sales_daily;

IF OBJECT_ID('dw.fact_sales_daily_old') IS NOT NULL
    DROP TABLE dw.fact_sales_daily_old;

CREATE STATISTICS st_fact_sales_daily_order_date ON dw.fact_sales_daily (order_date);
CREATE STATISTICS st_fact_sales_daily_product_id ON dw.fact_sales_daily (product_id);

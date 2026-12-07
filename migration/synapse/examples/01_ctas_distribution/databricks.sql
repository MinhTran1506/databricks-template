-- 01 CTAS with distribution, columnstore and statistics -> CREATE OR REPLACE TABLE ... CLUSTER BY AUTO.
--
-- Run as a SQL file task with parameters catalog and schema (the target of the migrated table).
--
-- What changes:
-- - DISTRIBUTION and CLUSTERED COLUMNSTORE INDEX have no equivalent and need none: Delta stores
--   columns (Parquet), compute is not tied to distributions. CLUSTER BY AUTO lets predictive
--   optimization choose and evolve the clustering keys from the queries it sees (Unity Catalog
--   managed table with predictive optimization enabled).
-- - The CTAS + RENAME OBJECT swap becomes one statement: CREATE OR REPLACE TABLE commits atomically,
--   readers see the old version until then, and the replaced version stays in the table history
--   (time travel, RESTORE) instead of a dropped _old table.
-- - CREATE STATISTICS goes away: predictive optimization collects statistics (ANALYZE) itself.
-- - COUNT_BIG(*) is count(*), which is BIGINT already.
--
-- Rebuilding a whole fact table each run is what the Synapse code did; for large facts prefer an
-- incremental load (the day-by-day replacement of example 05, or a pipeline materialized view).

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

CREATE OR REPLACE TABLE fact_sales_daily
CLUSTER BY AUTO
COMMENT 'Daily sales by outlet and product, rebuilt from orders (Synapse migration example 01).'
AS
SELECT
    o.order_date,
    o.outlet_id,
    o.product_id,
    sum(o.qty) AS qty,
    sum(o.amount) AS amount,
    count(*) AS order_lines
FROM orders AS o
GROUP BY o.order_date, o.outlet_id, o.product_id;

-- Sample data of the Synapse migration examples: the tables their scripts read.
--
-- Run as a SQL file task with parameters catalog and schema: the first task of the job
-- reference_sql_examples (bundles/reference), before the example files, in the sql_examples schema
-- of the reference catalog. Every run puts the same rows back and removes what the examples wrote,
-- so their results are fixed and tests/integration/test_sql_examples.py can check them. The unit
-- tests (tests/unit/test_synapse_examples.py) load this file into the local Spark session too, where
-- each table becomes a temporary view (tests/sql_script.py), so both run the examples on one data set.
--
-- Values are cast to the column types of the Synapse tables (INT keys, DECIMAL(18,2) amounts): the
-- examples see the same types in both places. The comment above a row names the case it covers.

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

-- Outlets (points of sale).
CREATE OR REPLACE TABLE outlets
CLUSTER BY AUTO
AS
SELECT
    cast(outlet_id AS INT) AS outlet_id,
    cast(outlet_name AS STRING) AS outlet_name,
    cast(region AS STRING) AS region,
    cast(city AS STRING) AS city,
    cast(opened_on AS DATE) AS opened_on,
    cast(closed_on AS DATE) AS closed_on
FROM VALUES
        -- Trailing spaces (LEN ignores them); opened at a month end (DATEDIFF counts boundaries).
        (1, 'Corner Shop  ', 'North', 'Leeds', '2025-01-31', NULL),
        -- No city: `+` gives NULL, CONCAT does not.
        (2, 'Metro Market', 'South', NULL, '2024-12-15', NULL),
        -- No orders.
        (3, 'Kiosk 7', NULL, NULL, '2025-06-01', '2026-02-28')
        AS t (outlet_id, outlet_name, region, city, opened_on, closed_on);

-- Order lines.
CREATE OR REPLACE TABLE orders
CLUSTER BY AUTO
AS
SELECT
    cast(order_id AS BIGINT) AS order_id,
    cast(outlet_id AS INT) AS outlet_id,
    cast(product_id AS INT) AS product_id,
    cast(order_date AS DATE) AS order_date,
    cast(qty AS INT) AS qty,
    cast(amount AS DECIMAL(18, 2)) AS amount,
    cast(channel AS STRING) AS channel,
    cast(channel_code AS STRING) AS channel_code,
    cast(promo_codes AS STRING) AS promo_codes
FROM VALUES
        -- TRY_CONVERT accepts the leading space of ' 7'.
        (101, 1, 10, '2025-02-01', 120, '360.00', 'Online', ' 7', 'SPRING,promo10'),
        (102, 1, 20, '2026-01-15', 24, '96.00', 'store', 'x', NULL),
        -- STRING_SPLIT keeps the empty part of 'A,,B'.
        (103, 2, 10, '2026-01-15', 6, '18.00', 'online', '12', 'A,,B'),
        -- Blank code: TRY_CONVERT gives 0 (try_cast gives NULL).
        (104, 2, 30, '2026-01-16', 12, '100.00', 'Store', '', ''),
        -- Outlet 4 is not in outlets.
        (105, 4, 20, '2026-01-16', 1, '4.00', 'store', '3', 'PROMO'),
        -- Same day and product as 103; the trailing space of 'online ' is ignored by T-SQL `=`.
        (106, 2, 10, '2026-01-15', 4, '12.00', 'online ', '12', NULL)
        AS t (order_id, outlet_id, product_id, order_date, qty, amount, channel, channel_code, promo_codes);

-- Products.
CREATE OR REPLACE TABLE products
CLUSTER BY AUTO
AS
SELECT
    cast(product_id AS INT) AS product_id,
    cast(product_name AS STRING) AS product_name,
    cast(brand AS STRING) AS brand,
    cast(category AS STRING) AS category
FROM VALUES
        -- Lower case: sorts first only case-insensitively (the Synapse collation).
        (10, 'cola 330ml', 'Fizz', 'Soft drinks'),
        (20, 'Crisps Salted', 'Crunch', 'Snacks'),
        (30, 'Water 1l', 'Aqua', 'Water'),
        -- Never ordered.
        (40, 'Juice 1l', 'Fizz', 'Soft drinks')
        AS t (product_id, product_name, brand, category);

-- Invoices.
CREATE OR REPLACE TABLE invoices
CLUSTER BY AUTO
AS
SELECT
    cast(invoice_id AS INT) AS invoice_id,
    cast(outlet_id AS INT) AS outlet_id,
    cast(invoice_date AS DATE) AS invoice_date,
    cast(amount AS DECIMAL(18, 2)) AS amount
FROM VALUES
        (1, 1, '2026-01-15', '96.00'),
        (2, 2, '2026-01-16', '118.00')
        AS t (invoice_id, outlet_id, invoice_date, amount);

-- Control table of example 07: one row per table to check.
CREATE OR REPLACE TABLE load_checks
CLUSTER BY AUTO
AS
SELECT
    cast(table_name AS STRING) AS table_name,
    cast(date_column AS STRING) AS date_column,
    cast(row_filter AS STRING) AS row_filter,
    cast(is_active AS BOOLEAN) AS is_active
FROM VALUES
        ('orders', 'order_date', "channel <> 'test'", TRUE),
        -- Invoice 1 (96.00) does not count.
        ('invoices', 'invoice_date', 'amount > 100', TRUE),
        -- Inactive: products has no valid_from, a query would fail.
        ('products', 'valid_from', '', FALSE)
        AS t (table_name, date_column, row_filter, is_active);

-- Example 04: today's full extract of the outlet master, and dim_outlet as yesterday's run left it.
CREATE OR REPLACE TABLE outlets_extract
CLUSTER BY AUTO
AS
SELECT
    cast(outlet_id AS INT) AS outlet_id,
    cast(outlet_name AS STRING) AS outlet_name,
    cast(region AS STRING) AS region,
    cast(city AS STRING) AS city
FROM VALUES
        -- Unchanged: the MERGE leaves the row and its updated_at alone.
        (1, 'Corner Shop  ', 'North', 'Leeds'),
        -- City NULL -> '': IS DISTINCT FROM sees the change (the T-SQL ISNULL(a, '') <> ISNULL(b, '') did not).
        (2, 'Metro Market', 'South', ''),
        -- New outlet: inserted. Outlet 3 is missing from the extract: deleted.
        (5, 'Harbour Club', 'West', 'Hull')
        AS t (outlet_id, outlet_name, region, city);

CREATE OR REPLACE TABLE dim_outlet
CLUSTER BY AUTO
AS
SELECT
    cast(outlet_id AS INT) AS outlet_id,
    cast(outlet_name AS STRING) AS outlet_name,
    cast(region AS STRING) AS region,
    cast(city AS STRING) AS city,
    cast(updated_at AS TIMESTAMP) AS updated_at
FROM VALUES
        (1, 'Corner Shop  ', 'North', 'Leeds', '2026-01-15 06:00:00'),
        (2, 'Metro Market', 'South', NULL, '2026-01-15 06:00:00'),
        (3, 'Kiosk 7', NULL, NULL, '2026-01-15 06:00:00')
        AS t (outlet_id, outlet_name, region, city, updated_at);

-- What the examples write: 01 replaces fact_sales_daily itself; 05 appends to load_log and 08 adds to
-- dim_product, so both start empty on every run.
DROP TABLE IF EXISTS load_log;
DROP TABLE IF EXISTS dim_product;

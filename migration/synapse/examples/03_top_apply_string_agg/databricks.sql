-- 03 TOP WITH TIES, CROSS APPLY, OUTER APPLY STRING_SPLIT, STRING_AGG -> QUALIFY, LATERAL, string_agg.
--
-- Run as a SQL file task with parameters catalog and schema.
--
-- What changes:
-- - TOP (n) WITH TIES ... ORDER BY x  -> QUALIFY rank() OVER (ORDER BY x) <= n  (rank gives ties the
--   same number; row_number() would be plain TOP n). LIMIT n is TOP n without ties, and a view keeps
--   no order: sort in the query that reads it.
-- - CROSS APPLY (SELECT TOP 1 ... ORDER BY)  -> a join + QUALIFY row_number() = 1 per outlet: one pass
--   over orders instead of a subquery per outlet. OUTER APPLY is the same with a LEFT JOIN (outlets
--   without orders keep one row of NULLs, which row_number() numbers 1).
-- - OUTER APPLY STRING_SPLIT(s, ',')  -> LATERAL VIEW OUTER explode(split(s, ',')): split keeps empty
--   parts like STRING_SPLIT, OUTER keeps a NULL list as one NULL row like OUTER APPLY (CROSS APPLY ->
--   LATERAL VIEW without OUTER). split takes a regular expression: escape | . * and friends ('\\|').
-- - STRING_AGG(x, ', ') WITHIN GROUP (ORDER BY x)  -> string_agg(DISTINCT x, ', ') WITHIN GROUP (ORDER
--   BY x) (DBR 16.4+); DISTINCT replaces the T-SQL subquery. The T-SQL DISTINCT and ORDER BY follow
--   the case-insensitive collation ('apple' before 'Banana', 'Apple' and 'apple' one value); give
--   the value, the separator and the ORDER BY the same collation (the separator too, or the
--   arguments' collations conflict). The list keeps that collation.
-- - GO separates batches for SQL tools; a SQL file task splits on semicolons and needs none.

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

CREATE OR REPLACE VIEW v_top_products
COMMENT 'The two best-selling products and every product tied with them (Synapse migration example 03).'
AS
SELECT
    o.product_id,
    sum(o.amount) AS sales_amount
FROM orders AS o
GROUP BY o.product_id
QUALIFY rank() OVER (ORDER BY sales_amount DESC) <= 2;

CREATE OR REPLACE VIEW v_outlet_latest_order
COMMENT 'The latest order of each outlet that has orders (Synapse migration example 03).'
AS
SELECT
    t.outlet_id,
    t.outlet_name,
    o.order_id,
    o.order_date,
    o.amount
FROM outlets AS t
INNER JOIN orders AS o
    ON t.outlet_id = o.outlet_id
QUALIFY row_number() OVER (PARTITION BY t.outlet_id ORDER BY o.order_date DESC, o.order_id DESC) = 1;

CREATE OR REPLACE VIEW v_order_promos
COMMENT 'One row per promotion code of an order; orders without codes have one NULL row (Synapse migration example 03).'
AS
SELECT
    o.order_id,
    trim(p.promo_code) AS promo_code
FROM orders AS o
    LATERAL VIEW OUTER explode(split(o.promo_codes, ',')) p AS promo_code;

CREATE OR REPLACE VIEW v_outlet_products
COMMENT 'The products each outlet ordered, as one sorted list (Synapse migration example 03).'
AS
SELECT
    o.outlet_id,
    string_agg(
        DISTINCT p.product_name COLLATE UNICODE_CI_RTRIM, ', ' COLLATE UNICODE_CI_RTRIM
    ) WITHIN GROUP (ORDER BY p.product_name COLLATE UNICODE_CI_RTRIM) AS products
FROM orders AS o
INNER JOIN products AS p
    ON o.product_id = p.product_id
GROUP BY o.outlet_id;

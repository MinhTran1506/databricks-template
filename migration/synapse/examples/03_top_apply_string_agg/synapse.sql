-- 03 TOP WITH TIES, CROSS APPLY, OUTER APPLY STRING_SPLIT and STRING_AGG (Synapse).
--
-- Four reporting views over orders, outlets and products.
-- Converted: databricks.sql in this folder.

-- The best-selling products: TOP (2) WITH TIES keeps every product tied with the second.
CREATE VIEW dw.v_top_products
AS
SELECT TOP (2) WITH TIES
    o.product_id,
    SUM(o.amount) AS sales_amount
FROM dw.orders AS o
GROUP BY o.product_id
ORDER BY SUM(o.amount) DESC;
GO

-- The latest order of each outlet: CROSS APPLY runs the TOP 1 subquery per outlet and drops outlets
-- without orders.
CREATE VIEW dw.v_outlet_latest_order
AS
SELECT
    t.outlet_id,
    t.outlet_name,
    l.order_id,
    l.order_date,
    l.amount
FROM dw.outlets AS t
CROSS APPLY (
    SELECT TOP (1)
        o.order_id,
        o.order_date,
        o.amount
    FROM dw.orders AS o
    WHERE o.outlet_id = t.outlet_id
    ORDER BY o.order_date DESC, o.order_id DESC
) AS l;
GO

-- One row per promotion code of an order (comma-separated list); OUTER APPLY keeps orders without
-- codes. STRING_SPLIT keeps empty parts ('A,,B' gives 'A', '', 'B') and returns no row for NULL.
CREATE VIEW dw.v_order_promos
AS
SELECT
    o.order_id,
    LTRIM(RTRIM(p.value)) AS promo_code
FROM dw.orders AS o
OUTER APPLY STRING_SPLIT(o.promo_codes, ',') AS p;
GO

-- The products each outlet ordered, as one sorted list. STRING_AGG has no DISTINCT in T-SQL, so
-- the names are made distinct first.
CREATE VIEW dw.v_outlet_products
AS
SELECT
    d.outlet_id,
    STRING_AGG(d.product_name, ', ') WITHIN GROUP (ORDER BY d.product_name) AS products
FROM (
    SELECT DISTINCT
        o.outlet_id,
        p.product_name
    FROM dw.orders AS o
    INNER JOIN dw.products AS p
        ON o.product_id = p.product_id
) AS d
GROUP BY d.outlet_id;
GO

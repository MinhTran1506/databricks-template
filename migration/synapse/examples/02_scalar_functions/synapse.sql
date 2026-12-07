-- 02 Scalar functions and operators whose Databricks equivalents behave differently (Synapse).
--
-- A reporting view over orders and outlets. The database uses the default case-insensitive
-- collation (SQL_Latin1_General_CP1_CI_AS), so = and CHARINDEX ignore case.
-- Converted: databricks.sql in this folder.

CREATE VIEW dw.v_outlet_orders
AS
SELECT
    o.order_id,
    ISNULL(t.outlet_name, 'unknown') AS outlet_name,
    LEN(t.outlet_name) AS outlet_name_length,
    t.region + ' / ' + t.city AS location,
    CONCAT(t.region, ' / ', t.city) AS location_label,
    CONVERT(CHAR(8), o.order_date, 112) AS order_day_key,
    FORMAT(o.order_date, 'yyyy-MM') AS order_month,
    EOMONTH(o.order_date) AS month_end,
    DATEADD(DAY, 30, o.order_date) AS payment_due,
    DATEDIFF(MONTH, t.opened_on, o.order_date) AS outlet_age_months,
    IIF(o.qty >= 100, 'bulk', 'standard') AS order_size,
    o.qty / 12 AS full_cases,
    CHARINDEX('PROMO', o.promo_codes) AS promo_position,
    IIF(o.channel = 'online', 1, 0) AS is_online,
    TRY_CONVERT(INT, o.channel_code) AS channel_number
FROM dw.orders AS o
LEFT JOIN dw.outlets AS t
    ON o.outlet_id = t.outlet_id;

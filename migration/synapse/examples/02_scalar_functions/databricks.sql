-- 02 Scalar functions and operators -> Databricks SQL with the same results.
--
-- Run as a SQL file task with parameters catalog and schema.
--
-- Each line returns what the T-SQL returns for the sample data of the test, including the cases a
-- word-for-word translation gets wrong; where a result can still differ, the note says when:
-- - ISNULL(a, b)               -> coalesce(a, b)  (ISNULL returns the type of a and cuts a longer b;
--                                 coalesce does not: equal while b fits a's length)
-- - LEN(s)                     -> length(rtrim(s))  (LEN ignores trailing spaces, length counts them)
-- - a + ' / ' + b              -> a || ' / ' || b  (NULL if any part is NULL, as in T-SQL)
-- - CONCAT(a, ' / ', b)        -> concat_ws('', a, ' / ', b)  (T-SQL CONCAT treats NULL as '';
--                                 Databricks concat is ||, NULL in NULL out)
-- - CONVERT(CHAR(8), d, 112)   -> date_format(d, 'yyyyMMdd'); FORMAT(d, 'yyyy-MM') -> date_format
--                                 (.NET and Java patterns agree on y, M, d; check others: tt, ddd)
-- - EOMONTH(d)                 -> last_day(d)
-- - DATEADD(DAY, n, d)         -> date_add(d, n)  (stays a DATE; dateadd(DAY, n, d) returns a TIMESTAMP)
-- - DATEDIFF(MONTH, a, b)      -> datediff(MONTH, trunc(a, 'MM'), trunc(b, 'MM'))  (T-SQL counts month
--                                 boundaries crossed: Jan 31 -> Feb 1 is 1; Databricks counts whole
--                                 months elapsed, 0. Truncating both to the month start makes them
--                                 agree; the same for YEAR with 'YEAR', QUARTER with 'QUARTER'. Not
--                                 for WEEK: T-SQL counts Sundays, trunc(d, 'WEEK') goes to Monday;
--                                 see docs/migration/synapse-mapping.md)
-- - IIF(c, a, b)               -> if(c, a, b)
-- - int / int                  -> int DIV int  (T-SQL truncates; Databricks / returns a DOUBLE, DIV a
--                                 BIGINT)
-- - CHARINDEX(x, s)            -> instr(s COLLATE UTF8_LCASE, x)  (arguments swap; COLLATE keeps the
--                                 case-insensitive match of the Synapse collation)
-- - s = 'online'               -> s COLLATE UNICODE_CI_RTRIM = 'online'  (Databricks compares
--                                 case-sensitively and counts trailing spaces by default; _CI_AS
--                                 does neither. RTRIM: DBR 16.2+. UTF8_LCASE is faster and gives the
--                                 same result for values without trailing spaces; see
--                                 docs/migration/synapse-mapping.md for collations)
-- - TRY_CONVERT(INT, s)        -> if(trim(s) = '', 0, try_cast(s AS INT))  (T-SQL converts '' and
--                                 blanks to 0, try_cast to NULL; both give NULL for NULL and 'x')
-- - GETDATE()                  -> current_timestamp()  (both UTC: Synapse servers run in UTC; a
--                                 Databricks TIMESTAMP is an instant, shown in the session time zone)

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

CREATE OR REPLACE VIEW v_outlet_orders
COMMENT 'Orders with outlet attributes and reporting keys (Synapse migration example 02).'
AS
SELECT
    o.order_id,
    coalesce(t.outlet_name, 'unknown') AS outlet_name,
    length(rtrim(t.outlet_name)) AS outlet_name_length,
    t.region || ' / ' || t.city AS location,
    concat_ws('', t.region, ' / ', t.city) AS location_label,
    date_format(o.order_date, 'yyyyMMdd') AS order_day_key,
    date_format(o.order_date, 'yyyy-MM') AS order_month,
    last_day(o.order_date) AS month_end,
    date_add(o.order_date, 30) AS payment_due,
    datediff(MONTH, trunc(t.opened_on, 'MM'), trunc(o.order_date, 'MM')) AS outlet_age_months,
    if(o.qty >= 100, 'bulk', 'standard') AS order_size,
    o.qty DIV 12 AS full_cases,
    instr(o.promo_codes COLLATE UTF8_LCASE, 'PROMO') AS promo_position,
    if(o.channel COLLATE UNICODE_CI_RTRIM = 'online', 1, 0) AS is_online,
    if(trim(o.channel_code) = '', 0, try_cast(o.channel_code AS INT)) AS channel_number
FROM orders AS o
LEFT JOIN outlets AS t
    ON o.outlet_id = t.outlet_id;

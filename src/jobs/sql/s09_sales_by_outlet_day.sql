-- Scenario 9 backfill query: sales per outlet and day for one window [window_start, window_end).
--
-- src/jobs/backfill_driver.py runs it once per window with named parameters:
--   :gold_schema   catalog.schema of the s07 star schema, each part back-quoted (`qualified()`),
--                  so one IDENTIFIER names both qualifiers of the tables below
--   :window_start  first day of the window (DATE, inclusive)
--   :window_end    day after the window (DATE, exclusive)
-- The driver overwrites exactly this window of the target (replaceWhere on order_date), so the
-- query must return only rows inside the window; Delta rejects the write otherwise.
SELECT
    f.order_date,
    o.outlet_id,
    o.country_code,
    o.channel,
    f.currency,
    count(*) AS order_lines,
    sum(f.quantity_cases) AS quantity_cases,
    sum(f.volume_hl) AS volume_hl,
    sum(f.net_amount) AS net_amount
-- The linter renders parameter markers as bare names and mistakes them for unqualified columns.
-- noqa: disable=RF02
FROM IDENTIFIER(:gold_schema).fact_order_lines AS f
INNER JOIN IDENTIFIER(:gold_schema).dim_outlet AS o ON f.outlet_key = o.outlet_key
WHERE f.order_date >= :window_start AND f.order_date < :window_end
-- noqa: enable=RF02
GROUP BY f.order_date, o.outlet_id, o.country_code, o.channel, f.currency

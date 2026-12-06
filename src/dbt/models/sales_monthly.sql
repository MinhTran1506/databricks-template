-- Monthly sales per country, channel, brand and currency: the kind of reporting model a team that
-- already writes dbt keeps in dbt, on top of the gold tables the pipelines publish.
-- Inner joins lose nothing: every fact row has a key in every dimension (inferred and Unknown
-- members, src/pipelines/s07_gold/README.md). tests/assert_sales_monthly_matches_facts.sql checks it.
SELECT
    d.calendar_year,
    d.calendar_month,
    o.country_code,
    o.channel,
    p.brand,
    f.currency,
    count(DISTINCT f.order_id) AS orders,
    count(*) AS order_lines,
    sum(f.quantity_cases) AS quantity_cases,
    sum(f.volume_hl) AS volume_hl,
    sum(f.net_amount) AS net_amount
FROM {{ source('gold', 'fact_order_lines') }} AS f
INNER JOIN {{ source('gold', 'dim_date') }} AS d ON f.date_key = d.date_key
INNER JOIN {{ source('gold', 'dim_outlet') }} AS o ON f.outlet_key = o.outlet_key
INNER JOIN {{ source('gold', 'dim_product') }} AS p ON f.product_key = p.product_key
GROUP BY d.calendar_year, d.calendar_month, o.country_code, o.channel, p.brand, f.currency

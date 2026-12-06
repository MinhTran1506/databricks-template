-- Gold: daily sales per country, channel, brand and category: a pre-aggregate for Power BI import
-- mode and dashboards that do not need order-line detail. The metric view sales_metrics
-- (src/jobs/metric_views/sales_metrics.yml) serves governed measures over the facts themselves.
--
-- Amounts stay per currency: summing EUR and GBP would be wrong, and conversion belongs to a rate
-- table that this reference does not have.
CREATE OR REFRESH MATERIALIZED VIEW agg_sales_daily
CLUSTER BY AUTO
COMMENT 'Daily order lines, cases, hectolitres and net amount per country, channel, brand, category and currency.'
AS SELECT
    f.date_key,
    o.country_code,
    o.channel,
    p.brand,
    p.category,
    f.currency,
    count(*) AS order_lines,
    sum(f.quantity_cases) AS quantity_cases,
    sum(f.volume_hl) AS volume_hl,
    sum(f.net_amount) AS net_amount
FROM fact_order_lines AS f
INNER JOIN dim_outlet AS o ON f.outlet_key = o.outlet_key
INNER JOIN dim_product AS p ON f.product_key = p.product_key
GROUP BY f.date_key, o.country_code, o.channel, p.brand, p.category, f.currency;

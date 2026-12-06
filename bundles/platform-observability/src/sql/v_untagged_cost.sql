-- v_untagged_cost: daily cost that cannot be charged back, because the usage lacks at least one of
-- the cost_center, domain or product tags. One row per day and workload, with the missing tags.
--
-- Typical causes: a cluster or warehouse created by hand, a job created outside a bundle, a
-- serverless notebook or job without a usage policy. Fix the source; do not add exceptions here.
-- Same cost logic as v_cost_daily (kept self-contained: view bodies cannot take parameters).

CREATE OR REPLACE VIEW IDENTIFIER(:catalog || '.' || :schema || '.v_untagged_cost')
COMMENT 'Daily list-price cost (USD) of usage missing cost_center, domain or product tags, by workload. Source: system.billing. Last 395 days.'
AS
WITH tagged_usage AS (
    SELECT
        u.*,
        filter(
            array('cost_center', 'domain', 'product'),
            tag -> coalesce(trim(u.custom_tags[tag]), '') = ''
        ) AS missing_tags
    FROM system.billing.usage AS u
    WHERE u.usage_date >= current_date() - INTERVAL 395 DAYS
)

SELECT
    u.usage_date,
    u.workspace_id,
    u.sku_name,
    u.billing_origin_product,
    u.product_features.is_serverless,
    array_join(u.missing_tags, ', ') AS missing_tags,
    u.usage_metadata.job_id,
    u.usage_metadata.job_name,
    u.usage_metadata.dlt_pipeline_id AS pipeline_id,
    u.usage_metadata.warehouse_id,
    u.usage_metadata.cluster_id,
    u.usage_metadata.notebook_path,
    u.identity_metadata.run_as,
    sum(u.usage_quantity) AS usage_quantity,
    sum(u.usage_quantity * cast(coalesce(p.pricing.effective_list.default, p.pricing.default) AS DECIMAL(38, 18)))
        AS list_cost
FROM tagged_usage AS u
LEFT JOIN system.billing.list_prices AS p
    ON u.sku_name = p.sku_name
        AND u.cloud = p.cloud
        AND u.usage_unit = p.usage_unit
        AND p.currency_code = 'USD'
        AND u.usage_start_time >= p.price_start_time
        AND (p.price_end_time IS NULL OR u.usage_start_time < p.price_end_time)
WHERE size(u.missing_tags) > 0
GROUP BY ALL
HAVING sum(u.usage_quantity) != 0;

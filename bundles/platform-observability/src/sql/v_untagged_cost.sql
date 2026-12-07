-- v_untagged_cost: daily cost that cannot be charged back, because the usage lacks at least one of
-- the cost_center, domain or product tags. One row per day and workload, with the missing tags.
--
-- A tag counts as present when the usage record, the job or the pipeline carries it (same rules
-- as v_cost_daily: serverless usage carries the usage policy's tags, not the job's or pipeline's).
-- Typical causes: a cluster or warehouse created by hand, a job or pipeline created outside a
-- bundle, a serverless notebook without a usage policy, a workspace of another region (whose jobs
-- system.lakeflow does not hold here). Fix the source; do not add exceptions here.
-- Same cost logic as v_cost_daily (kept self-contained: view bodies cannot take parameters).

CREATE OR REPLACE VIEW IDENTIFIER(:catalog).IDENTIFIER(:schema).v_untagged_cost
COMMENT 'Daily list-price cost (USD) of usage missing cost_center, domain or product tags (on the usage, job and pipeline), by workload. Source: system.billing, system.lakeflow. Last 395 days.'
AS
WITH latest_jobs AS (
    -- SCD2 history: the latest row of each job; deleted jobs keep their last tags.
    SELECT
        workspace_id,
        job_id,
        tags
    FROM system.lakeflow.jobs
    QUALIFY row_number() OVER (PARTITION BY workspace_id, job_id ORDER BY change_time DESC) = 1
),

latest_pipelines AS (
    SELECT
        workspace_id,
        pipeline_id,
        tags
    FROM system.lakeflow.pipelines
    QUALIFY row_number() OVER (PARTITION BY workspace_id, pipeline_id ORDER BY change_time DESC) = 1
),

tagged_usage AS (
    SELECT
        u.*,
        filter(
            array('cost_center', 'domain', 'product'),
            tag -> coalesce(
                nullif(trim(u.custom_tags[tag]), ''),
                nullif(trim(j.tags[tag]), ''),
                nullif(trim(p.tags[tag]), '')
            ) IS NULL
        ) AS missing_tags
    FROM system.billing.usage AS u
    LEFT JOIN latest_jobs AS j
        ON u.workspace_id = j.workspace_id
            AND u.usage_metadata.job_id = j.job_id
    LEFT JOIN latest_pipelines AS p
        ON u.workspace_id = p.workspace_id
            AND u.usage_metadata.dlt_pipeline_id = p.pipeline_id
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

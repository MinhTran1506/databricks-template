-- v_cost_daily: daily usage and list-price cost by workspace, SKU, product, workload and cost tags.
--
-- Run by the observability_views job with parameters :catalog and :schema (the view's location).
-- Every observability view reads only system tables: view bodies cannot contain query parameters,
-- so one view cannot refer to another by a parameterized name.
--
-- Cost = usage_quantity x list price at the time of use, in USD. It is the published list price,
-- not your negotiated price: use it for trends, chargeback shares and alerts, not for invoices.
-- Corrections (RETRACTION / RESTATEMENT records) cancel out because quantities are summed.
--
-- Tags: cost_center, domain, product and environment are the mandatory bundle tags
-- (bundles/_shared/targets.yml). Each comes from the usage record first: cluster tags on classic
-- compute, warehouse tags (Terraform), the usage policy's tags on serverless usage. Serverless usage
-- does not carry the job's or the pipeline's own tags, so the view falls back to the latest tags of
-- the job (usage_metadata.job_id) and then of the pipeline (dlt_pipeline_id) in system.lakeflow.
-- system.lakeflow holds the workspaces of this workspace's region only: usage of other regions
-- keeps the usage record's tags only. v_untagged_cost uses the same rules.

CREATE OR REPLACE VIEW IDENTIFIER(:catalog).IDENTIFIER(:schema).v_cost_daily
COMMENT 'Daily usage and list-price cost (USD) by workspace, SKU, product, workload and cost tags (usage tags, else job or pipeline tags). Source: system.billing, system.lakeflow. Last 395 days.'
AS
WITH latest_jobs AS (
    -- SCD2 history: the latest row of each job holds its current tags. A deleted job keeps its
    -- last tags (no delete_time filter), so its past usage stays attributed.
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

attributed_usage AS (
    -- One expression per tag: the usage's value, else the job's, else the pipeline's; blank = missing.
    SELECT
        u.*,
        coalesce(
            nullif(trim(u.custom_tags['cost_center']), ''),
            nullif(trim(j.tags['cost_center']), ''),
            nullif(trim(p.tags['cost_center']), '')
        ) AS cost_center,
        coalesce(
            nullif(trim(u.custom_tags['domain']), ''),
            nullif(trim(j.tags['domain']), ''),
            nullif(trim(p.tags['domain']), '')
        ) AS domain,
        coalesce(
            nullif(trim(u.custom_tags['product']), ''),
            nullif(trim(j.tags['product']), ''),
            nullif(trim(p.tags['product']), '')
        ) AS product,
        coalesce(
            nullif(trim(u.custom_tags['environment']), ''),
            nullif(trim(j.tags['environment']), ''),
            nullif(trim(p.tags['environment']), '')
        ) AS environment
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
    u.usage_type,
    u.usage_unit,
    u.product_features.is_serverless,
    u.cost_center,
    u.domain,
    u.product,
    u.environment,
    u.usage_metadata.job_id,
    u.usage_metadata.dlt_pipeline_id AS pipeline_id,
    u.usage_metadata.warehouse_id,
    u.usage_metadata.cluster_id,
    u.usage_metadata.usage_policy_id,
    u.identity_metadata.run_as,
    sum(u.usage_quantity) AS usage_quantity,
    sum(u.usage_quantity * cast(coalesce(p.pricing.effective_list.default, p.pricing.default) AS DECIMAL(38, 18)))
        AS list_cost
FROM attributed_usage AS u
LEFT JOIN system.billing.list_prices AS p
    ON u.sku_name = p.sku_name
        AND u.cloud = p.cloud
        AND u.usage_unit = p.usage_unit
        AND p.currency_code = 'USD'
        AND u.usage_start_time >= p.price_start_time
        AND (p.price_end_time IS NULL OR u.usage_start_time < p.price_end_time)
GROUP BY ALL;

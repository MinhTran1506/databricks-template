-- v_cost_daily: daily usage and list-price cost by workspace, SKU, product, workload and cost tags.
--
-- Run by the observability_views job with parameters :catalog and :schema (the view's location).
-- Every observability view reads only system tables: view bodies cannot contain query parameters,
-- so one view cannot refer to another by a parameterized name.
--
-- Cost = usage_quantity x list price at the time of use, in USD. It is the published list price,
-- not your negotiated price: use it for trends, chargeback shares and alerts, not for invoices.
-- Corrections (RETRACTION / RESTATEMENT records) cancel out because quantities are summed.
-- Tags: cost_center, domain, product and environment are the mandatory bundle tags
-- (bundles/_shared/targets.yml); serverless usage gets them from the job/pipeline tags and the
-- usage policy, classic compute from cluster tags, SQL warehouses from warehouse tags (Terraform).

CREATE OR REPLACE VIEW IDENTIFIER(:catalog || '.' || :schema || '.v_cost_daily')
COMMENT 'Daily usage and list-price cost (USD) by workspace, SKU, product, workload and cost tags. Source: system.billing. Last 395 days.'
AS
SELECT
  u.usage_date,
  u.workspace_id,
  u.sku_name,
  u.billing_origin_product,
  u.usage_type,
  u.usage_unit,
  u.product_features.is_serverless AS is_serverless,
  u.custom_tags['cost_center'] AS cost_center,
  u.custom_tags['domain'] AS domain,
  u.custom_tags['product'] AS product,
  u.custom_tags['environment'] AS environment,
  u.usage_metadata.job_id AS job_id,
  u.usage_metadata.dlt_pipeline_id AS pipeline_id,
  u.usage_metadata.warehouse_id AS warehouse_id,
  u.usage_metadata.cluster_id AS cluster_id,
  u.usage_metadata.usage_policy_id AS usage_policy_id,
  u.identity_metadata.run_as AS run_as,
  SUM(u.usage_quantity) AS usage_quantity,
  SUM(u.usage_quantity * CAST(COALESCE(p.pricing.effective_list.default, p.pricing.default) AS DECIMAL(38, 18))) AS list_cost
FROM system.billing.usage AS u
LEFT JOIN system.billing.list_prices AS p
  ON u.sku_name = p.sku_name
  AND u.cloud = p.cloud
  AND u.usage_unit = p.usage_unit
  AND p.currency_code = 'USD'
  AND u.usage_start_time >= p.price_start_time
  AND (p.price_end_time IS NULL OR u.usage_start_time < p.price_end_time)
WHERE u.usage_date >= current_date() - INTERVAL 395 DAYS
GROUP BY ALL;

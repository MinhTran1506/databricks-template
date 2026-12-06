-- v_warehouse_query_stats: daily load per SQL warehouse (last 90 days): query counts, latency
-- percentiles, queueing and start-up waits, data read. Use it to size warehouses: sustained
-- queueing (queued_seconds) means more clusters (max_clusters); slow queries without queueing mean
-- a larger size or a query/table fix.
--
-- Statement text is deliberately not exposed: it can contain personal data (system.query.history
-- redacts it for everyone except account admins and the databricks_pii_access group anyway).
-- system.compute.warehouses is a slowly changing dimension: take the latest row per warehouse.

CREATE OR REPLACE VIEW IDENTIFIER(:catalog || '.' || :schema || '.v_warehouse_query_stats')
COMMENT 'Daily SQL warehouse load in the last 90 days: queries, failures, latency percentiles, queueing, bytes read. Source: system.query.history, system.compute.warehouses.'
AS
WITH warehouses AS (
    SELECT
        workspace_id,
        warehouse_id,
        warehouse_name,
        warehouse_type,
        warehouse_size,
        max_clusters
    FROM system.compute.warehouses
    QUALIFY row_number() OVER (PARTITION BY workspace_id, warehouse_id ORDER BY change_time DESC) = 1
)

SELECT
    to_date(h.start_time) AS query_date,
    h.workspace_id,
    h.compute.warehouse_id,
    w.warehouse_name,
    w.warehouse_type,
    w.warehouse_size,
    w.max_clusters,
    count(*) AS queries,
    count_if(h.execution_status = 'FAILED') AS failed_queries,
    count_if(h.from_result_cache) AS result_cache_hits,
    percentile_approx(h.total_duration_ms, 0.5) AS p50_duration_ms,
    percentile_approx(h.total_duration_ms, 0.95) AS p95_duration_ms,
    sum(h.waiting_at_capacity_duration_ms) / 1000 AS queued_seconds,
    sum(h.waiting_for_compute_duration_ms) / 1000 AS startup_wait_seconds,
    sum(h.read_bytes) AS read_bytes
FROM system.query.history AS h
LEFT JOIN warehouses AS w
    ON h.workspace_id = w.workspace_id
        AND h.compute.warehouse_id = w.warehouse_id
WHERE h.compute.type = 'WAREHOUSE'
    AND h.start_time >= current_date() - INTERVAL 90 DAYS
GROUP BY ALL;

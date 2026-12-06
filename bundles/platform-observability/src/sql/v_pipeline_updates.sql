-- v_pipeline_updates: one row per pipeline update (last 90 days) with outcome, duration and the
-- pipeline's name, type and tags. Covers ETL pipelines and Lakeflow Connect gateways/ingestion.
--
-- Like job runs, updates are sliced into hourly rows and only the final slice carries result_state
-- (COMPLETED, FAILED or CANCELED). Continuous pipelines and gateways run as one long update:
-- their result_state stays NULL while they run.
-- system.lakeflow.pipelines is a slowly changing dimension: take the latest row per pipeline.

CREATE OR REPLACE VIEW IDENTIFIER(:catalog || '.' || :schema || '.v_pipeline_updates')
COMMENT 'One row per pipeline update in the last 90 days: outcome, duration, pipeline name, type and tags. Source: system.lakeflow.'
AS
WITH pipelines AS (
    SELECT
        pipelines.workspace_id,
        pipelines.pipeline_id,
        pipelines.name,
        pipelines.pipeline_type,
        pipelines.tags,
        settings.serverless,
        pipelines.delete_time
    FROM system.lakeflow.pipelines
    QUALIFY row_number()
            OVER (PARTITION BY pipelines.workspace_id, pipelines.pipeline_id ORDER BY pipelines.change_time DESC)
        = 1
),

updates AS (
    SELECT
        workspace_id,
        pipeline_id,
        update_id,
        min(period_start_time) AS start_time,
        max(period_end_time) AS end_time,
        max_by(result_state, if(result_state IS NULL, NULL, period_end_time)) AS result_state,
        max(update_type) AS update_type,
        max(trigger_type) AS trigger_type,
        max(run_as_user_name) AS run_as
    FROM system.lakeflow.pipeline_update_timeline
    WHERE period_start_time >= current_date() - INTERVAL 90 DAYS
    GROUP BY workspace_id, pipeline_id, update_id
)

SELECT
    u.workspace_id,
    u.pipeline_id,
    u.update_id,
    p.name AS pipeline_name,
    p.pipeline_type,
    p.serverless,
    p.tags['domain'] AS domain,
    p.tags['product'] AS product,
    p.tags['environment'] AS environment,
    p.tags['owner'] AS owner,
    u.run_as,
    u.update_type,
    u.trigger_type,
    u.start_time,
    u.end_time,
    timestampdiff(SECOND, u.start_time, u.end_time) AS duration_seconds,
    coalesce(u.result_state, 'RUNNING') AS result_state,
    p.delete_time IS NOT NULL AS pipeline_deleted
FROM updates AS u
LEFT JOIN pipelines AS p
    ON u.workspace_id = p.workspace_id
        AND u.pipeline_id = p.pipeline_id;

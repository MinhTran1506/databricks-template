-- v_dq_update_results: expectation results per pipeline update (last 90 days): passed and failed
-- records per dataset and expectation, with the pipeline's domain, product and environment tags.
--
-- Source: dq_expectation_results, which the collect task of the dq_collector job fills from every
-- product's published event log (src/jobs/dq_collector.py). A flow reports its expectation counts
-- in several flow_progress events per update (one per micro-batch of a streaming flow): an
-- update's result is their sum. failure_rate is NULL for an update that processed no records.
-- Counted are drop and warn expectations; a fail expectation stops the update at its first
-- failing record (the update shows as FAILED in v_pipeline_updates).
--
-- The results table is referenced unqualified: a view body cannot contain parameters, and a view
-- resolves unqualified names against the catalog and schema in use when it is created (the USE
-- statements below), not against the reader's.

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

CREATE OR REPLACE VIEW v_dq_update_results
COMMENT 'Expectation results per pipeline update in the last 90 days: passed and failed records per dataset and expectation, pipeline tags. Source: published pipeline event logs (dq_collector job).'
AS
WITH pipelines AS (
    SELECT
        pipelines.pipeline_id,
        pipelines.tags
    FROM system.lakeflow.pipelines
    QUALIFY row_number()
            OVER (PARTITION BY pipelines.workspace_id, pipelines.pipeline_id ORDER BY pipelines.change_time DESC)
        = 1
),

updates AS (
    SELECT
        pipeline_id,
        update_id,
        dataset,
        expectation,
        max_by(pipeline_name, event_time) AS pipeline_name,
        max_by(event_log, event_time) AS event_log,
        min(event_time) AS first_event_time,
        max(event_time) AS last_event_time,
        sum(passed_records) AS passed_records,
        sum(failed_records) AS failed_records
    FROM dq_expectation_results
    WHERE event_time >= current_date() - INTERVAL 90 DAYS
    GROUP BY pipeline_id, update_id, dataset, expectation
)

SELECT
    p.tags['environment'] AS environment,
    p.tags['domain'] AS domain,
    p.tags['product'] AS product,
    u.pipeline_id,
    u.pipeline_name,
    u.update_id,
    u.dataset,
    u.expectation,
    u.first_event_time,
    u.last_event_time,
    u.passed_records,
    u.failed_records,
    try_divide(u.failed_records, u.passed_records + u.failed_records) AS failure_rate,
    u.event_log
FROM updates AS u
LEFT JOIN pipelines AS p
    ON u.pipeline_id = p.pipeline_id;

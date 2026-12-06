-- v_job_failures: job runs of the last 30 days whose last attempt FAILED, ERRORED or TIMED_OUT,
-- with the failed task keys, so on-call can open the right task without searching.
--
-- CANCELLED, SKIPPED and BLOCKED are not failures of the job itself and are left out.
-- Same run logic as v_job_runs (kept self-contained: view bodies cannot take parameters).

CREATE OR REPLACE VIEW IDENTIFIER(:catalog || '.' || :schema || '.v_job_failures')
COMMENT 'Job runs of the last 30 days whose last attempt failed, errored or timed out, with failed tasks and job tags. Source: system.lakeflow.'
AS
WITH jobs AS (
    SELECT
        workspace_id,
        job_id,
        name,
        tags,
        run_as_user_name
    FROM system.lakeflow.jobs
    QUALIFY row_number() OVER (PARTITION BY workspace_id, job_id ORDER BY change_time DESC) = 1
),

runs AS (
    SELECT
        workspace_id,
        job_id,
        run_id,
        min(period_start_time) AS start_time,
        max(period_end_time) AS end_time,
        max_by(result_state, if(result_state IS NULL, NULL, period_end_time)) AS result_state,
        max_by(termination_code, if(result_state IS NULL, NULL, period_end_time)) AS termination_code,
        count_if(result_state IS NOT NULL) AS attempts
    FROM system.lakeflow.job_run_timeline
    WHERE period_start_time >= current_date() - INTERVAL 30 DAYS
    GROUP BY workspace_id, job_id, run_id
),

failed_tasks AS (
    SELECT
        workspace_id,
        job_run_id AS run_id,
        array_join(array_sort(collect_set(task_key)), ', ') AS failed_tasks
    FROM system.lakeflow.job_task_run_timeline
    WHERE period_start_time >= current_date() - INTERVAL 30 DAYS
        AND result_state IN ('FAILED', 'ERROR', 'TIMED_OUT')
    GROUP BY workspace_id, job_run_id
)

SELECT
    r.workspace_id,
    r.job_id,
    r.run_id,
    j.name AS job_name,
    j.tags['domain'] AS domain,
    j.tags['product'] AS product,
    j.tags['environment'] AS environment,
    j.tags['owner'] AS owner,
    j.run_as_user_name AS run_as,
    r.start_time,
    r.end_time,
    r.result_state,
    r.termination_code,
    r.attempts,
    t.failed_tasks
FROM runs AS r
LEFT JOIN jobs AS j
    ON r.workspace_id = j.workspace_id
        AND r.job_id = j.job_id
LEFT JOIN failed_tasks AS t
    ON r.workspace_id = t.workspace_id
        AND r.run_id = t.run_id
WHERE r.result_state IN ('FAILED', 'ERROR', 'TIMED_OUT');

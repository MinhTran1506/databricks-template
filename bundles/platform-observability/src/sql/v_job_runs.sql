-- v_job_runs: one row per job run (last 90 days) with its outcome, duration and the job's tags.
--
-- system.lakeflow.job_run_timeline slices runs into rows of at most one hour, and only the final
-- slice carries result_state / termination_code; a repaired run has one final slice per attempt.
-- Runs are therefore aggregated, keeping the outcome of the LAST attempt (max_by over end time;
-- slices without an outcome have a NULL ordering value and are ignored).
-- system.lakeflow.jobs is a slowly changing dimension: take the latest row per job.

CREATE OR REPLACE VIEW IDENTIFIER(:catalog || '.' || :schema || '.v_job_runs')
COMMENT 'One row per job run in the last 90 days: outcome of the last attempt, duration, job name and tags. Source: system.lakeflow.'
AS
WITH jobs AS (
    SELECT
        workspace_id,
        job_id,
        name,
        tags,
        run_as_user_name,
        delete_time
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
        count_if(result_state IS NOT NULL) AS attempts,
        max(trigger_type) AS trigger_type,
        max(run_type) AS run_type
    FROM system.lakeflow.job_run_timeline
    WHERE period_start_time >= current_date() - INTERVAL 90 DAYS
    GROUP BY workspace_id, job_id, run_id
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
    r.trigger_type,
    r.run_type,
    r.start_time,
    r.end_time,
    timestampdiff(SECOND, r.start_time, r.end_time) AS duration_seconds,
    r.result_state,
    r.termination_code,
    r.attempts,
    j.delete_time IS NOT NULL AS job_deleted
FROM runs AS r
LEFT JOIN jobs AS j
    ON r.workspace_id = j.workspace_id
        AND r.job_id = j.job_id;

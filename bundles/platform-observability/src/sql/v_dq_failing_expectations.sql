-- v_dq_failing_expectations: what fails now. For every pipeline and dataset, the expectations with
-- failed records in the most recent update that processed records of that dataset.
--
-- An expectation that passed in a later update drops out, and so does one removed from the code
-- (the latest update no longer reports it). An update that processed no records (nothing new
-- arrived) says nothing about the current state, so it does not count as the latest.
--
-- Reads v_dq_update_results, unqualified for the reason given there: the dq_collector job creates
-- that view first.

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

CREATE OR REPLACE VIEW v_dq_failing_expectations
COMMENT 'Expectations with failed records in the latest update (with records) of each pipeline and dataset. Source: v_dq_update_results.'
AS
WITH latest_updates AS (
    SELECT
        pipeline_id,
        dataset,
        max_by(update_id, last_event_time) AS update_id
    FROM v_dq_update_results
    WHERE passed_records + failed_records > 0
    GROUP BY pipeline_id, dataset
)

SELECT
    r.environment,
    r.domain,
    r.product,
    r.pipeline_id,
    r.pipeline_name,
    r.update_id,
    r.dataset,
    r.expectation,
    r.last_event_time,
    r.passed_records,
    r.failed_records,
    r.failure_rate,
    r.event_log
FROM v_dq_update_results AS r
INNER JOIN latest_updates AS l
    ON r.pipeline_id = l.pipeline_id
        AND r.dataset = l.dataset
        AND r.update_id = l.update_id
WHERE r.failed_records > 0;

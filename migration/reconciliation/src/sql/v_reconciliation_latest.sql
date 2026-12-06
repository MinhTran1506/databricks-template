-- Latest reconciliation result of every table: the checks of its most recent run, and whether all
-- of them passed. The report notebook and the cutover go/no-go read this view.
--
-- Latest run per table, not per check: the rows check runs only when a cheaper check fails, so a
-- per-check latest would keep showing an old failed rows result after the table has reconciled.
-- One run writes one checked_at for all its rows (src/reconcile_wave.py), which identifies the run.
--
-- SQL file task of the reconciliation job, after the reconcile task (which creates the table).
USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

CREATE OR REPLACE VIEW v_reconciliation_latest
COMMENT 'Checks of the latest reconciliation run of each migrated table (migration/reconciliation).'
AS
WITH latest AS (
    SELECT *
    FROM reconciliation_results
    QUALIFY dense_rank() OVER (PARTITION BY wave, table_name ORDER BY checked_at DESC) = 1
)

SELECT
    wave,
    table_name,
    source,
    target,
    check_name,
    passed,
    bool_and(passed) OVER (PARTITION BY wave, table_name) AS table_passed,
    matched,
    only_in_source,
    only_in_target,
    mismatched,
    sample,
    run_id,
    checked_at
FROM latest;

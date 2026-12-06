-- Silver: outlet history (SCD type 2) from the ERP change feed, in SQL.
--
-- The same AUTO CDC semantics as customers_scd.py, written in SQL: changes are applied in changed_at
-- order, `op = 'D'` closes the outlet's current version, and only attribute changes open a new
-- version. Sequencing by one timestamp keeps __START_AT / __END_AT plain timestamps, which the gold
-- dimension (s07 dim_outlet) uses as validity dates.

-- AUTO CDC reads a table or view name, not a subquery: the filter lives in a temporary view.
-- AUTO CDC rejects NULL keys and sequence values; bronze counts the skipped rows (expectations).
CREATE TEMPORARY VIEW s05_outlet_cdc_feed
COMMENT 'Outlet changes AUTO CDC can apply: keyed and ordered.'
AS SELECT *
FROM STREAM ${bronze_schema}.s05_outlet_changes
WHERE outlet_id IS NOT NULL AND changed_at IS NOT NULL;

CREATE OR REFRESH STREAMING TABLE s05_outlets_history
CLUSTER BY AUTO
COMMENT 'Outlets (ship-to), every version per outlet_id (SCD type 2, __START_AT/__END_AT as timestamps).';

CREATE FLOW s05_outlets_history_cdc AS AUTO CDC INTO s05_outlets_history
FROM STREAM (s05_outlet_cdc_feed)
KEYS (outlet_id)
APPLY AS DELETE WHEN op = 'D'
SEQUENCE BY changed_at
COLUMNS * EXCEPT (op, _rescued_data)
STORED AS SCD TYPE 2
-- A reload or a new change time with the same attribute values updates the current version in place.
TRACK HISTORY ON * EXCEPT (
    changed_at, _ingested_at, _source_system, _source_file, _source_file_modified_at, _load_id, _record_hash
);

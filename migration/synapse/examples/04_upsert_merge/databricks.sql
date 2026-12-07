-- 04 UPDATE ... FROM + INSERT ... WHERE NOT EXISTS + DELETE -> one MERGE.
--
-- Run as a SQL file task with parameters catalog and schema. outlets_extract is today's full
-- extract of the outlet master (a bronze or silver table), dim_outlet its current state.
--
-- What changes:
-- - Three statements in a transaction become one MERGE, atomic on its own (Delta commits it as one
--   version; a failed MERGE leaves the table as it was).
-- - ISNULL(a, '') <> ISNULL(b, '') -> a IS DISTINCT FROM b: NULL-safe without a sentinel value, so a
--   change from NULL to '' is seen too (the T-SQL treated them as equal).
-- - IS DISTINCT FROM compares exactly, while the T-SQL <> followed the _CI_AS collation: a change of
--   case or of trailing spaces only ('Corner shop' -> 'Corner Shop') now updates the row and its
--   updated_at, where Synapse kept the old value. Reconciliation sees that difference during the
--   parallel run: record it in the wave plan as deliberate, or compare
--   a COLLATE UNICODE_CI_RTRIM IS DISTINCT FROM b to keep the Synapse behaviour.
-- - DELETE ... WHERE NOT EXISTS -> WHEN NOT MATCHED BY SOURCE THEN DELETE (DBR 12.2+).
-- - The extract must have one row per outlet_id: MERGE fails when two source rows match one target
--   row (UPDATE ... FROM silently used one of them). Deduplicate upstream (latest per key).
-- - The empty-extract guard stays: SIGNAL fails the task before the MERGE could delete every outlet.
-- - To keep history instead of overwriting, use an SCD type 2 flow (reference scenario s05, AUTO CDC).
-- Needs Delta (MERGE): runs in the workspace integration suite, not on local Spark.

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

CREATE TABLE IF NOT EXISTS dim_outlet (
    outlet_id INT NOT NULL,
    outlet_name STRING,
    region STRING,
    city STRING,
    updated_at TIMESTAMP
)
CLUSTER BY AUTO
COMMENT 'Current state of the outlet master (Synapse migration example 04).';

-- The SQL linter (sqlfluff 4.6) parses SQL scripting but not its layout (indentation in the block).
-- noqa: disable=LT02
BEGIN
    -- An empty extract would delete every outlet; count(*) is answered from Delta file statistics.
    IF (SELECT count(*) FROM outlets_extract) = 0 THEN
        SIGNAL SQLSTATE '22000' SET MESSAGE_TEXT = 'outlets_extract is empty: dim_outlet left unchanged';
    END IF;

    MERGE INTO dim_outlet AS t
    USING outlets_extract AS s
        ON t.outlet_id = s.outlet_id
    WHEN MATCHED AND (
        t.outlet_name IS DISTINCT FROM s.outlet_name
        OR t.region IS DISTINCT FROM s.region
        OR t.city IS DISTINCT FROM s.city
    ) THEN UPDATE SET
        t.outlet_name = s.outlet_name,
        t.region = s.region,
        t.city = s.city,
        t.updated_at = current_timestamp()
    WHEN NOT MATCHED THEN INSERT (outlet_id, outlet_name, region, city, updated_at)
        VALUES (s.outlet_id, s.outlet_name, s.region, s.city, current_timestamp())
    WHEN NOT MATCHED BY SOURCE THEN DELETE;
END;
-- noqa: enable=LT02

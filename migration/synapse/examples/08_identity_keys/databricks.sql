-- 08 IDENTITY surrogate keys -> deterministic hash keys.
--
-- Run as a SQL file task with parameters catalog and schema.
--
-- What changes:
-- - product_key is xxhash64 of the business key, the rule of the gold layer (src/pipelines/s07_gold/
--   utilities/keys.py, which explains the choice and the collision odds): the same product has the
--   same key in every environment and after every rebuild, instead of a number drawn at insert time.
-- - The load stays append-only, as in Synapse: MERGE inserts the products the dimension does not
--   have yet and changes nothing else. A product that leaves the staging table keeps its row, so the
--   facts that point to it still join. Rebuilding the dimension from staging (CREATE OR REPLACE)
--   would drop those rows.
-- - Facts get the key with a LEFT JOIN on the business key and coalesce(d.product_key, -1), as in
--   Synapse. Computing xxhash64(product_id) in the fact load instead (no join) is safe only when the
--   dimension has a row for every product the facts carry: s07 adds an inferred member for each key
--   that only facts have (src/pipelines/s07_gold/utilities/star.py). Otherwise a late or unknown
--   product gets a key with no dimension row, and inner joins and Power BI relationships lose or
--   blank its facts.
-- - Key -1 is the Unknown member: facts whose product is missing or unknown point to it. Staging rows
--   without a product_id are left out, so -1 stays unique (in Synapse the NOT NULL column fails the
--   whole insert on such a row).
-- - Hash the same type everywhere: xxhash64 of an INT, of a BIGINT and of a STRING with the same
--   value differ (Auto Loader and JDBC often read ids as BIGINT). Cast the business key to the
--   dimension's type in every load that computes or compares keys.
-- - Staging holds one row per product, as the Synapse load assumes; a duplicated product_id would be
--   inserted twice by both versions.
--
-- Alternative: product_key BIGINT GENERATED ALWAYS AS IDENTITY, for keys that must be small and
-- sequential-looking. Identity columns are BIGINT only, unique but not contiguous, cannot be filled
-- by CREATE TABLE AS SELECT, and disable concurrent writes to the table; keys still differ per
-- environment, so facts need the lookup.
-- MERGE and CLUSTER BY AUTO need Databricks: the MERGE source query runs locally, the file in the
-- workspace suite.

USE CATALOG IDENTIFIER(:catalog);
USE SCHEMA IDENTIFIER(:schema);

CREATE TABLE IF NOT EXISTS dim_product (
    product_key BIGINT NOT NULL COMMENT 'xxhash64(product_id); -1 is the Unknown member',
    product_id INT COMMENT 'Business key; NULL only for the Unknown member',
    product_name STRING,
    brand STRING,
    category STRING
)
CLUSTER BY AUTO
COMMENT 'Product dimension with hash surrogate keys and the Unknown member -1 (Synapse migration example 08).';

MERGE INTO dim_product AS d
USING (
    SELECT
        xxhash64(p.product_id) AS product_key,
        p.product_id,
        p.product_name,
        p.brand,
        p.category
    FROM products AS p
    WHERE p.product_id IS NOT NULL
    UNION ALL
    SELECT
        cast(-1 AS BIGINT) AS product_key,
        cast(NULL AS INT) AS product_id,
        'Unknown' AS product_name,
        'Unknown' AS brand,
        'Unknown' AS category
) AS s
    ON d.product_key = s.product_key
WHEN NOT MATCHED THEN INSERT *;

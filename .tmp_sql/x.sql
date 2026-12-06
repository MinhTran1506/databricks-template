CREATE OR REFRESH STREAMING TABLE outlets_scd2 (
    CONSTRAINT has_key EXPECT (outlet_id IS NOT NULL) ON VIOLATION DROP ROW
)
CLUSTER BY AUTO
COMMENT 'Outlets with full history.';

CREATE FLOW outlets_scd2_flow AS AUTO CDC INTO outlets_scd2
FROM STREAM(${bronze_schema}.outlets_changes)
KEYS (outlet_id)
APPLY AS DELETE WHEN operation = 'DELETE'
SEQUENCE BY changed_at
COLUMNS * EXCEPT (operation, _rescued_data)
STORED AS SCD TYPE 2;

CREATE OR REPLACE VIEW IDENTIFIER(:catalog || '.' || :schema || '.v_x') AS
SELECT
    t.a::INT AS a,
    '12:30' AS b
FROM system.billing.usage AS t;

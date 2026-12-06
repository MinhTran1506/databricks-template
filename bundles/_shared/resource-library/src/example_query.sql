-- Stub SQL file task used by the resource-library snippets.
-- Named parameter markers (:catalog, :silver_schema, :gold_schema) come from the task's
-- `parameters`; IDENTIFIER() turns them into object names safely (no string concatenation in SQL
-- text). Reads silver, writes gold.
CREATE OR REPLACE TABLE IDENTIFIER(:catalog || '.' || :gold_schema || '.example_daily_orders')
CLUSTER BY AUTO
AS
SELECT
    cast(_ingested_at AS DATE) AS order_date,
    count(*) AS orders
FROM IDENTIFIER(:catalog || '.' || :silver_schema || '.example_orders')
GROUP BY ALL;

-- optimize_report: what predictive optimization did to each table of the catalog in the last 30 days,
-- rebuilt on every run as <catalog>.<ops_schema>.table_maintenance_report (job
-- reference_table_maintenance, daily, SQL warehouse).
--
-- Why a report and no OPTIMIZE / VACUUM job: managed tables inherit predictive optimization from
-- their catalog (Terraform layer 30), which runs compaction, liquid clustering, VACUUM and ANALYZE
-- when they pay off, on serverless. The maintenance jobs common in Synapse and ADF estates are not
-- needed. This report shows the work done and names the tables that need a look:
--   maintained          operations ran in the window, none failed
--   failed operations   at least one operation failed; last_failure has the latest reason
--   no maintenance yet  nothing ran: the table is new or small, the records have not arrived (they
--                       take up to about 12 hours), or predictive optimization is disabled for it.
--                       DESCRIBE TABLE EXTENDED <table> AS JSON shows why operations were skipped
--                       (predictive_optimization_evaluations, Databricks Runtime 18 LTS and above).
--   not eligible        external and foreign tables: predictive optimization maintains managed
--                       tables only. Maintain them where they are written, or convert them.
-- Views hold no data and are left out (metric views included).
--
-- A table, not a view: the catalog filter is a query parameter, and view bodies cannot contain
-- parameters. Parameters (task `parameters`): :catalog, :ops_schema.
-- [PUBLIC PREVIEW] system.storage.predictive_optimization_operations_history. usage_quantity is an
-- estimate (ESTIMATED_DBU) when operations share compute; billing has the exact cost under the
-- serverless jobs SKU. Metric values are strings in a map: try_cast keeps a malformed value from
-- failing the report under ANSI mode.
-- The RF02 exemption on the FROM line: sqlfluff reads the :catalog marker inside IDENTIFIER() as
-- an unqualified column.

CREATE OR REPLACE TABLE IDENTIFIER(:catalog || '.' || :ops_schema || '.table_maintenance_report')
CLUSTER BY AUTO
COMMENT 'Predictive optimization per table of this catalog, last 30 days. Rebuilt daily. Source: system.storage.'
AS
WITH history AS (
    SELECT
        schema_name,
        table_name,
        operation_type,
        operation_id,
        operation_status,
        end_time,
        usage_quantity,
        try_cast(try_element_at(operation_metrics, 'amount_of_data_compacted_bytes') AS BIGINT) AS compacted_bytes,
        try_cast(try_element_at(operation_metrics, 'amount_of_clustered_data_bytes') AS BIGINT) AS clustered_bytes,
        try_cast(try_element_at(operation_metrics, 'amount_of_data_deleted_bytes') AS BIGINT) AS deleted_bytes
    FROM system.storage.predictive_optimization_operations_history
    WHERE catalog_name = :catalog
        AND start_time >= current_timestamp() - INTERVAL 30 DAYS
),

operations AS (
    SELECT
        schema_name,
        table_name,
        count(DISTINCT operation_id) AS operations,
        count(DISTINCT operation_id) FILTER (WHERE operation_status LIKE 'FAILED%') AS failed_operations,
        max_by(operation_status, end_time) FILTER (WHERE operation_status LIKE 'FAILED%') AS last_failure,
        max(end_time) FILTER (WHERE operation_type = 'COMPACTION' AND operation_status = 'SUCCESSFUL')
            AS last_compaction_at,
        max(end_time) FILTER (WHERE operation_type = 'CLUSTERING' AND operation_status = 'SUCCESSFUL')
            AS last_clustering_at,
        max(end_time) FILTER (WHERE operation_type = 'VACUUM' AND operation_status = 'SUCCESSFUL')
            AS last_vacuum_at,
        max(end_time) FILTER (WHERE operation_type = 'ANALYZE' AND operation_status = 'SUCCESSFUL')
            AS last_analyze_at,
        sum(compacted_bytes) FILTER (WHERE operation_type = 'COMPACTION') AS compacted_bytes,
        sum(clustered_bytes) FILTER (WHERE operation_type = 'CLUSTERING') AS clustered_bytes,
        -- DELETE operations (auto TTL) report deleted bytes too; only VACUUM removes old files.
        sum(deleted_bytes) FILTER (WHERE operation_type = 'VACUUM') AS vacuumed_bytes,
        sum(usage_quantity) AS estimated_dbu
    FROM history
    GROUP BY schema_name, table_name
)

SELECT
    t.table_schema AS schema_name,
    t.table_name,
    t.table_type,
    CASE
        WHEN t.table_type IN ('EXTERNAL', 'EXTERNAL_SHALLOW_CLONE', 'FOREIGN') THEN 'not eligible'
        WHEN o.failed_operations > 0 THEN 'failed operations'
        WHEN o.operations IS NULL THEN 'no maintenance yet'
        ELSE 'maintained'
    END AS status,
    coalesce(o.operations, 0) AS operations,
    coalesce(o.failed_operations, 0) AS failed_operations,
    o.last_failure,
    o.last_compaction_at,
    o.last_clustering_at,
    o.last_vacuum_at,
    o.last_analyze_at,
    coalesce(o.compacted_bytes, 0) AS compacted_bytes,
    coalesce(o.clustered_bytes, 0) AS clustered_bytes,
    coalesce(o.vacuumed_bytes, 0) AS vacuumed_bytes,
    coalesce(o.estimated_dbu, 0) AS estimated_dbu,
    current_timestamp() AS reported_at
FROM IDENTIFIER(:catalog || '.information_schema.tables') AS t -- noqa: RF02
LEFT JOIN operations AS o
    ON t.table_schema = o.schema_name
        AND t.table_name = o.table_name
WHERE t.table_type != 'VIEW';

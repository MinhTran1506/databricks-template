-- Scenario 2b: Lakehouse Federation. The ERP's outlet master, read through a foreign catalog
-- (Terraform layer 30 `foreign_catalogs`, on a Unity Catalog connection that holds the credentials)
-- and materialized in bronze.
--
-- Every refresh reads the whole remote table (a federated source has no change feed), and the
-- query runs on the source database. Fine for master and reference data of up to a few million
-- rows refreshed a few times a day. Large or fast-changing tables: Lakeflow Connect (CDC or
-- query-based ingestion) or the JDBC watermark job (src/jobs/jdbc_incremental_extract.py).
-- Ad hoc exploration and migration reconciliation can query the foreign catalog directly, without
-- a copy (dataplatform.reconcile compares it with the new tables).
CREATE OR REFRESH MATERIALIZED VIEW s02_outlets_federated
CLUSTER BY AUTO
COMMENT 'Outlet master of the ERP, read through Lakehouse Federation and refreshed in full on each update.'
AS SELECT
    *,
    current_timestamp() AS _ingested_at,
    'erp' AS _source_system
FROM ${source_catalog}.${source_schema}.outlets;

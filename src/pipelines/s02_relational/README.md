# s02 — Relational databases: Lakeflow Connect, Federation, JDBC

Four ways to bring a table from an ERP or line-of-business database, in order of preference:

| Option | Where | Shows |
|---|---|---|
| (a) **Lakeflow Connect** | resource-library `lakeflow_connect_gateway.pipeline.yml`, `lakeflow_connect_ingestion.pipeline.yml`, `lakeflow_connect.job.yml` | managed ingestion: SQL Server CDC / change tracking [GA] (gateway on classic, ingestion on serverless); query-based connectors [GA] for Oracle, PostgreSQL, MySQL, Teradata (cursor columns, no gateway); SCD type 1 or 2 targets |
| (b) **Lakehouse Federation** | `transformations/federated_outlets.sql` (pipeline `reference_s02_relational`) | a foreign catalog read in place, here materialized in bronze; credentials stay in the Unity Catalog connection |
| (c) **JDBC watermark extract** | `src/jobs/jdbc_incremental_extract.py` (job `reference_s02_jdbc_extract`), library `dataplatform.ingestion.jdbc` | rows above the last high mark, pushed down to the source, partitioned read, at-least-once append to bronze |
| (d) ADF copy / SHIR | outside Databricks | during the transition: ADF lands files, Auto Loader (s01) ingests them |

**Use when**
- (a) for every source Lakeflow Connect supports: CDC captures deletes and late commits, and nothing is coded.
- (b) for master and reference data that is small enough to re-read, for exploration, and to
  reconcile the migration against the legacy systems (an Azure Synapse foreign catalog next to the new
  gold tables, compared with `dataplatform.reconcile`).
- (c) when neither covers the source, or as a like-for-like replacement of an ADF watermark copy.

**Avoid when**
- (b) the table is large or changes often: every refresh reads all of it on the source database.
- (c) deletes matter (a watermark cannot see them), or the source has no reliable modified-at or
  rowversion column.

**SAP**: there is no Lakeflow Connect SAP connector and no HANA federation. Use the SAP Business
Data Cloud connector if it is licensed; otherwise keep ADF (SAP ODP / Table connector over the
self-hosted integration runtime) landing files for Auto Loader, or a partner tool.

**Runs on**
- (b): serverless Lakeflow Spark Declarative Pipelines, triggered.
- (c): a classic job cluster under the Terraform `job-classic` policy (design §3.1, the documented
  classic fallback). Serverless reaches external databases only through Unity Catalog connections.

## Settings

| Pipeline key / job argument | Meaning |
|---|---|
| `source_catalog`, `source_schema` | foreign catalog (layer 30 `foreign_catalogs`, `<env>_<source>`) and schema of the outlet master |
| `--jdbc-url` | JDBC URL without credentials (`erp_jdbc_url` in the bundle) |
| `--source-table`, `--watermark-column`, `--kind` | table on the source, its modified-at timestamp or rowversion column, `timestamp` or `integer` |
| `--overlap` | re-read margin (minutes or units) for rows committed late with an older watermark value |
| `--partition-column`, `--lower-bound`, `--upper-bound`, `--num-partitions` | parallel read over a numeric column; each partition is one connection to the source |
| `--secret-scope`, `--user-secret`, `--password-secret` | credentials from the Key Vault-backed scope |

## Things to know

- **At-least-once.** The job appends, then moves the watermark (`<ops>.jdbc_watermarks`, one row per
  bronze table). A run that dies in between re-reads the window, and `--overlap` re-reads on
  purpose, so the bronze table holds duplicates. The silver table built on it must keep the latest row per key: AUTO CDC with
  `sequence_by` the watermark column, as in s06 and the template's `jdbc` pattern
  (`templates/data-product`). The reference stops at bronze; it ships no silver for this table.
- **Timestamps** are read as `TIMESTAMP_NTZ` and compared as the source stores them. The JDBC
  driver converts through the JVM time zone, which is UTC on Databricks: do not change
  `user.timezone` on the cluster.
- **Service principal login to Azure SQL**: `--option=authentication=ActiveDirectoryServicePrincipal`,
  with the application ID and secret under the user and password keys. No SQL logins needed.
- **Serverless alternative for (c)**: a Unity Catalog JDBC connection (`CREATE CONNECTION ... TYPE
  JDBC`, generally available from Databricks Runtime 19, driver as a Maven coordinate or a JAR in a
  volume) lets the extract run on serverless with `option("databricks.connection", ...)` and no
  credentials in code. The Terraform provider pinned in this repository cannot create JDBC
  connections yet, so the reference uses the classic fallback. The connection allows only
  `dbtable`, `query` and the partition options by default; add `fetchsize` and
  `preferTimestampNTZ` to its `externalOptionsAllowList` for the library's reader.
- **Federated materialized views refresh in full** (no change feed). The query runs on the source:
  schedule them outside its busy hours.
- **Network**: serverless reaches Azure SQL and Synapse through private endpoints of the network
  connectivity configuration (layer 20); the classic JDBC cluster through the workspace VNet.

# Ingestion

**Question.** How does data from a source system reach bronze: Lakeflow Connect, Lakehouse
Federation, Auto Loader on landed files, a JDBC extract job, or Azure Data Factory during the
migration? SAP sources need their own answer.

**Recommendation.** Lakeflow Connect for every database and SaaS application it supports; Auto
Loader for files; Lakehouse Federation to read in place (small reference data, exploration,
reconciliation), not to bulk-copy; a JDBC watermark job only when nothing else covers the source;
ADF copies only during the transition, landing files for Auto Loader. SAP: the SAP Business Data
Cloud connector if it is licensed, otherwise ADF (SAP ODP or Table connector over the self-hosted
integration runtime) landing files, or a partner tool (design §6.2 scenario 2).

## Decision tree

```mermaid
flowchart TD
    Q1{"Does the source deliver files: exports, SFTP drops, ADF copies, partner feeds?"}
    Q1 -->|yes| AL["Auto Loader into bronze streaming tables (s01)"]
    Q1 -->|no| Q2{"Is it SAP?"}
    Q2 -->|yes| Q3{"Is SAP Business Data Cloud licensed?"}
    Q3 -->|yes| BDC["SAP BDC connector"]
    Q3 -->|no| SAPF["ADF SAP connector over SHIR lands files, then Auto Loader; or a partner tool"]
    Q2 -->|no| Q4{"Read in place only: exploration, reconciliation, small reference tables?"}
    Q4 -->|yes| FED["Lakehouse Federation (s02 b)"]
    Q4 -->|no| Q5{"Does Lakeflow Connect have a connector for it?"}
    Q5 -->|yes| LC["Lakeflow Connect (s02 a, s03)"]
    Q5 -->|no| Q6{"Database, API or event stream?"}
    Q6 -->|database| JDBC["JDBC watermark extract job (s02 c)"]
    Q6 -->|"REST API"| REST["REST Python data source (s03)"]
    Q6 -->|events| EH["Event Hubs Kafka endpoint or Zerobus Ingest (s04)"]
```

## Options compared

| Option | Use when | Avoid when | Status |
|---|---|---|---|
| **Lakeflow Connect** (recommended for databases and SaaS) | SQL Server with CDC or change tracking (gateway on classic compute, ingestion pipeline on serverless); query-based connectors for Oracle, PostgreSQL, MySQL, Teradata (cursor column, no gateway); Salesforce, Dynamics 365, ServiceNow, Workday Reports (custom reports), SharePoint, NetSuite, Google Analytics 4: deletes, schema changes and API limits handled without code | the source has no connector; you need transformations during ingestion (do them in silver) | GA (no banner); Oracle CDC [BETA], PostgreSQL connector [PUBLIC PREVIEW], Workday HCM connector (standard HCM modules) [BETA] |
| **Auto Loader** | files in a landing volume (CSV, JSON, Parquet, XML, Excel): each file read once, schema drift handled, the landing file recorded | a database or SaaS application with a connector; a one-off load of historic files (`COPY INTO` is simpler) | GA; managed file events GA (no banner) |
| **Lakehouse Federation** | a foreign catalog read in place: master and reference data small enough to re-read, exploration, migration reconciliation against Azure Synapse | large or fast-changing tables: every refresh reads the whole table on the source | GA (no banner) |
| **JDBC watermark extract** (job) | a database without a connector; a like-for-like replacement of an ADF watermark copy | deletes matter (a watermark cannot see them); no reliable modified-at or rowversion column | GA |
| **REST data source** (Python Data Source API) | a REST API without a Lakeflow Connect connector | a one-off pull (a plain job); an API that pushes events; vendor bulk exports (land the files) | [STATUS UNCONFIRMED] |
| **Event Hubs** (Kafka endpoint, Unity Catalog service credential) | producers already publish to Event Hubs; replay from the retention window | producers can write straight into a table | GA |
| **Zerobus Ingest** | producers push records into a Delta table over gRPC or REST, without a message bus | consumers need replay from a bus | GA (no banner) |
| **ADF copy over SHIR** (outside Databricks) | the migration transition; SAP without Business Data Cloud; sources not yet reachable from Databricks | the target state: two orchestrators to run and monitor | GA |
| **SAP Business Data Cloud connector** | SAP Business Data Cloud is licensed: zero-copy sharing of SAP data products | it is not licensed | GA (no banner) |

## In this template

| Option | Implementation |
|---|---|
| Auto Loader | [s01 files](../../src/pipelines/s01_files_autoloader/README.md): five formats, schema hints, evolution modes, `_rescued_data`, managed file events; [pipeline](../../bundles/reference/resources/s01_files.pipeline.yml), reader in the [shared library](../../src/dataplatform/README.md) (`dataplatform.ingestion.autoloader`) |
| Lakeflow Connect | resource library snippets: [gateway](../../bundles/_shared/resource-library/resources/lakeflow_connect_gateway.pipeline.yml), [ingestion pipeline](../../bundles/_shared/resource-library/resources/lakeflow_connect_ingestion.pipeline.yml), [schedule](../../bundles/_shared/resource-library/resources/lakeflow_connect.job.yml) (SQL Server shown); template pattern `lakeflow-connect`; the Unity Catalog connection and the gateway cluster policy come from Terraform layer 30 (`connections`, `lakeflow-connect-gateway`) |
| Lakehouse Federation | [federated_outlets.sql](../../src/pipelines/s02_relational/transformations/federated_outlets.sql) in [reference_s02_relational](../../bundles/reference-sources/resources/s02_relational.pipeline.yml); foreign catalogs `<env>_<source>` in layer 30 `foreign_catalogs`; Synapse read-through for [reconciliation](../migration/reconciliation.md) |
| JDBC watermark | [jdbc_incremental_extract.py](../../src/jobs/jdbc_incremental_extract.py) in [reference_s02_jdbc_extract](../../bundles/reference-sources/resources/s02_jdbc_extract.job.yml) on a classic job cluster; template pattern `jdbc` |
| REST API | [s03 SaaS and APIs](../../src/pipelines/s03_saas_api/README.md), [pipeline](../../bundles/reference-sources/resources/s03_api.pipeline.yml); template pattern `rest` |
| Event Hubs | [s04 streaming](../../src/pipelines/s04_streaming/README.md), [pipeline](../../bundles/reference-sources/resources/s04_streaming.pipeline.yml); service credential in layer 30 `service_credentials` |
| ADF and SAP | not built: ADF lands files in the source's landing volume (`/Volumes/<env>_<domain>/landing/<source>`, created by layer 30 for each entry of `domains.<d>.sources`, `sap` in the example domain), and Auto Loader reads them; see [ADF to Databricks](../migration/adf-mapping.md) and [Phased approach](../migration/phased-approach.md) |

The database options are compared, in order of preference, in
[S2 relational sources](../../src/pipelines/s02_relational/README.md).

**Fallbacks.** The serverless alternative to the classic JDBC job is a Unity Catalog JDBC connection
(GA from Databricks Runtime 19); the pinned Terraform provider cannot create it yet (s02 README).
The fallback for the REST streaming reader is its batch reader in a scheduled job that appends to
bronze (s03 README). `COPY INTO` remains the tool for one-off bulk loads of historic files.

## Costs and pitfalls

- **Network.** The Lakeflow Connect gateway and the JDBC job run on classic compute in the workspace
  VNet, which reaches on-premises sources over ExpressRoute or VPN (design §3.1); serverless reaches
  private Azure sources through private endpoints of the network connectivity configuration
  (layer 20). See [Networking](../architecture/networking.md).
- **Gateway cost.** A gateway holds classic compute while it runs. It is continuous in prod only;
  dev and test deploy it with `continuous` off (resource library comment).
- **Federation load.** A federated materialized view refreshes in full and its query runs on the
  source: schedule it outside the source's busy hours.
- **At-least-once JDBC.** The JDBC job appends, then moves its watermark: bronze holds duplicates
  after a retry or the `--overlap` re-read, so silver keeps the latest row per key (AUTO CDC).
- **No secrets in code.** Connections hold credentials in Unity Catalog (from Key Vault), the Event
  Hubs reader uses a service credential, the JDBC job and the REST source read the secret scope.

## Related

- [Change data and SCD](change-data.md), [Metadata-driven or per source](metadata-driven.md),
  [Triggers](triggers.md)
- How-to: [Add a source](../how-to/add-source.md)
- Official documentation:
  [Lakeflow Connect SaaS connectors](https://learn.microsoft.com/en-us/azure/databricks/ingestion/lakeflow-connect/saas-overview),
  [SQL Server connector](https://learn.microsoft.com/en-us/azure/databricks/ingestion/lakeflow-connect/sql-server-overview),
  [query-based connectors](https://learn.microsoft.com/en-us/azure/databricks/ingestion/lakeflow-connect/query-based-overview),
  [Lakehouse Federation](https://learn.microsoft.com/en-us/azure/databricks/query-federation/),
  [SAP Business Data Cloud](https://learn.microsoft.com/en-us/azure/databricks/opensharing/sap-bdc/),
  [Zerobus Ingest](https://learn.microsoft.com/en-us/azure/databricks/ingestion/zerobus-overview),
  [Unity Catalog JDBC connection](https://learn.microsoft.com/en-us/azure/databricks/connect/jdbc-connection)

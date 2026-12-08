# Chapter 8: Ingestion patterns

## What you'll learn

- How to choose the way a source reaches bronze: Auto Loader, Lakeflow Connect, Lakehouse
  Federation, a JDBC watermark job, a REST data source, Event Hubs, or metadata-driven
  definitions.
- How each pattern is built in the repository (scenarios s01 to s04 and s08), with the code that
  matters and the reasons behind it.
- When each pattern is the wrong choice, and what to use instead.
- The pitfalls that cost teams the most time: schema drift, duplicates, time zones, deletes and
  retention.

[Chapter 3](03-foundations.md) explained bronze: data as received, append-only, with audit columns. This chapter is about
getting it there. The full comparison, with the status of every option, is in the
[ingestion decision guide](../decisions/ingestion.md); each scenario's README has its settings and
details.

## Choosing a pattern

Most of the decision follows from one question: *how does the source give you its data?*

```mermaid
flowchart TD
  q1{"Does the source<br/>deliver files?"} -->|yes| al["Auto Loader<br/>(s01)"]
  q1 -->|no| q2{"Only read in place?<br/>(small reference data,<br/>exploration, reconciliation)"}
  q2 -->|yes| fed["Lakehouse Federation<br/>(s02 b)"]
  q2 -->|no| q3{"Lakeflow Connect<br/>connector exists?"}
  q3 -->|yes| lc["Lakeflow Connect<br/>(s02 a; SaaS for s03 sources)"]
  q3 -->|no| q4{"What is it?"}
  q4 -->|database| jdbc["JDBC watermark job<br/>(s02 c)"]
  q4 -->|REST API| rest["REST Python data source<br/>(s03)"]
  q4 -->|event stream| eh["Event Hubs, Kafka endpoint<br/>(s04)"]
  al -.->|"many similar feeds"| md["metadata-driven<br/>definitions (s08)"]
```

Two rules sit behind the tree:

- **A managed connector beats code.** Lakeflow Connect handles deletes, schema changes, API limits
  and retries without any code to maintain. Custom code (JDBC, REST) is for what no connector
  covers.
- **Copy only what you must.** Federation reads a table in place, so small reference tables and
  migration checks need no pipeline at all.

SAP is a special case: there is no Lakeflow Connect SAP connector and no SAP HANA federation. Use
the SAP Business Data Cloud connector if it is licensed; otherwise ADF keeps landing SAP extracts
as files for Auto Loader ([Chapter 11](11-migration.md)).

The data product template offers the same patterns as answers to its `ingestion_pattern` question:
`autoloader` (s01), `lakeflow-connect` (s02 a), `jdbc` (s02 c), `rest` (s03), `metadata-driven`
(s08) and `none` (the product reads tables that already exist).

## Files: Auto Loader (s01)

**Auto Loader** (`cloudFiles`) reads new files from a folder incrementally. It remembers which
files it has read, infers the schema and evolves it, and keeps values that do not fit in a
`_rescued_data` column instead of failing. Inside a pipeline, the schema and checkpoint locations
are managed for you.

Scenario s01 (`src/pipelines/s01_files_autoloader`) shows one feed per format: CSV, JSON, Parquet
and XML, plus an optional Excel feed. The Excel table is declared only when the pipeline setting
`excel_folder` names a folder; `bundles/reference` leaves it empty, because Auto Loader cannot
infer a schema from an empty folder and the seed job writes no Excel files. The CSV feed:

```python
SOURCE = landing_path(spark, "s01/order_lines_csv")
FILE_OPTIONS = file_event_options(spark)


@dp.table(name="s01_order_lines_csv", cluster_by_auto=True, comment="...")
def s01_order_lines_csv():
    files = read_stream(
        spark,
        SOURCE,
        "csv",
        schema_hints="OrderID STRING, LineNumber INT, ..., NetAmount DECIMAL(12,2), ...",
        options={"delimiter": ";", **FILE_OPTIONS},
        schema_evolution_mode="addNewColumns",
    )
    return add_audit_columns(files, "portal", from_files=True)
```

- `landing_path` joins the pipeline setting `landing_root` (the source's landing volume, for
  example `/Volumes/dev_reference/landing/files`) with the feed's folder. The path is read when the
  pipeline graph is built, so a missing setting fails before any data moves.
- `file_event_options` turns on **managed file events**: Auto Loader learns about new files from
  the external location's event queue instead of listing the folder. Listing gets slower and costs
  more storage calls as files accumulate; file events cost the same however large the folder.
  Terraform enables file events on the landing external location ([Chapter 4](04-infrastructure.md)).
- `read_stream` (from `dataplatform.ingestion.autoloader`) applies the platform's defaults for the
  format (a header row and type inference for CSV) and validates the options: XML without a
  `rowTag`, or Excel with schema evolution, fails at once.
- **Schema hints** pin the types that inference would get wrong: IDs that look numeric, money that
  would become `DOUBLE`. Everything else is inferred.
- **`schema_evolution_mode`** decides what happens when a new column appears. The feeds show the
  choices: `addNewColumns` in the CSV feed (the stream stops once, then the table gains the
  column) and `rescue` in the JSON and XML feeds (the schema never changes; new fields go to
  `_rescued_data`). The library sets `none` for the optional Excel feed, because streaming Excel
  reads need it.
- `add_audit_columns(..., from_files=True)` records the landing file and its modification time
  ([Chapter 7](07-shared-library.md)).

**Avoid Auto Loader** for a source that has a connector, and for a one-off load of historic files,
where `COPY INTO` is simpler: it is idempotent and leaves no stream to manage.

!!! warning "Pitfall"
    With `addNewColumns`, a new column stops the stream once with `UnknownFieldException`. In
    production mode the pipeline retries and continues with the wider schema; in development mode
    (your dev deployment) you start the update again. And inferred types change when the data
    changes, so hint every column that silver depends on.

## Relational databases (s02)

Scenario s02 compares four ways to bring a table from an ERP or line-of-business database, in order
of preference.

### (a) Lakeflow Connect

**Lakeflow Connect** is Databricks' managed ingestion. For SQL Server it reads change tracking or
CDC (change data capture), so deletes and late commits arrive without code. It has two parts:

- an **ingestion gateway**, a pipeline on classic compute in the workspace VNet that reads the
  source's changes continuously and stages them in a volume (it must reach the database privately);
- an **ingestion pipeline** on serverless that applies the staged changes to bronze streaming
  tables, as SCD type 1 (latest values) or type 2 (history).

For Oracle, PostgreSQL, MySQL and Teradata there are also **query-based connectors**, which need no
gateway and read changed rows by a cursor column. Some connectors are not yet generally available,
for example Oracle CDC [BETA] and the PostgreSQL connector [PUBLIC PREVIEW]; the
[ingestion decision guide](../decisions/ingestion.md) lists them all.

In the repository, Lakeflow Connect exists as **snippets**, not as a running scenario: the resource
library has the gateway (`lakeflow_connect_gateway.pipeline.yml`), the ingestion pipeline
(`lakeflow_connect_ingestion.pipeline.yml`) and the job that schedules it
(`lakeflow_connect.job.yml`), and the template generates them for `lakeflow-connect` products. The
ingestion pipeline declares tables, not code:

```yaml
ingestion_definition:
  ingestion_gateway_id: ${resources.pipelines.example_gateway.id}
  table_configuration:
    scd_type: SCD_TYPE_1
  objects:
    - table:
        source_catalog: erp
        source_schema: dbo
        source_table: customers
        destination_catalog: ${var.catalog}
        destination_schema: ${var.bronze_erp_schema}
    - schema:
        source_catalog: erp
        source_schema: sales
        destination_catalog: ${var.catalog}
        destination_schema: ${var.bronze_erp_schema}
```

- `ingestion_gateway_id` links the pipeline to the gateway, and through it to the Unity Catalog
  connection that holds the host and credentials. Terraform layer 30 creates that connection, so
  no secret appears in the bundle.
- A `table` object ingests one table; a `schema` object ingests a whole schema and picks up new
  source tables automatically.
- `SCD_TYPE_1` keeps bronze as the latest state; history is usually built in silver ([Chapter 9](09-transformation.md)).

!!! warning "Pitfall"
    A gateway holds classic compute for as long as it runs. It is continuous in prod only: in dev
    and test, the paused-trigger presets also switch `continuous` off. To test there, start the
    gateway, run the ingestion pipeline, then stop the gateway again (the snippet's comments give
    the commands).

### (b) Lakehouse Federation

**Lakehouse Federation** reads a database in place through a **foreign catalog**: a Unity Catalog
catalog whose tables are queries against the remote database, with the credentials held by a Unity
Catalog connection. Scenario s02 b materializes the ERP's outlet master in bronze with one SQL
statement (`src/pipelines/s02_relational/transformations/federated_outlets.sql`):

```sql
CREATE OR REFRESH MATERIALIZED VIEW s02_outlets_federated
CLUSTER BY AUTO
COMMENT 'Outlet master of the ERP, read through Lakehouse Federation and refreshed in full on each update.'
AS SELECT
    *,
    current_timestamp() AS _ingested_at,
    'erp' AS _source_system
FROM ${source_catalog}.${source_schema}.outlets;
```

- `${source_catalog}` and `${source_schema}` are pipeline settings, so the foreign catalog of each
  environment (`<env>_<source>`, from layer 30 `foreign_catalogs`) is used without changing code.
- A federated source has no change feed, so **every refresh reads the whole remote table**, on the
  source database. That is fine for master data of up to a few million rows refreshed a few times
  a day, and wrong for large or fast-changing tables.

Federation is also the migration's best friend: the reconciliation jobs compare Synapse tables,
read in place, with the new gold tables (Chapters 10 and 11).

### (c) The JDBC watermark job

When neither a connector nor federation fits, or when an ADF copy with a watermark is being
replaced like for like, `src/jobs/jdbc_incremental_extract.py` extracts one table incrementally. It
remembers the highest value of a column that only grows, a last-modified timestamp or a rowversion
number, and each run reads only the rows above it:

```mermaid
sequenceDiagram
  participant Job as JDBC extract job (classic cluster)
  participant WM as ops.jdbc_watermarks
  participant Src as Source database
  participant Br as bronze table
  Job->>WM: read the stored high mark
  Job->>Src: SELECT MAX(modified_at)
  Note over Job: next_window(stored, source max, overlap)
  Job->>Src: SELECT ... WHERE modified_at > low AND modified_at <= high
  Src-->>Job: changed rows (partitioned read)
  Job->>Br: append, with audit columns
  Job->>WM: store the new high mark (only after the write)
```

The heart of it, from `dataplatform.ingestion.jdbc.extract`:

```python
window = next_window(stored, high_row[0] if high_row else None, source.kind, source.overlap)
if window is None:
    log_event(_LOG, "jdbc_extract_skipped", source=source.key, reason="no new rows", high_mark=stored)
    return None
...
write(add_audit_columns(reader.load(), source.source_system, load_id=load_id))
store.set(source.key, window.high)  # only after a successful write: at-least-once
```

- `next_window` returns `None` when the source has nothing new, so an idle run costs one small
  query. With an `overlap`, it moves the lower bound back to catch rows committed late with an
  older timestamp.
- The query is **pushed down**: it runs on the source (`build_query` wraps it as a derived table),
  so only changed rows cross the network. Column and table names are checked against a strict
  identifier pattern before they are put into SQL.
- The watermark moves **after** the write. A run that fails in between reads the same window
  again: the job is *at-least-once*, never *at-most-once*.

It runs on a **classic job cluster** under the Terraform `job-classic` policy, because serverless
reaches external databases only through Unity Catalog connections, and a JDBC URL with credentials
from the secret scope needs compute inside the network. The serverless alternative is a Unity
Catalog JDBC connection (`CREATE CONNECTION ... TYPE JDBC`), generally available from Databricks
Runtime 19; the Terraform provider pinned in the repository cannot create one yet.

!!! warning "Pitfall"
    Bronze holds duplicates after a retry or an `--overlap` re-read. That is by design, and it means
    the silver table built on it **must** keep the latest row per key: `AUTO CDC` with
    `sequence_by` on the watermark column, as the template's `jdbc` pattern does ([Chapter 9](09-transformation.md)). Two
    more traps: a watermark cannot see deletes (use Lakeflow Connect CDC when they matter), and
    timestamps are compared as the source stores them, through the JVM time zone, which is UTC on
    Databricks. Never set `user.timezone` on a cluster that runs this extract.

## SaaS and REST APIs (s03)

First check the Lakeflow Connect connector list (Salesforce, Dynamics 365, ServiceNow, Workday
Reports, SharePoint, NetSuite, Google Analytics and more). When an application has a REST API and
no connector, scenario s03 reads it with the library's `rest_api` **Python data source**, a custom
Spark source written with the Python Data Source API:

```python
spark.dataSource.register(RestDataSource)

BRONZE_TABLE = f"{setting(spark, 'bronze_schema')}.s03_orders_api"
...


@dp.table(
    name=BRONZE_TABLE,
    cluster_by_auto=True,
    comment="Order records of the SaaS API as delivered (raw JSON in `record`), with audit columns.",
)
def s03_orders_api():
    token = get_secret(SECRET_SCOPE, TOKEN_KEY)
    records = spark.readStream.format("rest_api").options(**API_OPTIONS, auth_token=token).load()
    return add_audit_columns(records, "api")
```

- `spark.dataSource.register` makes `rest_api` usable as a format, as a batch or a stream.
- The token is read from the secret scope when the update runs, never written in configuration.
  The data source keeps option values whose key contains "token" out of plans and the UI.
- The stream's **offset** is the highest `updated_at` it has delivered, kept in the checkpoint; the
  next request asks the API for records updated since then. Records with exactly that timestamp
  are delivered again, so a change in the same second is never lost; the silver `AUTO CDC` table
  absorbs the duplicates.
- The client retries 408, 425, 429, 500, 502, 503 and 504 responses with backoff, honours `Retry-After`, applies
  a client-side rate limit, and never puts the token or the query string in an error message.

Bronze keeps each record as raw JSON (`record`), so a new API field arrives without a pipeline
change; silver parses the fields it needs.

!!! warning "Pitfall"
    The streaming reader of the Python Data Source API is [STATUS UNCONFIRMED]: its documentation
    carried no release label when the repository was written. Confirm its status before production
    use. The fallback is the batch reader in a scheduled job that appends to bronze. And deletes are
    invisible unless the API reports them; map such a status to `apply_as_deletes` in the silver
    flow.

## Event streams (s04)

Scenario s04 reads telemetry from coolers in outlets (temperature and door state every minute) from
an **Azure Event Hub**, through its Kafka-compatible endpoint:

```python
OPTIONS = kafka_options(
    setting(spark, "eventhubs_namespace"),
    setting(spark, "eventhubs_name"),
    setting(spark, "service_credential"),
)


@dp.table(name=f"{BRONZE_SCHEMA}.s04_cooler_events", cluster_by_auto=True, ...)
def s04_cooler_events():
    events = spark.readStream.format("kafka").options(**OPTIONS).load()
    return add_audit_columns(
        events.select(
            F.col("key").cast("string").alias("key"),
            F.col("value").cast("string").alias("value"),
            "topic",
            "partition",
            "offset",
            F.col("timestamp").alias("enqueued_at"),
        ),
        "events",
    )
```

- `kafka_options` sets the bootstrap server (`<namespace>.servicebus.windows.net:9093`) and
  `databricks.serviceCredential`: a **Unity Catalog service credential** (layer 30) whose managed
  identity has the "Azure Event Hubs Data Receiver" role. There is no connection string or secret
  anywhere.
- Bronze keeps the payload as text plus the partition and offset, which identify an event exactly.
  The checkpoint records offsets per partition, so a restart neither loses nor repeats events.
- The same pipeline then parses the payload (a temporary view) and aggregates the readings into
  5-minute windows per cooler with a **watermark**: a window is written once a reading 10 minutes
  past its end has arrived ([Chapter 9](09-transformation.md)).

**Avoid Event Hubs** when producers can write straight into a table: **Zerobus Ingest** accepts
records over gRPC or REST and writes them to a Delta table without a message bus. For latency in
seconds, keep the pipeline triggered and run it from a continuous job (the resource library's
`continuous_pipeline.job.yml`).

!!! warning "Pitfall"
    Adding `kafka.sasl.*` or `kafka.security.protocol` options next to the service credential breaks
    the connection. And Event Hubs keeps events only for its retention period (1 to 90 days by tier):
    a pipeline paused for longer loses the oldest events. Spark does not commit offsets to Event
    Hubs, so give every other consumer its own consumer group.

## Many similar sources: metadata-driven ingestion (s08)

A migration often brings dozens of ADF copy pipelines that differ only in a folder, a format, the
keys and some rules. Writing one pipeline file per source would copy the same code dozens of times.
Scenario s08 declares bronze and silver for every source **from YAML**:

```mermaid
flowchart LR
  yml["src/config/sources/*.yml<br/>one file per source"] -->|"load_sources()<br/>validated at graph build"| defs["SourceDefinition<br/>objects"]
  rules["src/config/quality/*.yml<br/>rule sets"] --> reg
  defs --> reg["register(dp, spark, source, settings)"]
  reg --> br[("bronze<br/>&lt;bronze_schema&gt;.&lt;system&gt;_&lt;name&gt;<br/>Auto Loader")]
  reg --> view["changes view"]
  view --> sv[("silver &lt;name&gt;<br/>AUTO CDC, SCD 1 or 2,<br/>expectations")]
```

A definition is a short file. This one, `src/config/sources/depot_stock.yml`, is switched off:

```yaml
name: depot_stock
description: Stock on hand per depot and SKU from the warehouse management system (parquet).
source_system: wms
format: parquet
path: wms/depot_stock
keys: [depot_id, sku]
sequence_by: snapshot_at
enabled: false
```

The whole pipeline file, `src/pipelines/s08_metadata_driven/transformations/generate.py`, loops over
the definitions:

```python
CONFIG_ROOT = setting(spark, "config_root").rstrip("/")
SOURCES = load_sources(f"{CONFIG_ROOT}/sources")
RULE_SETS = {name: load_rule_set(f"{CONFIG_ROOT}/quality/{name}.yml") for name in {s.rule_set for s in SOURCES} if name}
SETTINGS = Settings(
    bronze_schema=setting(spark, "bronze_schema"),
    landing_root=setting(spark, "landing_root"),
    rule_sets=RULE_SETS,
)

for source in SOURCES:
    register(dp, spark, source, SETTINGS)
```

- Definitions are checked twice: against `src/config/schemas/source.schema.json` by the contract
  tests in CI, and by `load_sources` when the pipeline graph is built. A typo fails before any data
  moves, naming the file and the field.
- Onboarding a source is one YAML file reviewed in a pull request: location, format, keys, change
  order, SCD type, history exceptions and the rule set.

**Avoid it** when a source needs bespoke cleansing or joins: write that source as code (s06) next to
the generated datasets. Do not grow the definition format into a programming language. The
[metadata-driven decision guide](../decisions/metadata-driven.md) weighs the two styles.

!!! warning "Pitfall"
    Removing a definition removes its datasets from the pipeline, and the tables stop updating.
    Set `enabled: false` to keep them. Changing `keys`, `sequence_by` or `scd_type` of a live source
    needs a full refresh of its silver table
    (`databricks bundle run reference_s08_metadata --full-refresh outlets -t dev --profile <your-profile>`).

## What every pattern has in common

Whatever the source, the bronze tables look alike, and that is deliberate:

- **One bronze schema per source** (`bronze_<source>`), created by Terraform.
- **Data as received**: bronze keeps the source's column names and values; typing, renaming and
  deduplication happen in silver.
- **The same audit columns** from `add_audit_columns`, so lineage questions have one answer shape
  (the federated s02 view adds two of them in SQL; Lakeflow Connect tables, declared by the
  connector, have none).
- **No secrets in code**: connections and service credentials first, the Key Vault-backed secret
  scope only for what they do not cover ([Chapter 12](12-governance-security.md)).
- **At-least-once is normal.** Retries, overlaps and replays produce duplicates in bronze; silver
  is where each business key becomes one row ([Chapter 9](09-transformation.md)).

## Key takeaways

- Choose by how the source delivers data: files to Auto Loader, connector-supported databases and
  SaaS to Lakeflow Connect, read-in-place needs to Federation, and custom code (JDBC, REST) only
  where nothing else fits.
- Auto Loader with managed file events, schema hints and an explicit schema-evolution mode is the
  file pattern; `COPY INTO` remains the tool for one-off historic loads.
- Lakeflow Connect is in the repository as resource-library snippets and a template pattern, not a
  running scenario.
- The JDBC watermark job and the REST source are at-least-once by design; the silver table built on
  them must keep the latest row per key.
- Event Hubs is read through its Kafka endpoint with a service credential, so no secret exists; keep
  pauses shorter than the retention period.
- Metadata-driven definitions turn many similar sources into YAML files, validated in CI and at
  graph build.
- Next, [Chapter 9](09-transformation.md) turns bronze into silver and gold.

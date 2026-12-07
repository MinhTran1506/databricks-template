# Phase 5 — ADF and Synapse Migration Toolkit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The `migration/` toolkit of design §7: mapping guides ADF → Databricks and Synapse → Databricks, inventory extractors and templates, ADF and T-SQL examples whose Databricks side is proven (parsed, executed or validated), Lakebridge configuration templates, a reconciliation bundle built on `dataplatform.reconcile`, and the wave, cutover and runbook templates — with `ruff`, `sqlfluff` and `pytest` (unit, contract, bundles) green.

**Architecture:** Inventory and conversion knowledge is data plus small stdlib scripts: the ADF inventory script reads an ADF Git folder or an ARM export into the `adf_pipelines.csv` template; the Synapse inventory is one T-SQL query whose columns are the `synapse_objects.csv` template. ADF examples are real ADF JSON whose Databricks equivalents are the reference implementations already validated in Phase 4 (no second copy). Each Synapse pattern is a `synapse.sql` / `databricks.sql` pair: both parse in their sqlfluff dialect, and the Databricks side runs on local Spark over temporary views (or, when it needs Delta or workspace-only SQL, in the Phase 6 workspace suite). The reconciliation bundle runs a job that reads Synapse through Lakehouse Federation and the migrated tables, applies the library's checks per table of a wave definition (YAML, JSON-schema validated) and appends results to `reconciliation_results` in the platform catalog's `reconciliation` schema (Terraform layer 30; a personal schema in dev), which a view and a notebook report on.

**Tech Stack:** Python 3.12 stdlib (`json`, `csv`, `argparse`, `pathlib`) for the scripts; PySpark 4.3 local Spark Connect for tests; sqlfluff 4.6 dialects `tsql` and `databricks`; jsonschema; Databricks CLI ≥ 1.30 (`bundle validate --strict`); Lakebridge (Databricks Labs) for analysis, transpilation and SQL Server/Oracle reconciliation.

## Global Constraints

- Current Databricks APIs only: Unity Catalog three-part names, serverless first, no DBFS mounts, no Hive metastore, no `/Workspace/Shared`, no `import dlt`, no `APPLY CHANGES`.
- Reuse, never duplicate: `dataplatform.reconcile.compare` (counts, aggregates, column hashes, rows), `dataplatform.common.config.qualified`, `dataplatform.common.logging`, the shared bundle includes (`bundles/_shared/{targets,variables,permissions}.yml`), the conformance check, personal dev schemas, and the Phase 4 reference implementations as the "after" side of ADF examples.
- Idempotent and parameterized: no hard-coded catalogs, schemas, hosts or secrets; SQL files take `:catalog` / `:schema` parameter markers; the job takes CLI arguments.
- Service principals and OAuth only; Synapse is read through a Unity Catalog connection + foreign catalog (Terraform layer 30 `connections` / `foreign_catalogs`, commented examples already present), never with credentials in code.
- No company names, IDs or IPs; `<<FILL_ME>>` for company values; example data is the generic FMCG domain (outlets, products, orders, sales).
- Every file complete; comments explain why; preview features flagged inline ([PREVIEW], [BETA], [STATUS UNCONFIRMED]); the recommended option implemented, the alternative documented.
- Line endings LF (`.gitattributes`); files written with `newline="\n"`.

## Verified facts

Documentation check of 2026-12-06 (official docs only; "no label" = the page shows no preview/beta status).

**Lakebridge** (v0.16.0, 2026-11-19; no page shows a GA/preview label, features tagged as noted):
- Install `databricks labs install lakebridge`; then `databricks labs lakebridge install-transpile` (`--include-llm-transpiler true` adds Switch) and `databricks labs lakebridge configure-reconcile`. Needs Python 3.10–3.14, Java 21+ (Morpheus), CLI auth (PAT or service principal), access to GitHub, Maven Central, PyPI.
- Analyzer: `databricks labs lakebridge analyze --source-directory <dir> --report-file <file> --source-tech <tech> [--generate-json true]` → `.xlsx` (+ JSON). Sources include Synapse, ADF, SSIS, MS SQL Server; exact `--source-tech` strings undocumented (omit it and the CLI prompts).
- Transpile: `databricks labs lakebridge transpile --transpiler-config-path <abs> --input-source <abs> --source-dialect synapse --output-folder <abs> [--error-file-path <p>] [--skip-validation true|false] [--catalog-name <c>] [--schema-name <s>]` (validation on by default; catalog/schema default `remorph`/`transpiler`). Dialect `synapse` (dedicated pools) and `mssql`: BladeBridge → DBSQL, Morpheus → DBSQL, Switch → Spark SQL; one transpiler at a time. Switch (`llm-transpile`) is "Experimental", runs as a Databricks job and writes notebooks. Plugin folders (source, `transpiler/installers.py` + `repository.py`): `~/.databricks/labs/remorph-transpilers/databricks-morph-plugin/lib/config.yml` (Morpheus) and `.../bladebridge/lib/config.yml` (BladeBridge).
- Reconcile: supported sources Oracle, Snowflake, SQL Server, Redshift, Teradata, BigQuery, Databricks — **not Synapse** (a config tab "MS SQL Server (incl. Synapse)" uses `dialect: mssql`, but `remote_query`, which Reconcile uses, does not list SQL DW connections: Synapse through Lakebridge Reconcile needs a spike → our own reconciliation job is the Synapse path). Needs a UC connection + `USE CONNECTION`, the `remote_query` preview enabled; serverless default, classic DBR 17.3+ (checked again 2026-12-07: the Databricks `remote_query` reference shows no label and requires DBR 18.3+ or a Pro/serverless warehouse 2025.35+ → [STATUS UNCONFIRMED] whether the preview toggle is still needed; README says use 18.3). Config `.lakebridge/reconcile.yml` (`report_type`, `source{dialect, catalog, schema, uc_connection_name}`, `target{catalog, schema}`, `metadata_config{catalog, schema, volume}`, `job_overrides`, `hash_expression_overrides`) and table config `.lakebridge/recon_config_<SOURCE>_<CONNECTION>_<REPORT_TYPE>.json` `{"tables": [{source_name, target_name, join_columns, select_columns, drop_columns, column_mapping, transformations, column_thresholds, table_thresholds, filters{source, target}, aggregates, ...}]}`; report types `schema`, `row`, `data`, `all`. The file name is built in code as `recon_config_{source.dialect}_{uc_connection_name or catalog}_{report_type}.json` (`ReconcileConfig.table_recon_filename`; the docs' SQL Server example says `tsql`, the code uses the dialect, `mssql`); `TableRecon.__version__ = 2` (the file's `"version": 2`). A transformation is used as written and replaces the default NULL handling: `coalesce(cast(... as string), '_null_recon_')`.

**Databricks SQL** (no labels unless quoted):
- SQL scripting DBSQL / DBR 16.3+: `BEGIN…END`, `IF`, `CASE`, `WHILE`, `FOR`, `LOOP`, `REPEAT`, `LEAVE`, `ITERATE`, `SIGNAL`, `RESIGNAL` (handlers only), `GET DIAGNOSTICS`, `DECLARE {EXIT|CONTINUE} HANDLER FOR {SQLSTATE '…'|condition|SQLEXCEPTION|NOT FOUND}`; cursors and CONTINUE handlers DBR 18.1+; `BEGIN ATOMIC` "Public Preview". `SIGNAL … SET MESSAGE_TEXT` takes a string literal; dynamic messages use `SIGNAL USER_RAISED_EXCEPTION SET MESSAGE_ARGUMENTS = <map variable>` (`errorMessage`). Running a compound statement in a jobs **SQL file task** is not stated → [STATUS UNCONFIRMED], checked by the Phase 6 workspace suite.
- `CREATE PROCEDURE … LANGUAGE SQL SQL SECURITY INVOKER AS <compound>` + `CALL`: DBSQL / DBR 17.0+, Unity Catalog only.
- Temporary tables `CREATE TEMP TABLE`: DBSQL / DBR 18.1+ (no `CLUSTER BY`, no `DELETE`, session-scoped).
- `EXECUTE IMMEDIATE sql [INTO var] [USING expr AS name]`: DBR 14.3+ (expressions as arguments DBR 17.3+; `INTO` a script-local variable not shown in the docs → Phase 6 smoke test). `IDENTIFIER()`: DBR 13.3+; the `IDENTIFIER(strExpr)` concatenation form is deprecated from DBR 18.0 in favour of coalesced literals (`:schema '.' :table`).
- `string_agg` / `listagg` `[DISTINCT] … WITHIN GROUP (ORDER BY …)`: DBR 16.4+ (default delimiter `''`). `MERGE … WHEN NOT MATCHED BY SOURCE`: DBR 12.2+.
- Identity columns: BIGINT only, "unique but not guaranteed to be contiguous", "disables concurrent transactions", not in CTAS.
- `datediff(unit, start, end)` counts whole elapsed units (T-SQL `DATEDIFF` counts boundaries crossed). Collations DBSQL / DBR 16.1+ (`UTF8_LCASE` "well-suited for data warehouse migrations"; Delta columns 16.4+; schema/catalog `DEFAULT COLLATION` 17.1+). `TINYINT` is signed (−128..127; T-SQL `tinyint` 0..255 → `SMALLINT`). `TIMESTAMP_NTZ` "Public Preview". `concat_ws` skips NULLs. The `RTRIM` collation modifier is DBR 16.2+ and the grammar allows modifiers on `UNICODE` / locale collations only (no `UTF8_LCASE_RTRIM`): `UNICODE_CI_RTRIM` is the `_CI_AS` equivalent. Verified on local Spark 4.3: `'Online ' COLLATE UTF8_LCASE = 'online'` false, `UNICODE_CI_RTRIM` true (also in `instr`, joins, `IS DISTINCT FROM`, `string_agg` with the delimiter collated too); `try_cast('' AS INT)` NULL (T-SQL `TRY_CONVERT` gives 0); `avg(int)` DOUBLE; `substring('abc', 0, 2)` `'ab'` (T-SQL `'a'`); `DIV` BIGINT; `dateadd(DAY, …)` TIMESTAMP, `date_add` DATE; `xxhash64` differs for INT, BIGINT and STRING of one value. T-SQL weeks count Sundays whatever `DATEFIRST` says.

**ADF:** Databricks Job activity `"type": "DatabricksJob"`, `typeProperties.jobId` (sample spells `jobID`) + `jobParameters` (serverless; no label); linked service `AzureDatabricks` with `authentication: "MSI"` + `workspaceResourceId` (system-assigned identity). Git: collaboration and publish (`adf_publish`) branches; subfolder names undocumented (parse case-insensitively). ARM: types `Microsoft.DataFactory/factories/<kind>` in any case, names `[concat(...)]` or `[format(...)]`. Control flow nesting: ForEach/Until `activities`, IfCondition `ifTrueActivities`/`ifFalseActivities`, Switch `cases[].activities` + `defaultActivities`. Triggers: Schedule (`recurrence`, many pipelines), TumblingWindow (one `pipeline`), BlobEvents, CustomEvents. The Databricks Job activity runs the job on serverless. Generic error handling: Upon Failure + Upon Skip from the last activity (`dependencyConditions: ["Failed", "Skipped"]`). Recommended `AzureSqlDW` linked service: `server`, `database`, `encrypt`, `trustServerCertificate`, `authenticationType: SystemAssignedManagedIdentity`.

**Synapse:** sizes from `sys.dm_pdw_nodes_db_partition_stats` joined through `sys.pdw_table_mappings` / `sys.pdw_nodes_tables` (the documented `vTableSizes` query); distribution `sys.pdw_table_distribution_properties.distribution_policy_desc` (HASH, ROUND_ROBIN, REPLICATE), hash columns `sys.pdw_column_distribution_properties.distribution_ordinal` ≥ 1; `sys.indexes.type` 0 heap, 1 clustered, 5 clustered columnstore; code in `sys.sql_modules.definition`; `sys.external_tables`. Materialized views: `sys.views` with a `sys.indexes` row `index_id < 2` (Microsoft's query); their distribution in `sys.pdw_materialized_view_distribution_properties` / `sys.pdw_materialized_view_column_distribution_properties`. Dedicated pool procedures have no parameter defaults; `UPDATE … FROM` accepts ANSI joins.

**Lakehouse Federation (`TYPE sqldw`, no label):** user/password only (stored in the connection, from secrets); pushes down filters, projections, limit, aggregates, sort with limit — **not joins or window functions**; `tinyint` → `ByteType` (values above 127 need a cast on the Synapse side); `datetime` → TIMESTAMP; `time` → TimestampType; `datetimeoffset` not in the mapping table. `CAST` and string functions push down in filters only (an aggregate over a cast column runs in Spark).

**Power BI:** connector "Azure Databricks" (server hostname + HTTP path; Import or DirectQuery, SQL warehouse for DirectQuery); Microsoft Entra ID, PAT, or M2M OAuth client credentials (*Databricks Client Credentials*; Power BI Desktop 2.143.878.0+); SSO in the service is for DirectQuery ("Report viewers can only access this data source with their own Power BI identities using Direct Query"), refresh uses the stored credential.

## File structure

```text
migration/
  README.md                          # map of the toolkit, phased approach in one table, where each tool lives
  inventory/
    README.md                        # every column of the five templates, status values, who fills what
    adf_pipelines.csv                # templates: header only, documented in README.md (filled by adf_inventory.py)
    synapse_objects.csv              # filled by synapse/scripts/inventory.sql
    sources.csv
    powerbi_datasets.csv
    waves.csv
    wave-plan.md                     # wave plan template (scope, dependencies, parallel run, exit criteria)
  adf/
    README.md                        # how to export/inventory a factory; examples index (ADF -> Databricks, side by side)
    scripts/adf_inventory.py         # ADF Git folder or ARMTemplateForFactory.json -> adf_pipelines.csv rows
    examples/factory/                # an ADF Git folder: pipeline/, dataset/, linkedService/, trigger/, dataflow/
  synapse/
    README.md                        # how to run the inventory; examples index; Lakebridge transpile hand-off
    scripts/inventory.sql            # one T-SQL query over sys.* catalog views -> synapse_objects.csv columns
    examples/NN_<pattern>/{synapse.sql,databricks.sql}
  lakebridge/
    README.md                        # install, analyze, transpile, reconcile (SQL Server/Oracle) commands
    transpile/config.yml             # transpile configuration template
    reconcile/...                    # reconcile configuration + table configuration templates
  reconciliation/                    # bundle "reconciliation" (deployable)
    README.md
    databricks.yml
    resources/reconcile.job.yml
    config/waves/wave_01_sales.yml   # example wave: table pairs, keys, measures, filters, checks
    src/reconcile_wave.py            # job script (uses dataplatform.reconcile)
    src/sql/v_reconciliation_latest.sql
    src/reconciliation_report.py     # notebook (source format): latest status per table, failing samples
  cutover/
    checklist.md                     # go/no-go, freeze, cutover, Power BI switch, rollback, decommission
    runbook-template.md              # timeline, roles, steps with owner / command / verification / rollback
src/config/schemas/reconciliation_wave.schema.json
docs/migration/
  adf-mapping.md                     # ADF construct -> Databricks equivalent -> notes -> example
  synapse-mapping.md                 # T-SQL construct / type -> Databricks SQL -> notes -> example
  phased-approach.md                 # assess -> convert -> land -> federate -> parallel run -> reconcile -> switch BI -> decommission; hybrid ADF
  reconciliation.md                  # configuring a wave, running it, reading the report; Lakebridge Reconcile for SQL Server/Oracle
tests/
  conftest.py                        # + script_module fixture (import a repository script by path)
  sql_script.py                      # split a SQL file into statements (quotes, comments, BEGIN/END blocks)
  unit/test_sql_script.py
  unit/test_adf_inventory.py
  unit/test_synapse_examples.py
  unit/test_reconcile_wave.py
  contract/test_migration_assets.py  # dialect parse, CSV templates, inventory columns, Lakebridge configs, links, wave schema
  bundles/                           # bundle_dirs + prepare also cover migration/
```

**Spec deviations (decided up front):**
- The mapping guides are written now in `docs/migration/` (design §2: "source of truth lives in docs/"); Phase 7 adds them to the MkDocs nav and cross-links. `migration/adf/README.md` links to the guide instead of a separate `mapping-guide.md` pointer file.
- ADF examples have no new Databricks YAML: each example pipeline's equivalent is an existing, validated reference resource (`bundles/reference*`, resource library, template patterns). The examples README shows them side by side; a contract test checks every linked file exists, and the inventory script's suggested target for each example names that equivalent.
- The reconciliation report is a view (`v_reconciliation_latest`) plus a thin notebook (design: "report notebook"); the view is unit-tested on local Spark like the DQ views.
- T-SQL files are excluded from the repository-wide `databricks` sqlfluff lint (`.sqlfluffignore`) and parsed with the `tsql` dialect by the contract test instead.

## Tasks

### Task 1: Test support — statement splitter and script loader
**Files:** Create `tests/sql_script.py`, `tests/unit/test_sql_script.py`; modify `tests/conftest.py`, `pyproject.toml` (`known-first-party` += `sql_script`).
**Interfaces (produced):**
- `sql_script.statements(text: str) -> list[str]`: top-level statements without the trailing `;`, comments kept inside statements; `;` inside quotes, `--` and `/* */` comments, and inside `BEGIN ... END` blocks (nested; `END IF|WHILE|FOR|LOOP|CASE|REPEAT` do not close a block) does not split.
- `sql_script.run(spark, text: str, args: dict[str, object] | None = None, skip: tuple[str, ...] = ("USE CATALOG",)) -> list[Row]`: executes each statement (except those starting with a `skip` prefix, case-insensitive) with `spark.sql(statement, args)` and returns the last statement's rows.
- fixture `script_module(relative_path: str) -> ModuleType` (session scope, cached): imports a repository file by path (`migration/adf/scripts/adf_inventory.py`), reusing `_load_by_path`.
- [ ] Tests first: split of `a; b`, quotes containing `;`, comments containing `;`, a script `BEGIN ... IF x THEN ...; END IF; ... END; SELECT 1` (two statements), nested `BEGIN BEGIN ... END; END`; `run` skips `USE CATALOG` and binds parameter markers → FAIL → implement → PASS.

### Task 2: Inventory templates and the ADF inventory script
**Files:** Create `migration/inventory/{adf_pipelines,synapse_objects,sources,powerbi_datasets,waves}.csv` (header only: an example row would be copied into real inventories; the columns are documented in `migration/inventory/README.md`), `migration/inventory/{README,wave-plan}.md`, `migration/adf/scripts/adf_inventory.py`, `migration/adf/examples/factory/**`, `tests/unit/test_adf_inventory.py`.
**Interfaces (produced):**
- `COLUMNS: tuple[str, ...]` = header of `adf_pipelines.csv`: `pipeline, folder, activities, activity_types, max_depth, parameters, datasets, linked_services, triggers, schedule, integration_runtimes, uses_data_flow, complexity, suggested_target, wave, owner, status, notes` (the last four left empty for people).
- `ACTIVITY_TARGETS: dict[str, str]`: ADF activity `type` → Databricks equivalent (short text, same wording as the docs guide).
- `load_factory(path: Path) -> Factory` (Git folder layout or an ARM template file; both yield the same `Factory(pipelines, datasets, linked_services, triggers, data_flows)` of dicts keyed by name).
- `inventory(factory: Factory) -> list[dict[str, str]]` (one row per pipeline, sorted by name): walks nested activities (`ForEach`, `IfCondition`, `Switch`, `Until`) for `activities` (count), `activity_types` (sorted, `;`-joined), `max_depth`; resolves datasets → linked services → integration runtimes (`connectVia`); triggers referencing the pipeline and a readable schedule; `complexity` simple | medium | complex (rule documented in the docstring: data flows, custom/web activities, depth ≥ 2 or > 10 activities); `suggested_target` from `ACTIVITY_TARGETS` (most specific activity first).
- `main(argv) -> int`: `python adf_inventory.py <factory-folder|ARMTemplateForFactory.json> --output adf_pipelines.csv`.
- Example factory (`migration/adf/examples/factory`), one pipeline per pattern, each with an equivalent already in the repository:
  1. `pl_sqlserver_incremental` — Lookup watermark → Copy (SQL Server via self-hosted IR) → Stored procedure updates the watermark ⇒ Lakeflow Connect (template `lakeflow-connect`) or JDBC watermark job (`bundles/reference-sources/resources/s02_jdbc_extract.job.yml`).
  2. `pl_landing_files` + `tr_landing_files` (storage event) — Copy landing → staging ⇒ `bundles/reference/resources/s01_file_arrival.job.yml` + `s01_files.pipeline.yml`.
  3. `pl_metadata_driven_copy` — Lookup control table → ForEach → Execute Pipeline `pl_copy_one_table` ⇒ `s08_metadata.pipeline.yml` + `src/config/sources/*.yml` (alternative: `bundles/_shared/resource-library/resources/for_each.job.yml`).
  4. `pl_clean_orders` — Execute Data Flow `df_clean_orders` ⇒ `s06_silver.pipeline.yml`.
  5. `pl_daily_orchestration` + `tr_daily_0600` (schedule) — Execute Pipeline ×2, If Condition on a Lookup, Web activity (failure mail via Logic App) ⇒ `reference_e2e.job.yml` (multi-task DAG, notifications) + resource library `condition_and_run_job.job.yml`.
  6. `pl_sales_backfill` + `tr_sales_tumbling` (tumbling window) ⇒ `s09_backfill.job.yml`.
  7. `pl_hybrid_run_databricks_job` — the hybrid-phase pattern: ADF calls a Databricks job by ID (Azure Databricks Job activity, managed identity linked service) ⇒ runs `reference_e2e`.
- [ ] Tests first: inventory of the example factory equals the expected rows (activities, types, depth, datasets, linked services, IRs, triggers, schedule, complexity, suggested target per pipeline); the same factory wrapped as an ARM template (built in the test from the Git files, `[concat(parameters('factoryName'), '/<name>')]` names) gives the same rows; CSV written by `main` has exactly `COLUMNS` as header and that header equals `migration/inventory/adf_pipelines.csv`; an unknown activity type maps to `review manually` → FAIL → implement → PASS.

### Task 3: Synapse inventory query and T-SQL examples
**Files:** Create `migration/synapse/scripts/inventory.sql`, `migration/synapse/examples/NN_<pattern>/{synapse.sql,databricks.sql}`, `migration/synapse/README.md`, `tests/unit/test_synapse_examples.py`; modify `.sqlfluffignore` (T-SQL files).
**Interfaces (produced):** `inventory.sql` returns the columns of `synapse_objects.csv` in order: `object_type, schema_name, object_name, distribution, distribution_column, index_type, row_count, size_mb, definition_lines, wave, target_object, conversion, owner, status, notes` (the last six empty for people).
**Examples** (each `databricks.sql` starts with `USE CATALOG IDENTIFIER(:catalog); USE SCHEMA IDENTIFIER(:schema);` — SQL-file-task ready):
  1. `01_ctas_distribution` — CTAS `WITH (DISTRIBUTION = HASH(...), CLUSTERED COLUMNSTORE INDEX)` + `CREATE STATISTICS` ⇒ `CREATE OR REPLACE TABLE ... CLUSTER BY AUTO AS SELECT` (statistics: predictive optimization). Query part local; whole file workspace (CLUSTER BY AUTO).
  2. `02_scalar_functions` — view with `ISNULL`, `IIF`, `CONVERT(..., 112)`, `FORMAT`, `DATEADD`, `EOMONTH`, `DATEDIFF`, `LEN`, `CHARINDEX`, `+` concatenation, `TRY_CONVERT`, `GETDATE` ⇒ `coalesce`, `if`, `date_format`, `dateadd`, `last_day`, `datediff(unit, ...)`, `length(rtrim())`, `instr`, `concat_ws` / `||`, `try_cast`, `current_timestamp()`. Local: the view's query over temporary views.
  3. `03_top_apply_string_agg` — `TOP n WITH TIES`, `CROSS APPLY` (latest order per outlet), `OUTER APPLY STRING_SPLIT`, `STRING_AGG` ⇒ `QUALIFY rank()`, `LATERAL` / `explode(split())`, `string_agg`. Local.
  4. `04_upsert_merge` — `UPDATE ... FROM` join + `INSERT ... WHERE NOT EXISTS` + `DELETE` of vanished rows ⇒ one `MERGE INTO ... WHEN NOT MATCHED BY SOURCE THEN DELETE`. Workspace (MERGE needs Delta).
  5. `05_stored_procedure` — procedure with parameters, `THROW` validation, `#temp` table, delete + insert of a day, `TRY/CATCH` error log, `@@ROWCOUNT` ⇒ SQL script (`BEGIN ... END`) run as a SQL file task: parameter markers, `DECLARE`, `IF ... SIGNAL`, temporary view, `INSERT INTO ... REPLACE WHERE`, `DECLARE EXIT HANDLER` that logs and `RESIGNAL`s. Workspace (GET DIAGNOSTICS, RESIGNAL, REPLACE WHERE). Header comment: the `CREATE PROCEDURE` option and its status.
  6. `06_dynamic_sql` — `sp_executesql` with a built table name and filter ⇒ `EXECUTE IMMEDIATE ... USING` with `IDENTIFIER()` for the object name (values never concatenated). Local.
  7. `07_loop_over_tables` — cursor / `WHILE` loop over a table list ⇒ `FOR ... AS <query> DO ... END FOR` with `EXECUTE IMMEDIATE ... INTO`; a dynamic `SIGNAL USER_RAISED_EXCEPTION` names the empty tables. Local (SIGNAL through `sql_script.for_local_spark`).
  8. `08_identity_keys` — `IDENTITY(1,1)` dimension ⇒ deterministic hash keys (as s07 `utilities/keys.py`); `GENERATED ALWAYS AS IDENTITY` with its caveats in the header. Key query local, keys equal to `hash_key` of s07.
- [ ] Tests first (`test_synapse_examples.py`): per local example, register the T-SQL tables' sample rows as temporary views, run `databricks.sql` with `sql_script.run` (`USE CATALOG` skipped, `:schema` bound to a local schema), and assert the rows the Synapse side would return for the same data (written out in the test, with the T-SQL semantics that matter: `DATEDIFF` boundaries, `LEN` trailing spaces, `+` with NULL, `TOP WITH TIES`, empty `STRING_SPLIT` parts). Workspace examples (01 whole file, 04, 05) are listed in the test, parsed by the contract test and executed by the Phase 6 workspace suite: OSS Delta has neither `CLUSTER BY AUTO` nor SIGNAL, so the `delta` marker would not run them either. A test checks every example folder is in exactly one of the two lists → FAIL → implement → PASS.

### Task 4: Lakebridge templates and migration contract tests
**Files:** Create `migration/lakebridge/{README.md,transpile/config.yml,reconcile/*}`, `migration/README.md`, `migration/adf/README.md`, `tests/contract/test_migration_assets.py`.
- [ ] Contract tests first: every `synapse.sql` (and `inventory.sql`) parses with sqlfluff `tsql`, every `databricks.sql` with `databricks`; every inventory CSV template has a header, unique columns and parses; `inventory.sql`'s output aliases equal the `synapse_objects.csv` header; Lakebridge YAML/JSON templates parse and carry the documented keys (Verified facts); every repository path linked from `migration/**/*.md` and `docs/migration/*.md` exists → FAIL → write the assets → PASS.

### Task 5: Reconciliation job and wave schema
**Files:** Create `src/config/schemas/reconciliation_wave.schema.json`, `migration/reconciliation/config/waves/wave_01_sales.yml`, `migration/reconciliation/src/reconcile_wave.py`, `migration/reconciliation/src/sql/v_reconciliation_latest.sql`, `tests/unit/test_reconcile_wave.py`.
**Interfaces (produced):**
- Wave YAML: `wave`, `description`, `tables[]` with `name`, `source` (`<schema>.<table>` in the source catalog), `target` (`<schema>.<table>` in the target catalog), optional `filter` (SQL predicate on target column names, applied to both sides), `column_mapping` (source → target names), `casts` (target column → type, both sides), `keys`, `group_by`, `measures`, `tolerance` (absolute, measures only), `columns`, `checks` ⊆ {counts, aggregates, column_hashes, rows} (default counts, aggregates when `group_by` or `measures` are given, column_hashes).
- `TableSpec` (frozen dataclass of the fields above); `wave_from_dict(document) -> Wave`, `load_wave(path) -> Wave(name, description, tables: tuple[TableSpec, ...])` (the JSON schema's rules validated in code, without jsonschema; duplicate table names rejected); `table_names(spec, source_catalog, target_catalog) -> (source, target)`.
- `prepare(df, spec, side: Literal["source","target"]) -> DataFrame` (rename via `column_mapping` on the source side, casts, filter).
- `reconcile_table(spec, read: Callable[[str], DataFrame], source_catalog, target_catalog) -> list[ReconcileResult]` (cheapest check first; `rows` runs only when a cheaper check failed or it is the only check, restricted to the non-key columns `column_hashes` found different); `run_wave(wave, read, source_catalog, target_catalog, run_id, checked_at) -> list[dict]` (a table that cannot be read gets an `error` row, the others are still checked).
- `result_rows(run_id, wave, spec, names, results, checked_at) -> list[dict]` (`RESULT_COLUMNS`: `run_id, wave, table_name, source, target, check_name, passed, matched, only_in_source, only_in_target, mismatched, sample` (JSON text, sides named source/target), `checked_at`; `check` is an SQL keyword, the library's left/right become source/target).
- `results_table_of(args) -> str` (`<catalog>.<schema>.reconciliation_results`: the platform catalog `<env>_platform` and its `reconciliation` schema, a personal schema in dev); `ensure_results_table(spark, table)` (`CREATE TABLE IF NOT EXISTS ... CLUSTER BY AUTO`); `write_results(spark, rows, table, run_id, wave)` (one MERGE through a temp view: a retried run replaces its own rows, `WHEN NOT MATCHED BY SOURCE AND t.run_id = :run_id AND t.wave = :wave THEN DELETE`); `run(spark, args, read=None, checked_at=None)` raises after writing when any table failed (the job run shows the failure; results stay for the report); `main(argv)`.
- `v_reconciliation_latest`: the checks of the latest run per (wave, table) plus `table_passed` (latest per check would keep an old failed `rows` result after the table reconciled).
- [ ] Tests first: wave loading (valid example, unknown check, duplicate name, keys required for `rows`); `prepare` renames/casts/filters; `reconcile_table` with in-memory reads: all checks pass on equal data; a changed measure fails `aggregates` and `column_hashes` and triggers `rows` on that column only; a missing row fails `counts`; result rows shape and JSON sample; `write_results` SQL via `RecordingSession`; the view query over sample result rows returns the latest run only → FAIL → implement → PASS.

### Task 6: Reconciliation bundle and bundle tests
**Files:** Create `migration/reconciliation/{databricks.yml,README.md,resources/wave_01_sales.job.yml,src/reconciliation_report.py}`; modify `tests/bundles/bundle_support.py` (`COPIED` += `migration`, `bundle_dirs` scans `bundles/` and `migration/`), `tests/bundles/test_bundles.py` (expected bundle list).
- [ ] Bundle `reconciliation`: shared includes, `engine: direct`, CLI pin, artifact `dataplatform` (`uv build --wheel --clear --out-dir dist`, path `../../src/dataplatform`), one serverless job per wave file, `resources/<wave>.job.yml` with key `reconciliation_<wave>` and a daily schedule (presets pause it in dev/test): task `reconcile` (spark_python_task with the wheel; parameters `--catalog=${var.catalog}` (domain `platform`), `--schema=${var.reconciliation_schema}`, `--source-catalog`, `--target-catalog`, `--wave-file`, `--run-id`), task `report_view` (SQL file task creating `v_reconciliation_latest`, `run_if: ALL_DONE`), personal dev schema `reconciliation` in dev (as `platform-observability`), variables `reconciliation_schema`, `source_catalog` (default `${bundle.target}_synapse_dw`); `--target-catalog=${bundle.target}_<domain>` per wave job. Report notebook: `table_status(latest)`, `differences(latest)` (unit-tested), widgets and `display` under `if __name__ == "__main__"`.
- [ ] Bundle tests: validates `--strict` for dev/test/prod, conforms, dev plan writes only personal schemas (`--schema`), the job's parameters parse with `reconcile_wave.parse_args`, one job per wave file; `test_sql_tasks` and `test_artifacts` also scan `migration/*` bundles. The commented `foreign_catalogs` examples of test/prod grant the run SP.

### Task 7: Guides and templates
**Files:** Create `docs/migration/{adf-mapping,synapse-mapping,phased-approach,reconciliation}.md`, `migration/cutover/{checklist,runbook-template}.md`, `migration/reconciliation/README.md` (if not complete in Task 6); modify `PROGRESS.md`.
- [ ] ADF guide: every key of `ACTIVITY_TARGETS` appears in its table (contract test), plus triggers, parameters, linked services, integration runtimes, monitoring, CI/CD; each row links its example.
- [ ] Synapse guide: constructs and data types (pitfalls: case-insensitive collation, `TINYINT` sign, `concat` with NULL, `DATEDIFF` boundaries, `LEN`, time zones), each linked to its example.
- [ ] Phased approach: assess (Lakebridge Analyzer + inventories) → convert (Lakebridge transpile; Switch experimental, opt-in) → land data → Federation read-through → parallel run → reconcile → switch Power BI → decommission; hybrid phase (ADF Databricks Job activity) with retirement criteria.
- [ ] Reconciliation guide: wave file, job run, report, cost notes (which checks push down to Synapse), Lakebridge Reconcile for the sources it supports.

### Task 8: Gates, review, finish
- [ ] `uv run ruff check . && uv run ruff format --check .`; `uv run sqlfluff lint src bundles migration`; `uv run pytest tests/unit tests/contract tests/data_quality -q`; bundle tests with CLI 1.30; Terraform gates unchanged.
- [ ] Independent code review (requesting-code-review), fix findings (receiving-code-review), PROGRESS.md (Phase 5 rows, decisions), ask the user before committing, Phase 5 summary.

## Verification commands

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run sqlfluff lint src bundles migration
uv run pytest tests/unit tests/contract tests/data_quality -q
DATABRICKS_CLI=<cli ≥ 1.30> uv run pytest tests/bundles -q
```

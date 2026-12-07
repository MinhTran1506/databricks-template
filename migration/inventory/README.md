# Migration inventory

Five CSV templates, one row per object. Copy them into the migration team's workspace (a shared
drive, a SharePoint list or a Delta table) and keep them up to date: they decide the waves, and the
`status` column is the progress report. Scripts fill the first columns; the last ones (`wave`,
`owner`, `status`, `notes` and the target columns) are for people.

| File | One row per | Filled by |
|---|---|---|
| [adf_pipelines.csv](adf_pipelines.csv) | ADF pipeline | [`adf_inventory.py`](../adf/scripts/adf_inventory.py) from the factory's Git folder or ARM export |
| [synapse_objects.csv](synapse_objects.csv) | Synapse table, view, procedure, function, external table | [`inventory.sql`](../synapse/scripts/inventory.sql) on the dedicated SQL pool |
| [sources.csv](sources.csv) | source system | the platform team, from the ADF linked services and interviews |
| [powerbi_datasets.csv](powerbi_datasets.csv) | Power BI semantic model | the BI team (Power BI admin portal, scanner API) |
| [waves.csv](waves.csv) | migration wave | the migration lead; the plan of each wave is a copy of [wave-plan.md](wave-plan.md) |

`status` takes the same values everywhere: `not started`, `converting`, `parallel run`,
`reconciled`, `cut over`, `decommissioned` (or `out of scope`, with the reason in `notes`).

## adf_pipelines.csv

| Column | Meaning |
|---|---|
| `pipeline`, `folder` | pipeline name and its ADF folder |
| `activities`, `activity_types`, `max_depth` | number of activities (also those inside ForEach, If Condition, Switch, Until), their types, the deepest nesting (1 = no nesting) |
| `parameters` | pipeline parameters: they become job parameters |
| `datasets`, `linked_services`, `integration_runtimes` | what the pipeline reads and writes, and through which runtime (`ir_*` self-hosted: an on-premises source) |
| `triggers`, `schedule` | triggers starting the pipeline, or `called by <pipeline>` when another pipeline runs it |
| `uses_data_flow` | `yes` when it runs a mapping data flow (rewrite as a pipeline) |
| `complexity` | `simple`, `medium`, `complex` (rule in the script's `_complexity` docstring) |
| `suggested_target` | the Databricks equivalent (see [docs/migration/adf-mapping.md](../../docs/migration/adf-mapping.md)) |

## synapse_objects.csv

| Column | Meaning |
|---|---|
| `object_type` | `table`, `external table`, `view`, `materialized view`, `procedure`, `function` |
| `schema_name`, `object_name` | the object |
| `distribution`, `distribution_column`, `index_type` | tables: `HASH` / `ROUND_ROBIN` / `REPLICATE`, the hash column, `CLUSTERED COLUMNSTORE` / `HEAP` / `CLUSTERED` (none of them carry over: Delta tables use `CLUSTER BY AUTO`) |
| `row_count`, `size_mb` | tables: rows and reserved space, to size the copy and the reconciliation |
| `definition_lines` | views, procedures, functions: lines of code, a first measure of conversion effort |
| `target_object` | the Unity Catalog object it becomes (`<catalog>.<schema>.<name>`) |
| `conversion` | how: `Lakebridge transpile`, `manual`, `pipeline` (rewritten as Lakeflow), `retire` |

## sources.csv

| Column | Meaning |
|---|---|
| `source_system`, `technology`, `version` | e.g. `erp`, `SQL Server`, `2019` |
| `location`, `connectivity` | `on-premises` / `azure` / `saas`; `ExpressRoute`, `VPN`, `private endpoint`, `public` |
| `objects`, `volume_gb`, `daily_change_gb` | tables or entities used, total size, daily change |
| `change_capture` | `CDC`, `change tracking`, `watermark column`, `full extract`, `files` |
| `current_tool` | how it is loaded today (ADF copy over a self-hosted IR, file drop...) |
| `target_pattern` | `Lakeflow Connect`, `Lakehouse Federation`, `Auto Loader`, `JDBC watermark`, `REST data source` (decision guide in the reference patterns, `src/pipelines/s0*/README.md`) |
| `uc_connection` | Unity Catalog connection name (Terraform layer 30 `connections`) |

## powerbi_datasets.csv

| Column | Meaning |
|---|---|
| `workspace`, `dataset`, `reports` | the semantic model, where it lives and the reports on it |
| `storage_mode` | `Import`, `DirectQuery`, `Composite` |
| `source_objects` | the Synapse objects it reads today |
| `refresh_schedule`, `size_mb`, `gateway` | as configured today |
| `target_objects`, `warehouse` | the gold tables or metric views it reads after the switch, and the SQL warehouse (HTTP path) |

## waves.csv

| Column | Meaning |
|---|---|
| `wave`, `domain`, `scope` | e.g. `wave_01_sales`, `sales`, "orders and invoices, daily sales reporting" |
| `objects`, `depends_on` | number of objects; waves that must cut over first |
| `start`, `parallel_run_start`, `cutover_date`, `decommission_date` | the wave's milestones |

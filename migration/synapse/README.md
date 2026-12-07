# Synapse dedicated SQL pool → Databricks SQL

Tools and worked examples for moving a Synapse dedicated SQL pool (tables, views, procedures,
functions) to Unity Catalog tables and Databricks SQL. The construct-by-construct reference, data
types and pitfalls are in [docs/migration/synapse-mapping.md](../../docs/migration/synapse-mapping.md);
the order of the work is in [docs/migration/phased-approach.md](../../docs/migration/phased-approach.md).

## 1. Inventory the pool

[scripts/inventory.sql](scripts/inventory.sql) is one read-only query over the catalog views and
DMVs. It returns one row per table, external table, view, materialized view, procedure and function
in the columns of [inventory/synapse_objects.csv](../inventory/synapse_objects.csv): distribution,
hash columns, index type, rows, size, and lines of code. Run it with a Microsoft Entra ID sign-in
(the command is in the file's header) and save the result as `synapse_objects.csv`; the columns are
described in [inventory/README.md](../inventory/README.md).

Sort by `definition_lines` and `row_count` to size the work: large tables decide the copy and the
reconciliation cost, long procedures the conversion effort.

## 2. Convert with Lakebridge, review with the examples

1. **Analyze** the exported code with Lakebridge Analyzer and **transpile** it (dialect `synapse`):
   commands and configuration in [lakebridge/README.md](../lakebridge/README.md).
2. **Review** every converted object against the examples below: they show the constructs a
   word-for-word conversion gets wrong (NULL handling, case-insensitive comparisons, DATEDIFF,
   integer division, distributions, temp tables, error handling).
3. **Restructure** where Databricks has a better construct: a procedure that loads a table usually
   becomes a SQL file task (examples 05, 07) or a pipeline, not a procedure.
4. **Parameterize**: no catalog or schema in the code; every file starts with
   `USE CATALOG IDENTIFIER(:catalog); USE SCHEMA IDENTIFIER(:schema);` and the job passes both.

## 3. Land the data and reconcile

During the transition Synapse stays readable from Databricks through Lakehouse Federation: the
Unity Catalog connection and the read-only foreign catalog `<env>_synapse_dw` (Terraform layer 30,
`connections` and `foreign_catalogs`). History is copied once with `CREATE TABLE ... AS SELECT`
from the foreign catalog (or extracted again from the source system); then the new loads run in
parallel with Synapse and the [reconciliation job](../reconciliation/README.md) compares both sides.

Federation pushes filters, projections, aggregates and limits down to Synapse, not joins or
window functions: copy table by table, and filter large tables by date range.

## Examples

Each folder holds `synapse.sql` (the T-SQL as the pool runs it) and `databricks.sql` (the converted
script, ready for a SQL file task with parameters `catalog` and `schema`). The header of each
`databricks.sql` lists what changes and why.

| Example | Synapse | Databricks | Verified |
|---|---|---|---|
| [01_ctas_distribution](examples/01_ctas_distribution) | CTAS with `DISTRIBUTION = HASH`, columnstore, `RENAME OBJECT` swap, `CREATE STATISTICS` | `CREATE OR REPLACE TABLE ... CLUSTER BY AUTO AS SELECT` | query on local Spark; file in the workspace suite |
| [02_scalar_functions](examples/02_scalar_functions) | `ISNULL`, `LEN`, `+` and `CONCAT`, `CONVERT(..., 112)`, `FORMAT`, `EOMONTH`, `DATEADD`, `DATEDIFF`, `IIF`, integer `/`, `CHARINDEX`, `TRY_CONVERT`, case-insensitive `=` | `coalesce`, `length(rtrim())`, `\|\|` and `concat_ws`, `date_format`, `last_day`, `date_add`, `datediff` on month starts, `if`, `DIV`, `instr`, `try_cast` (blank → 0), `COLLATE UNICODE_CI_RTRIM` | local Spark, against the T-SQL results |
| [03_top_apply_string_agg](examples/03_top_apply_string_agg) | `TOP (n) WITH TIES`, `CROSS APPLY (TOP 1)`, `OUTER APPLY STRING_SPLIT`, `STRING_AGG ... WITHIN GROUP` | `QUALIFY rank()`, join + `QUALIFY row_number()`, `LATERAL VIEW OUTER explode(split())`, `string_agg(DISTINCT ...)` | local Spark |
| [04_upsert_merge](examples/04_upsert_merge) | `UPDATE ... FROM` + `INSERT ... WHERE NOT EXISTS` + `DELETE` in a transaction | one `MERGE` with `WHEN NOT MATCHED BY SOURCE THEN DELETE`, empty-extract guard | workspace suite (Delta) |
| [05_stored_procedure](examples/05_stored_procedure) | procedure: `THROW`, `#temp` CTAS, delete + insert of a day, `TRY/CATCH` log | SQL script: parameter marker, `SIGNAL`, `INSERT ... REPLACE WHERE`, exit handler with `GET DIAGNOSTICS` + `RESIGNAL`; `CREATE PROCEDURE` alternative | workspace suite (Delta, scripting) |
| [06_dynamic_sql](examples/06_dynamic_sql) | `sp_executesql` with `QUOTENAME`d names and an optional filter | one static query: `IDENTIFIER(:table_name)`, `(:channel = '' OR ...)` | local Spark |
| [07_loop_over_tables](examples/07_loop_over_tables) | `WHILE` over a numbered temp table, `sp_executesql ... OUTPUT`, `THROW` with a built message | `FOR` loop, `EXECUTE IMMEDIATE ... INTO`, `SIGNAL USER_RAISED_EXCEPTION SET MESSAGE_ARGUMENTS` | local Spark |
| [08_identity_keys](examples/08_identity_keys) | `IDENTITY(1, 1)` key, append-only dimension, fact lookups | `xxhash64` key of the business key (the gold layer rule), Unknown member `-1`; identity column as the alternative | query on local Spark (keys equal the s07 pipeline's); file in the workspace suite |

How they are tested: [tests/unit/test_synapse_examples.py](../../tests/unit/test_synapse_examples.py)
registers sample Synapse tables as temporary views, runs each `databricks.sql` as a SQL file task
would, and compares the rows with what the T-SQL returns for the same data. The contract test
[tests/contract/test_migration_assets.py](../../tests/contract/test_migration_assets.py) parses
every `synapse.sql` with the sqlfluff `tsql` dialect and every `databricks.sql` with `databricks`.
Files that need Delta or scripting statements local Spark lacks run in the workspace integration
suite.

# Synapse dedicated SQL pool → Databricks SQL

Most T-SQL carries over with small changes. The expensive mistakes are the ones that still run
and return different results: collation, string padding, `DATEDIFF`, NULL concatenation, integer
division and type ranges. Each pattern below has a tested example in
[migration/synapse/examples](../../migration/synapse/README.md): the T-SQL in `synapse.sql`, its
Databricks version in `databricks.sql`, and a test that runs the Databricks side on sample data
and checks the rows T-SQL returns.

Lakebridge transpile ([migration/lakebridge](../../migration/lakebridge/README.md)) does the first
pass of the conversion; review its output against these examples.

## Statements and procedural code

| T-SQL | Databricks SQL | Notes | Example |
|---|---|---|---|
| `CREATE TABLE AS SELECT ... WITH (DISTRIBUTION = HASH(...), CLUSTERED COLUMNSTORE INDEX)`, `RENAME OBJECT` swap | `CREATE OR REPLACE TABLE ... CLUSTER BY AUTO AS SELECT` | One atomic statement; the old version stays in the table history (time travel, `RESTORE`). | [01_ctas_distribution](../../migration/synapse/examples/01_ctas_distribution/databricks.sql) |
| Distribution, indexes, partitions, `CREATE` / `UPDATE STATISTICS` | `CLUSTER BY AUTO`, predictive optimization | Predictive optimization runs `OPTIMIZE`, `VACUUM` and `ANALYZE` on Unity Catalog managed tables. | [01_ctas_distribution](../../migration/synapse/examples/01_ctas_distribution/databricks.sql) |
| `TOP (n) WITH TIES` | `QUALIFY rank() OVER (ORDER BY ...) <= n` | `TOP (n)` without ties: `LIMIT n` or `QUALIFY row_number()`. | [03_top_apply_string_agg](../../migration/synapse/examples/03_top_apply_string_agg/databricks.sql) |
| `CROSS APPLY (SELECT TOP 1 ... ORDER BY ...)` | join + `QUALIFY row_number() OVER (PARTITION BY ... ORDER BY ...) = 1` | | [03_top_apply_string_agg](../../migration/synapse/examples/03_top_apply_string_agg/databricks.sql) |
| `OUTER APPLY STRING_SPLIT(...)` | `LATERAL VIEW OUTER explode(split(...))` | `split` takes a regular expression: escape `.`, `|` and other metacharacters. | [03_top_apply_string_agg](../../migration/synapse/examples/03_top_apply_string_agg/databricks.sql) |
| `STRING_AGG(x, ',') WITHIN GROUP (ORDER BY ...)` | `string_agg(x, ',') WITHIN GROUP (ORDER BY ...)` | DBR 16.4+ and Databricks SQL; `DISTINCT` is allowed. | [03_top_apply_string_agg](../../migration/synapse/examples/03_top_apply_string_agg/databricks.sql) |
| `UPDATE ... FROM` + `INSERT ... WHERE NOT EXISTS` + `DELETE` in a transaction | one `MERGE INTO ... WHEN MATCHED ... WHEN NOT MATCHED ... WHEN NOT MATCHED BY SOURCE THEN DELETE` | One atomic commit; `IS DISTINCT FROM` skips unchanged rows. | [04_upsert_merge](../../migration/synapse/examples/04_upsert_merge/databricks.sql) |
| Stored procedure: parameters, `THROW`, `TRY` / `CATCH`, `#temp`, `@@ROWCOUNT` | SQL script (`BEGIN ... END`) in a SQL file task: parameter markers, `SIGNAL`, `DECLARE EXIT HANDLER` + `RESIGNAL`, `INSERT INTO ... REPLACE WHERE` | Scripting: DBR 16.3+ and Databricks SQL. [STATUS UNCONFIRMED] compound statements in a SQL file task, checked by the workspace suite. Alternative: `CREATE PROCEDURE` (DBR 17.0+, Unity Catalog) + `CALL`. | [05_stored_procedure](../../migration/synapse/examples/05_stored_procedure/databricks.sql) |
| `#temp` tables | temporary views, CTEs, or `CREATE TEMP TABLE` (DBR 18.1+ and Databricks SQL) | Often not needed: `REPLACE WHERE` and `MERGE` replace the staging step. | [05_stored_procedure](../../migration/synapse/examples/05_stored_procedure/databricks.sql) |
| `BEGIN TRAN` ... `COMMIT` | one statement per change (each commit is atomic) | Design the load so one statement does the change (`MERGE`, `REPLACE WHERE`). [PREVIEW] `BEGIN ATOMIC` blocks (Public Preview). | [04_upsert_merge](../../migration/synapse/examples/04_upsert_merge/databricks.sql) |
| `sp_executesql` with a built table name or filter | `IDENTIFIER(:name)` and parameter markers in a static statement; `EXECUTE IMMEDIATE ... USING` when the statement itself varies | Values are bound, never concatenated into the SQL. | [06_dynamic_sql](../../migration/synapse/examples/06_dynamic_sql/databricks.sql) |
| Cursor or `WHILE` over a list, `sp_executesql ... OUTPUT` | `FOR row AS (query) DO ... END FOR`, `EXECUTE IMMEDIATE ... INTO` | Cursors and `CONTINUE` handlers: DBR 18.1+. | [07_loop_over_tables](../../migration/synapse/examples/07_loop_over_tables/databricks.sql) |
| `THROW` with a built message | `SIGNAL USER_RAISED_EXCEPTION SET MESSAGE_ARGUMENTS = map` (key `errorMessage`) | `SET MESSAGE_TEXT` takes only a literal. | [07_loop_over_tables](../../migration/synapse/examples/07_loop_over_tables/databricks.sql) |
| `IDENTITY(1, 1)` surrogate keys | `xxhash64` of the business key, `-1` for the Unknown member; the dimension load stays append-only (`MERGE ... WHEN NOT MATCHED THEN INSERT`) | Same key in every environment and after a rebuild. Facts still `LEFT JOIN` and `coalesce(key, -1)`, unless the dimension has a row for every key facts carry (s07 adds inferred members); hash one type everywhere (INT and BIGINT hash differently). Alternative: `GENERATED ALWAYS AS IDENTITY` (BIGINT, not contiguous, not in CTAS, no concurrent writes). | [08_identity_keys](../../migration/synapse/examples/08_identity_keys/databricks.sql) |
| Views | `CREATE OR REPLACE VIEW` | Parameterize the catalog and schema (`USE CATALOG IDENTIFIER(:catalog)`). | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql) |
| Materialized views | materialized views in a pipeline, or `CREATE MATERIALIZED VIEW` on Databricks SQL | Refreshed incrementally where possible. | [s07 gold](../../src/pipelines/s07_gold/README.md) |
| External tables, PolyBase, `COPY INTO` from ADLS | Unity Catalog external locations and volumes, Auto Loader | | [s01](../../bundles/reference/resources/s01_files.pipeline.yml) |
| Scalar and table-valued functions | SQL functions (`CREATE FUNCTION ... RETURN`, `RETURNS TABLE`) | | — |
| Row-level security, dynamic data masking | row filters and column masks | Unity Catalog, with grants from Terraform. | — |
| Workload management (resource classes, workload groups) | SQL warehouses per workload, serverless | Size and scale each warehouse for its users; jobs run on their own compute. | — |
| `[name]` identifiers, `database.schema.table` | `` `name` ``, `catalog.schema.table` | | — |

## Functions and semantics

| T-SQL | Databricks SQL | Pitfall | Example |
|---|---|---|---|
| Case-insensitive comparison (default collation `..._CI_AS`) | `COLLATE UNICODE_CI_RTRIM` on the comparison or the column (case-insensitive, accent-sensitive, trailing spaces ignored, as `_CI_AS`); `UTF8_LCASE` where values carry no trailing spaces; `DEFAULT COLLATION` per schema (DBR 17.1+) | The default `UTF8_BINARY` is case-sensitive and counts trailing spaces: `'Online' = 'online'` and `'online ' = 'online'` are false, so joins and filters lose rows silently. `UTF8_LCASE` is faster (no ICU) but `'online ' = 'online'` stays false. Give `DISTINCT`, `ORDER BY` and `string_agg` the collation too. Collations: DBR 16.1+, `RTRIM` 16.2+, Delta columns 16.4+. | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql), [06_dynamic_sql](../../migration/synapse/examples/06_dynamic_sql/databricks.sql) |
| `LEN(x)` | `length(rtrim(x))` | `LEN` ignores trailing spaces; `length` counts them. Trailing spaces also matter in `=`: T-SQL pads, Databricks does not, so trim `CHAR` columns when loading. | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql) |
| `a + b` on strings | `a || b` | NULL if either side is NULL in both. | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql) |
| `CONCAT(a, b)` | `concat_ws('', a, b)` | T-SQL `CONCAT` treats NULL as empty; Databricks `concat` returns NULL, `concat_ws` skips NULLs. | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql) |
| `DATEDIFF(month, a, b)`, `DATEDIFF(week, a, b)` | `datediff(MONTH, trunc(a, 'MM'), trunc(b, 'MM'))` (also `YEAR`, `QUARTER`); weeks: `datediff(WEEK, date_sub(a, dayofweek(a) - 1), date_sub(b, dayofweek(b) - 1))`; days and hours of timestamps: `date_trunc` first | T-SQL counts boundaries crossed (Jan 31 → Feb 1 is 1 month); Databricks counts whole elapsed units (0). Truncate to the unit first, except weeks: T-SQL weeks start on Sunday whatever `DATEFIRST` says, `trunc(d, 'WEEK')` goes back to Monday (Saturday → Sunday would count 0, not 1). | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql) |
| `int / int` | `a DIV b` | T-SQL truncates; Databricks `/` returns a fractional result (`DIV` a BIGINT). | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql) |
| `AVG(int_column)` | `cast(avg(x) AS BIGINT)` where reports used the truncated value | T-SQL returns an integer, truncated (3 and 4 average 3); Databricks a DOUBLE (3.5). Usually the new value is the better one: decide, and note it in the wave plan. | — |
| `SUBSTRING(s, start, n)` | `substring(s, start, n)` for `start` ≥ 1; `start` 0 or negative: `substring(s, 1, n + start - 1)` | T-SQL counts the positions before 1 into the length (`SUBSTRING('abc', 0, 2)` is `'a'`); Databricks starts at 1 (`'ab'`). | — |
| `ISNULL`, `IIF`, `CHARINDEX`, `EOMONTH`, `DATEADD` | `coalesce`, `if`, `instr`, `last_day`, `date_add` / `dateadd` | `instr` is case-sensitive unless the argument has a case-insensitive collation. `ISNULL` returns the first argument's type (a longer fallback is cut), `coalesce` does not. `date_add(d, n)` keeps a DATE; `dateadd(DAY, n, d)` returns a TIMESTAMP. | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql) |
| `CONVERT(varchar, d, 112)`, `FORMAT(d, 'yyyy-MM')` | `date_format(d, 'yyyyMMdd')`, `date_format(d, 'yyyy-MM')` | Pattern letters follow Spark's datetime patterns, not .NET's. | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql) |
| `TRY_CONVERT`, `TRY_CAST` | `try_cast`; `if(trim(s) = '', 0, try_cast(s AS INT))` for numbers from text | T-SQL converts `''` and blanks to 0, `try_cast` to NULL. | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql) |
| `GETDATE()`, `SYSDATETIME()` | `current_timestamp()` | Both are UTC on these platforms; convert for local business dates with `from_utc_timestamp(ts, '<zone>')`. | [02_scalar_functions](../../migration/synapse/examples/02_scalar_functions/databricks.sql) |
| `ERROR_MESSAGE()` in `CATCH` | `GET DIAGNOSTICS CONDITION 1 v = MESSAGE_TEXT` in an exit handler | | [05_stored_procedure](../../migration/synapse/examples/05_stored_procedure/databricks.sql) |

## Data types

| Synapse | Databricks | Notes |
|---|---|---|
| `tinyint` | `SMALLINT` | Databricks `TINYINT` is signed (−128 to 127); T-SQL `tinyint` is 0 to 255. Lakehouse Federation reads it as `TINYINT` (ByteType), so values above 127 do not survive: read such tables through a Synapse view that casts the column (`CAST(col AS smallint)`), in the history copy and in the wave file. |
| `smallint`, `int`, `bigint` | `SMALLINT`, `INT`, `BIGINT` | |
| `bit` | `BOOLEAN` | |
| `decimal(p, s)`, `numeric(p, s)` | `DECIMAL(p, s)` | Both allow precision 38. |
| `money`, `smallmoney` | `DECIMAL(19, 4)`, `DECIMAL(10, 4)` | |
| `float`, `real` | `DOUBLE`, `FLOAT` | Sums of floating-point values depend on the order of addition: reconcile them with a tolerance. |
| `char(n)`, `varchar(n)`, `nchar(n)`, `nvarchar(n)`, `(max)` | `STRING` | Lengths are not enforced; add a `CHECK` constraint or a pipeline expectation where a length matters. `char(n)` values arrive padded with spaces. |
| `date` | `DATE` | |
| `datetime`, `datetime2`, `smalldatetime` | `TIMESTAMP` | `TIMESTAMP` is an instant (shown in the session time zone, UTC on serverless by default); [PREVIEW] `TIMESTAMP_NTZ` keeps wall-clock values (Public Preview). `datetime2(7)` has 100 ns precision, Databricks microseconds. |
| `datetimeoffset` | `TIMESTAMP` | The instant is kept, the offset is not: keep it in a separate column if reports need it. Lakehouse Federation does not list the type: read it through a Synapse view that converts it (`CAST(SWITCHOFFSET(col, '+00:00') AS datetime2)` for the UTC instant, `DATEPART(TZOFFSET, col)` for the offset). |
| `time` | `STRING` (`HH:mm:ss`) or seconds as `INT` | Lakehouse Federation reads it as a `TIMESTAMP` (with a date part): convert it in the load or in a Synapse view. [BETA] The `TIME` type exists from Databricks Runtime 18 LTS and on Databricks SQL; keep `STRING` or `INT` until it is generally available. |
| `uniqueidentifier` | `STRING` | |
| `binary`, `varbinary` | `BINARY` | |

Through Lakehouse Federation (`TYPE sqldw`), filters, projections, aggregates, `LIMIT` and sorts
with a limit are pushed down to Synapse; joins and window functions are not, so a federated join
reads both tables. Read the tables you need, then join on Databricks. `CAST` and string functions
are pushed down in filters only: an aggregate over a cast column is computed in Databricks.

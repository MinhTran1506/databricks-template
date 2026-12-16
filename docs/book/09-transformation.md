# Chapter 9: Transformation

## What you'll learn

- How a silver table is built from bronze in three steps: conform, validate, keep one row per key
  (scenario s06).
- How `AUTO CDC` applies change feeds and snapshots as SCD type 1 and type 2 (scenario s05), and
  when an idempotent `MERGE` in a job is the right tool instead.
- How the gold star schema is built from materialized views: hash keys, versioned dimensions,
  inferred members, aggregates (scenario s07).
- How metric views, dbt and Power BI sit on top of gold, and which parts of that path the
  repository builds.

[Chapter 8](08-ingestion.md) ended with bronze: data as received, sometimes with duplicates. This chapter turns it into
silver (one trustworthy row per business key) and gold (models for reporting). The decisions behind
it are in the [change data guide](../decisions/change-data.md), the
[dataset types guide](../decisions/dataset-types.md) and the
[orchestration guide](../decisions/orchestration.md).

```mermaid
flowchart LR
  subgraph bronze["bronze"]
    b1[("s01_order_lines_csv")]
    b5[("s05_outlet_changes,<br/>s05_customer_changes,<br/>product exports")]
  end
  subgraph silver["silver (streaming tables)"]
    s6[("s06_order_lines<br/>AUTO CDC SCD 1")]
    q6[("s06_order_lines_quarantine")]
    s5[("s05_outlets_history<br/>s05_products_history<br/>AUTO CDC SCD 2")]
  end
  subgraph gold["gold (materialized views)"]
    dd[("dim_date")]
    do[("dim_outlet")]
    dp[("dim_product")]
    f[("fact_order_lines")]
    agg[("agg_sales_daily")]
  end
  mv["sales_metrics<br/>(metric view)"]
  b1 --> s6
  b1 --> q6
  b5 --> s5
  s5 --> do
  s5 --> dp
  s6 --> do
  s6 --> dp
  s6 --> f
  do --> f
  dp --> f
  f --> agg
  do --> agg
  dp --> agg
  f --> mv
  do --> mv
  dp --> mv
  dd --> mv
```

## Silver: conform, validate, deduplicate (s06)

Every silver table follows the same three steps, and scenario s06
(`src/pipelines/s06_silver`) shows them on the order lines that s01 loaded:

1. **Conform**: a temporary view, `s06_order_lines_typed`, renames columns to snake_case, casts
   them to explicit types and trims and standardizes values (`utilities/cleansing.py`).
2. **Validate**: the rule set `src/config/quality/orders.yml` becomes the table's expectations,
   and the rows it rejects go to a quarantine table with the names of the rules they broke
   ([Chapter 10](10-quality-backfill-reconciliation.md)).
3. **Deduplicate**: `AUTO CDC` keeps the latest version of each order line.

```python
ORDERS = load_rule_set(f"{setting(spark, 'config_root').rstrip('/')}/quality/orders.yml")

dp.create_streaming_table(
    name="s06_order_lines",
    cluster_by_auto=True,
    table_properties={"delta.enableRowTracking": "true"},
    **streaming_table_expectations(ORDERS),
)
dp.create_auto_cdc_flow(
    name="s06_order_lines_cdc",
    target="s06_order_lines",
    source="s06_order_lines_typed",
    keys=["order_id", "line_number"],
    sequence_by=F.struct("modified_at", "_source_file_modified_at"),
    except_column_list=["_rescued_data"],
    stored_as_scd_type=1,
)
```

- `create_streaming_table` declares the target with its expectations; the flow fills it.
- **`AUTO CDC`** (the API formerly called `APPLY CHANGES`) applies rows from a source to a target
  by key: `keys` identify the business entity, and `sequence_by` decides which version is newer.
  Here the order line's `modified_at` decides, and the landing file's time breaks ties. A
  correction sent in a later file therefore *replaces* the earlier row; a plain streaming table
  would append it as a second row.
- `stored_as_scd_type=1` keeps only the latest values (SCD stands for *slowly changing
  dimension*; type 1 overwrites, type 2 keeps history).
- `except_column_list` leaves Auto Loader's `_rescued_data` in bronze and in the quarantine, where
  someone diagnosing a bad file looks for it.
- **Row tracking** (`delta.enableRowTracking`) lets the gold materialized views built on this table
  refresh incrementally instead of recomputing everything.

**Avoid a streaming table** for aggregates and joins over whole tables: those are materialized views
(gold). And when the cleansing is generic, the metadata-driven pipeline (s08, [Chapter 8](08-ingestion.md)) generates
this same shape from YAML.

## Change data: AUTO CDC, type 1 and type 2 (s05)

Sources tell you what changed in three ways, and scenario s05 (`src/pipelines/s05_cdc_scd`) applies
each with `AUTO CDC`:

| The source sends | Example | Target |
|---|---|---|
| a change feed with an operation per row (insert, update, delete) | customers, `customers_scd.py` (Python) | `s05_customers_current` (SCD 1) and `s05_customers_history` (SCD 2) |
| the same, applied in SQL | outlets, `outlets_scd.sql` | `s05_outlets_history` (SCD 2) |
| a complete export every day | products, `products_snapshot.py` | `s05_products_history` (SCD 2, `AUTO CDC FROM SNAPSHOT`) |

The SQL version shows every clause:

```sql
CREATE TEMPORARY VIEW s05_outlet_cdc_feed
COMMENT 'Outlet changes AUTO CDC can apply: keyed and ordered.'
AS SELECT *
FROM STREAM ${bronze_schema}.s05_outlet_changes
WHERE outlet_id IS NOT NULL AND changed_at IS NOT NULL;

CREATE OR REFRESH STREAMING TABLE s05_outlets_history
CLUSTER BY AUTO
COMMENT 'Outlets (ship-to), every version per outlet_id (SCD type 2, __START_AT/__END_AT as timestamps).';

CREATE FLOW s05_outlets_history_cdc AS AUTO CDC INTO s05_outlets_history
FROM STREAM (s05_outlet_cdc_feed)
KEYS (outlet_id)
APPLY AS DELETE WHEN op = 'D'
SEQUENCE BY changed_at
COLUMNS * EXCEPT (op, _rescued_data)
STORED AS SCD TYPE 2
TRACK HISTORY ON * EXCEPT (
    changed_at, _ingested_at, _source_system, _source_file, _source_file_modified_at, _load_id, _record_hash
);
```

- The temporary view filters out rows without a key or a change time: `AUTO CDC` rejects NULL keys
  and sequence values, and it reads a table or view name, not a subquery. Bronze counts the skipped
  rows with its own expectations.
- `APPLY AS DELETE WHEN op = 'D'` closes the outlet's current version when the source deletes it.
- `SEQUENCE BY changed_at` applies changes in the order they happened, not the order they arrived.
  An update older than the version already applied is ignored (type 1) or slotted into history at
  its place (type 2).
- `STORED AS SCD TYPE 2` keeps every version, with the validity columns `__START_AT` and
  `__END_AT`.
- `TRACK HISTORY ON * EXCEPT (...)` opens a new version only when a **business** column changes. A
  reload of the same values with new audit columns updates the current version in place.

What a type 2 table looks like over time, for one outlet whose channel changes (an illustration,
not repository data):

```mermaid
gantt
  title One outlet in s05_outlets_history (illustration)
  dateFormat YYYY-MM-DD
  axisFormat %b %Y
  section Versions
  on_trade until the change : v1, 2026-01-10, 2026-03-15
  off_trade and current : v2, 2026-03-15, 2026-07-01
```

Queries read the current rows with `__END_AT IS NULL`, and the version valid at time `t` with
`__START_AT <= t AND (__END_AT > t OR __END_AT IS NULL)`. The validity columns have the type of
`sequence_by`: a timestamp for outlets, a struct for customers (queries read
`__START_AT.changed_at`), the export version for products.

!!! warning "Pitfall"
    `AUTO CDC` remembers deletes: it keeps a *tombstone* per deleted key (by default for two days,
    `pipelines.cdc.tombstoneGCThresholdInSeconds`), so a late update older than the delete does not
    bring the row back. A snapshot flow needs data before its first update: the snapshot function
    returns `None` when no export exists, and on the very first update that fails the flow. Land the
    first export (or run the seed job) first.

### When MERGE is the right tool

`AUTO CDC` targets can be written **only by their pipeline**. When the target is a table other jobs
also write, a table that must keep its name and history during the migration, or logic `AUTO CDC`
cannot express, a job applies the changes with `MERGE` instead. Scenario s05 b
(`src/jobs/merge_upsert.py`, job `reference_s05_merge`) reads the same customer change files with
Auto Loader and applies each micro-batch with the library's `merge_upsert`:

```python
merge_upsert(
    spark,
    changes_to_apply(batch),
    target,
    keys=["customer_id"],
    sequence_by="_change_order",
    delete_condition="s.op = 'D'",
    except_columns=["op", "_rescued_data"],
    create_target=True,
)
```

- `merge_upsert` first keeps **one row per key** (the newest), because `MERGE` rejects a source
  with two matches for one target row.
- Its `WHEN MATCHED` clauses carry a **sequence guard**: a target row is overwritten only by a
  strictly newer version. Applying the same batch twice, or an older batch after a newer one,
  changes nothing, so retries are safe.
- `_change_order` is `struct(changed_at, change_seq)`: one comparable value, so two changes with
  the same timestamp are ordered even when they arrive in different batches.
- `create_target=True` creates a missing target as an empty managed table with `CLUSTER BY AUTO`
  and the written columns, so no separate DDL can drift from the data.

| | `AUTO CDC` (pipeline) | `merge_upsert` (job) |
|---|---|---|
| owns the target | the pipeline, exclusively | anyone; other writers allowed |
| order and ties | `sequence_by`, any number of columns | one column (combine several into a struct) |
| deletes | tombstones protect against late updates | a hard delete leaves nothing to compare: a late older change re-inserts the key |
| history (SCD 2) | built in | not provided |
| code | declarative | a small, tested function |

The tombstone row is the important one: if out-of-order files can replay an older change after a
delete, soft-delete in the job (an `is_deleted` column filtered by consumers) or use `AUTO CDC`.

## Gold: a star schema of materialized views (s07)

Gold publishes data for reporting. Scenario s07 (`src/pipelines/s07_gold`) builds a **star
schema**, facts in the middle and dimensions around them, entirely from **materialized views**, so
every gold table always equals its query over silver:

| Dataset | Grain | Key |
|---|---|---|
| `dim_date` (SQL) | one day | `date_key` = yyyymmdd |
| `dim_outlet` | one outlet *version* (SCD type 2 from `s05_outlets_history`) | `outlet_key` = hash of (outlet_id, valid_from) |
| `dim_product` | one SKU, latest attributes | `product_key` = hash of sku |
| `fact_order_lines` | one order line | `order_id`, `line_number` plus the three dimension keys |
| `agg_sales_daily` (SQL) | day, country, channel, brand, category, currency | a pre-aggregate |

The design choices, each explained in the [s07 README](../../src/pipelines/s07_gold/README.md):

- **Hash keys, not identity columns.** Surrogate keys are `xxhash64` of the business key
  (`utilities/keys.py`). The same key comes out in every environment and after every rebuild, the
  fact computes it without a lookup, and a materialized view can compute it. `GENERATED ALWAYS AS
  IDENTITY` needs a table with one appending writer and gives keys that differ per environment. The
  collision chance is about n²/2⁶⁵: one in ten million for two million keys.
- **Type 2 lookups by date.** A fact takes the outlet version valid at the start of the order day.
  The first version is valid from 1900-01-01 and the current one until 9999-12-31, so the range join
  needs no NULL handling and old orders still match.
- **Late-arriving dimensions.** An order for an outlet the ERP has not sent yet gets an *inferred
  member* ("Unknown" attributes, `is_inferred = true`) with the key the outlet's first real version
  will have. When the outlet arrives, the dimension recomputes and the fact keeps its key. A fact
  that matches nothing points at the *Unknown member*, key `-1`. Every fact row joins to every
  dimension, so inner joins and Power BI relationships never lose rows.
- **Amounts stay per currency.** There is no exchange-rate table in the reference, so
  `agg_sales_daily` groups by currency.

The aggregate is plain SQL over the star:

```sql
CREATE OR REFRESH MATERIALIZED VIEW agg_sales_daily
CLUSTER BY AUTO
COMMENT 'Daily order lines, cases, hectolitres and net amount per country, channel, brand, category and currency.'
AS SELECT
    f.date_key,
    o.country_code,
    o.channel,
    p.brand,
    p.category,
    f.currency,
    count(*) AS order_lines,
    sum(f.quantity_cases) AS quantity_cases,
    sum(f.volume_hl) AS volume_hl,
    sum(f.net_amount) AS net_amount
FROM fact_order_lines AS f
INNER JOIN dim_outlet AS o ON f.outlet_key = o.outlet_key
INNER JOIN dim_product AS p ON f.product_key = p.product_key
GROUP BY f.date_key, o.country_code, o.channel, p.brand, p.category, f.currency;
```

On serverless, a materialized view refreshes **incrementally** when the engine can (it needs row
tracking on the sources, which `s06_order_lines` has) and recomputes fully otherwise; the
pipeline's event log records which (`planning_information` events, [Chapter 14](14-operations.md)). Equality joins
like the ones above incrementalize well. The fact's range join to the outlet versions may not,
which is why the views keep the default `REFRESH POLICY AUTO` instead of `INCREMENTAL STRICT`, which
would fail a refresh rather than recompute.

!!! warning "Pitfall"
    A dataset cannot change type in place. Turning a streaming table into a materialized view (or
    the reverse) is not fixed by a full refresh: declare the dataset under a new name and repoint
    every reader. And a full refresh of a **streaming table** re-reads its whole source and resets
    its state: in bronze that means every landing file still in the volume, for a stream from Event
    Hubs only what is still within retention. Prefer a *selective* full refresh of one table, for
    example `databricks bundle run reference_s06_silver --full-refresh s06_order_lines -t dev --profile <your-profile>`.

## Serving: metric views, dbt and Power BI

```mermaid
flowchart LR
  gold[("gold tables<br/>star schema, aggregates")] --> mv["metric view<br/>sales_metrics"]
  gold --> dbt["dbt models<br/>(optional)"]
  mv --> wh["SQL warehouse<br/>&lt;env&gt;-adhoc, prod-bi"]
  gold --> wh
  dbt --> gold2[("dbt tables<br/>in gold")]
  gold2 --> wh
  wh --> pbi["Power BI<br/>Import or DirectQuery"]
  wh --> dash["AI/BI dashboards"]
  wh --> genie["Genie"]
```

### Metric views

A **metric view** is a Unity Catalog view whose body is YAML: a source table, joins, dimensions
and measures that every consumer (SQL, dashboards, Genie, Power BI) reads the same way. It is how
"net amount" gets one definition instead of one per report. From
`src/jobs/metric_views/sales_metrics.yml`:

```yaml
version: 1.1
comment: Sales KPIs per order line (cases, hectolitres, net amount) by date, outlet and product.
source: ${gold}.fact_order_lines
joins:
  - name: dim_outlet
    source: ${gold}.dim_outlet
    'on': source.outlet_key = dim_outlet.outlet_key
  # (dim_product and dim_date are joined the same way)
dimensions:
  - name: country
    expr: dim_outlet.country_code
    comment: Country of the outlet (ISO 3166-1 alpha-2), as it was on the order date.
  # (order_date, order_month, iso_week, channel, outlet, brand, category, currency)
measures:
  - name: volume_hl
    expr: SUM(source.volume_hl)
    comment: Volume ordered in hectolitres (cases x litres per case / 100).
  # (order_lines, orders, cases, net_amount, net_amount_per_hl)
```

- `version: 1.1` is the YAML specification (Databricks Runtime 17.2 or serverless).
- `joins` are many-to-one only: every fact row has exactly one key in each dimension (the inferred
  and Unknown members guarantee it), so no join drops or multiplies rows.
- A consumer asks for measures by name and groups by any dimension:
  `SELECT country, MEASURE(volume_hl) FROM <catalog>.<gold>.sales_metrics GROUP BY ALL`.

Bundles have no metric view resource, so `src/jobs/create_metric_views.py` applies every YAML file
in `src/jobs/metric_views/` as `CREATE OR REPLACE VIEW ... WITH METRICS`, filling `${gold}` with the
target's gold schema. It runs as a task of `reference_e2e`. Why a job rather than a SQL file task?
The body of a view cannot contain query parameters, and the YAML must name its sources with
three-part names.

### dbt

dbt is **optional** here. `src/dbt` holds a small example project (one model, `sales_monthly`,
and a test that checks it against the facts), run by `bundles/reference/resources/dbt.job.yml`:

```yaml
trigger:
  table_update:
    table_names:
      - ${var.catalog}.${var.gold_schema}.fact_order_lines
      - ${var.catalog}.${var.gold_schema}.dim_outlet
      - ${var.catalog}.${var.gold_schema}.dim_product
    condition: ANY_UPDATED
    # One pipeline update refreshes all three; wait until it is done.
    wait_after_last_change_seconds: 300
    min_time_between_triggers_seconds: 900
...
tasks:
  - task_key: dbt_build
    environment_key: dbt
    dbt_task:
      project_directory: ../../../src/dbt
      warehouse_id: ${var.warehouse_id}
      catalog: ${var.catalog}
      schema: ${var.gold_schema}
      commands:
        - dbt build
```

- The **table update trigger** starts the job when the gold tables change, so there is no
  schedule to keep in step with the gold pipeline. It waits five minutes after the last change,
  so one pipeline update that refreshes all three tables starts one run, and it starts at most one
  run every 15 minutes.
- `dbt_task` with a `warehouse_id` makes Databricks generate the dbt profile with a token for the
  run identity: no personal access token, no `profiles.yml` in the job.
- `dbt build` runs models and tests in dependency order, so a failing test stops the models built
  on it.

Use dbt where a team already maintains dbt models, often the reporting layer of a Synapse
migration, reading the gold tables the pipelines publish. New ingestion and silver logic belongs in
pipelines: incremental by default, with expectations, `AUTO CDC` and one lineage graph. If no team
uses dbt, delete `dbt.job.yml`, `src/dbt` and `tests/contract/test_dbt_project.py`, and also the
checks that expect the dbt folder: the `sqlfluff dbt` check in `ci/scripts/lint.sh`, its
assertion in `tests/unit/test_ci_scripts.py` and the `sqlfluff-dbt` hook in
`.pre-commit-config.yaml`.

!!! note "The docs differ from the code"
    The header of `bundles/reference/resources/dbt.job.yml` and the [FAQ](../faq.md) list only the
    first three files. Deleting only those makes the `sqlfluff dbt` check of
    `bash ci/scripts/lint.sh` fail, because it changes into `src/dbt`. The unit-test assertion and
    the pre-commit hook are left pointing at a folder that no longer exists.

### Power BI

Power BI reaches gold through a SQL warehouse (`prod-bi` in prod, [Chapter 3](03-foundations.md)):

- **Import mode** reads `agg_sales_daily` or the star schema tables on a refresh schedule.
- **DirectQuery** sends queries at report time: against the metric view with native `MEASURE()`
  queries, or through a wrapper view (`SELECT country, MEASURE(volume_hl) AS volume_hl ...
  GROUP BY ALL`) for tools that cannot.

Two newer integrations are not used: publishing metric views to Power BI from Catalog Explorer
[BETA], and the jobs' Power BI task [PUBLIC PREVIEW], which refreshes a semantic model after the
data is ready. The repository contains **no Power BI artefacts** (no `.pbix` files or semantic
models): the reporting layer is planned per team.

## Key takeaways

- Silver is conform (a typed temporary view), validate (a YAML rule set plus quarantine) and
  deduplicate (`AUTO CDC` by key and `sequence_by`).
- `AUTO CDC` applies change feeds and snapshots as SCD type 1 or 2, in event order, with
  tombstones for deletes; its targets belong to their pipeline.
- `merge_upsert` is the job-side alternative for targets a pipeline cannot own: one row per key and
  a sequence guard make it safe to re-run, but hard deletes leave no tombstone.
- Gold is a star schema of materialized views with hash keys, date-based type 2 lookups, inferred
  and Unknown members, and per-currency amounts; it refreshes incrementally where it can.
- Metric views give measures one governed definition; dbt is optional; Power BI reads gold or the
  metric view through a SQL warehouse, and no Power BI artefacts are in the repository.
- Next, [Chapter 10](10-quality-backfill-reconciliation.md) covers data quality, backfills and reconciliation.

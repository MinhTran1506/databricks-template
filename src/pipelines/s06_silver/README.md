# s06 — Silver: cleansing, rule sets and quarantine

Turns the bronze order lines of s01 into `s06_order_lines`: one row per order line, conformed and
validated.

| Dataset | Kind | Role |
|---|---|---|
| `s06_order_lines_typed` | temporary view | snake_case names, explicit types, trimmed and conformed values (`utilities/cleansing.py`) |
| `s06_order_lines` | streaming table, AUTO CDC SCD 1 | latest version per (order_id, line_number); expectations from `src/config/quality/orders.yml` |
| `s06_order_lines_quarantine` | streaming table | rows the drop/fail rules rejected, with `_failed_rules` and `_quarantined_at` |

**Use when** you build any silver table from bronze: the same three steps (conform, validate with a
shared rule set, keep what you reject) apply to every source. The metadata-driven pipeline (s08)
generates this shape from YAML when the cleansing is generic.

**Avoid when** the transformation is an aggregate or a join over whole tables: that is a
materialized view (s07), not a streaming table.

**Runs on** serverless Lakeflow Spark Declarative Pipelines, triggered (`reference_s06_silver`),
after `reference_s01_files`.

## Settings (pipeline configuration)

| Key | Meaning |
|---|---|
| `bronze_schema` | schema of the s01 bronze tables, in the pipeline's catalog |
| `config_root` | folder of the synced `src/config` (rule sets are read from `quality/`) |

## Things to know

- **What each rule does with a row** — `warn` keeps and counts it, `drop` removes it (and s06 copies
  it to the quarantine), `fail` stops the update. The counts appear in the pipeline event log and
  on the data quality dashboard (platform-observability).
- **Rules live in YAML**, reviewed by data stewards and pinned by `tests/data_quality`; a rule
  change is a pull request, not a code change.
- **Corrections replace, they do not append.** The second seed batch corrects SO-1002 line 1 (25 ->
  20 cases); AUTO CDC keeps the later `modified_at`, ties broken by the landing file's time.
- **Expectations belong on streaming tables**, where `drop` rows reach the quarantine as they
  arrive. A materialized view with expectations still refreshes incrementally, except when it reads
  a view that has expectations or has a `drop` expectation and `NOT NULL` columns.
- **Row tracking** is on for `s06_order_lines` so the s07 materialized views refresh incrementally.
- Reprocess one table after a rule change: `databricks bundle run reference_s06_silver
  --full-refresh s06_order_lines -t dev` (re-reads bronze; the quarantine keeps its history unless
  it is refreshed too).

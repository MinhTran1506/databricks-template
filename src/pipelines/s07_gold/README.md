# s07 — Gold: star schema, late-arriving dimensions and metric views

A star schema over the silver tables of s05 and s06, all materialized views:

| Dataset | Grain | Key |
|---|---|---|
| `dim_date` (SQL) | one day, `calendar_start`..`calendar_end` | `date_key` = yyyymmdd |
| `dim_outlet` | one outlet *version* (SCD type 2 from `s05_outlets_history`) | `outlet_key` = hash(outlet_id, valid_from) |
| `dim_product` | one SKU, latest attributes (type 1 over `s05_products_history`) | `product_key` = hash(sku) |
| `fact_order_lines` | one order line | `order_id`, `line_number` + the three keys |
| `agg_sales_daily` (SQL) | day x country x channel x brand x category x currency | pre-aggregate |

On top of it, the metric view `sales_metrics` (`src/jobs/metric_views/sales_metrics.yml`, applied by
`src/jobs/create_metric_views.py` in `reference_e2e`) defines the governed measures: order lines,
orders, cases, hectolitres, net amount, net amount per hl.

**Use when** you publish data for reporting: dashboards, Genie, Power BI, extracts.

**Avoid when** consumers need row-level operational data (read silver) or sub-minute freshness
(materialized views refresh on each pipeline update).

**Runs on** serverless Lakeflow Spark Declarative Pipelines, triggered (`reference_s07_gold`),
after `reference_s05_cdc` and `reference_s06_silver`; the metric view job runs on serverless jobs
compute.

## Settings (pipeline configuration)

| Key | Meaning |
|---|---|
| `silver_schema` | schema of the silver tables, in the pipeline's catalog |
| `calendar_start`, `calendar_end` | date range of `dim_date` |

## Design choices

- **Hash keys, not IDENTITY.** `xxhash64` of the business key: the same key in every environment
  and after every rebuild, computed by the facts themselves, possible in materialized views. The
  collision maths and the `sha2` alternative are in `utilities/keys.py`. `GENERATED ALWAYS AS
  IDENTITY` is the alternative when a team needs dense integers: BIGINT only, gaps, no concurrent
  writers, and keys that differ per environment and change on a rebuild.
- **SCD type 2 lookups by date.** Facts take the outlet version valid at the start of the order day:
  `valid_from <= order_date < valid_to`. The first version of each outlet is valid from 1900-01-01 so
  orders older than the first recorded change still match; `valid_to` of the current version is
  9999-12-31 (open end) so the range join needs no NULL handling.
- **Late-arriving dimensions.** An order for an outlet the ERP has not sent yet gets an *inferred
  member* (attributes "Unknown", `is_inferred = true`) with the key the outlet's first real version
  will have. When the outlet arrives, the dimension recomputes and the facts keep their key.
  Facts that match nothing point at the *Unknown member*, key -1. Every fact row therefore joins to
  every dimension: inner joins and Power BI relationships lose nothing.
- **Amounts stay per currency.** No exchange rates in this reference: `agg_sales_daily` groups by
  currency and `net_amount` in the metric view says to filter or group by currency.
- **Refresh.** Materialized views refresh incrementally when the engine can (row tracking is on in
  `s06_order_lines`), otherwise fully; the event log records which (`planning_information` events).
  The dimension versions use window functions partitioned by their key, which the engine can also
  refresh incrementally. `REFRESH POLICY INCREMENTAL STRICT` makes a refresh fail instead of
  recomputing fully; consider it for large facts where a silent full recompute would be a cost
  incident (the fact view's range join may not be incrementalizable, so the views keep `AUTO`).

## Power BI

- Import mode: read `agg_sales_daily` or the star schema tables through a SQL warehouse.
- DirectQuery: query the metric view with native `MEASURE()` queries, or publish a wrapper view
  (`SELECT country, MEASURE(volume_hl) AS volume_hl ... GROUP BY ALL`) for tools that cannot.
  [BETA] "Publish to Power BI" from Catalog Explorer; check its status before relying on it.

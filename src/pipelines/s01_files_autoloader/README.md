# s01 — Files into bronze with Auto Loader

Files that land in a Unity Catalog volume become bronze streaming tables, one table per feed, with
the platform's audit columns. Each feed shows one format and one schema-evolution choice:

| Table | Format | Schema evolution | Shows |
|---|---|---|---|
| `s01_order_lines_csv` | CSV (`;`) | `addNewColumns` | schema hints for types; a new column (`PromotionCode`) stops the stream once, then is added |
| `s01_price_list_json` | JSON lines | `rescue` | new or mistyped fields go to `_rescued_data`, the schema never changes |
| `s01_shipments_parquet` | Parquet | default | self-describing files, the usual drop-in for ADF copy output |
| `s01_promotions_xml` | XML (`rowTag`) | `rescue` | attributes become `_`-prefixed columns |
| `s01_sales_targets_excel` | Excel | `none` (required) | only when the pipeline sets `excel_folder` |

**Use when** a system delivers files (exports, SFTP drops, ADF copy activities, partner feeds) and
you want each file read exactly once, with schema drift handled and the landing file recorded.

**Avoid when** the source is a database or SaaS application with a Lakeflow Connect connector (s02,
s03), or for a one-off bulk load of historic files: `COPY INTO` (idempotent, no stream to manage)
is simpler there.

**Runs on** serverless Lakeflow Spark Declarative Pipelines, triggered. The bundle deploys it as
`reference_s01_files`; `reference_s01_file_arrival` starts it when files land.

## Settings (pipeline configuration)

| Key | Meaning |
|---|---|
| `landing_root` | volume folder of the files source, e.g. `/Volumes/dev_reference/landing/files` |
| `use_managed_file_events` | `true` (default) discovers files from the external location's file events instead of listing folders; set `false` where the location has no file events |
| `excel_folder` | folder below `landing_root` with the finance workbooks; empty = no Excel table |
| `excel_data_address` | sheet and start cell, default `Targets!A1` |

## Things to know

- A stream stops once when `addNewColumns` meets a new column (`UnknownFieldException`); the next
  update picks the column up. In production mode the pipeline retries on its own; in development
  mode (the dev target), start the update again.
- Schema hints fix the types of the columns that matter; everything else is inferred. Inferred
  types change when the data changes, so hint every column silver depends on.
- Excel needs Databricks Runtime 17.1+ or serverless, one sheet and range per table and
  `schemaEvolutionMode = none`. Ask the producing team for CSV when they can provide it.

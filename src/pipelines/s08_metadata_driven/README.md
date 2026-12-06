# s08 — Metadata-driven ingestion

One generic pipeline (`transformations/generate.py`) declares bronze and silver for every enabled
source definition in `src/config/sources/*.yml`. The reference ships two:

| Definition | Bronze | Silver | Shows |
|---|---|---|---|
| `outlets.yml` (CRM, CSV `;`) | `<bronze_files>.crm_outlets` | `outlets`, SCD type 2, rule set `outlets` | `track_history_except: [outlet_name]`: a rename (O002 "Cafe" -> "Café") updates in place, a channel change opens a version |
| `products.yml` (ERP, JSON arrays) | `<bronze_files>.erp_products` | `products`, SCD type 1, rule set `products` | `positive_pack_volume` drops SKU-BROKEN |
| `depot_stock.yml` | — | — | `enabled: false`: kept in the repository, not deployed |

**Use when** many sources follow the same pattern (files -> bronze -> keyed silver) and differ only
in location, format, keys and rules: the common case when migrating dozens of ADF copy pipelines.
Onboarding a source is a YAML file reviewed in a pull request.

**Avoid when** a source needs bespoke cleansing or joins: write it as code (s06) in its own pipeline
or next to the generated datasets. Do not grow the definition format into a programming language.

**Runs on** serverless Lakeflow Spark Declarative Pipelines, triggered (`reference_s08_metadata`).

## Settings (pipeline configuration)

| Key | Meaning |
|---|---|
| `landing_root` | folder the definitions' `path` values are relative to |
| `bronze_schema` | schema of the bronze tables, in the pipeline's catalog |
| `config_root` | folder of the synced `src/config` (`sources/`, `quality/`) |

## Things to know

- Definitions are checked twice: by `src/config/schemas/source.schema.json` in CI (contract tests)
  and by the library when the pipeline graph is built, so a typo fails the update before any data
  moves, naming the file and the field.
- Removing a definition removes its datasets from the pipeline; the tables stop updating. Disable
  (`enabled: false`) to keep them as they are.
- Changing `keys`, `sequence_by` or `scd_type` of a live source needs a full refresh of its silver
  table: `databricks bundle run reference_s08_metadata --full-refresh outlets -t dev`.
- The template's `ingestion_pattern: metadata-driven` (templates/data-product) generates a data
  product bundle with this pipeline and its own `config/sources` folder.

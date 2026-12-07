# Metadata-driven or per source

**Question.** When a domain has many similar sources, does each source get its own pipeline code, or
does one generic pipeline declare the tables from YAML source definitions (scenario s08)?

**Recommendation.** The metadata-driven pipeline for sources that follow one pattern (files, bronze,
keyed silver with a rule set) and differ only in location, format, Auto Loader options, keys, change
order, SCD type and rules: onboarding a source is then a reviewed YAML file. Per-source code for
anything bespoke. Both styles live side by side in one domain, and sources with a Lakeflow Connect
connector need neither (the connector declares the tables).

## Decision tree

```mermaid
flowchart TD
    Q1{"Does a Lakeflow Connect connector cover the source?"}
    Q1 -->|yes| LC["Lakeflow Connect: tables declared in the ingestion pipeline"]
    Q1 -->|no| Q2{"Do the data land as files that Auto Loader reads?"}
    Q2 -->|no| CODE["Per-source code (JDBC job, REST source, Event Hubs)"]
    Q2 -->|yes| Q3{"Is silver only keyed, deduplicated or historized by AUTO CDC, with a shared rule set?"}
    Q3 -->|"no: parsing, joins, windows, bespoke cleansing"| CODE2["Per-source code in its own pipeline"]
    Q3 -->|yes| META["A source definition in config/sources (s08)"]
```

## Options compared

| Option | Use when | Avoid when | Status |
|---|---|---|---|
| **Metadata-driven pipeline** (s08) | many sources of one shape, the usual case when migrating dozens of ADF copy pipelines; onboarding and changes reviewed as YAML; validation before any data moves | a source needs bespoke cleansing, parsing or joins; growing the definition format into a programming language | GA; the library is installed through [PREVIEW] pipeline environments |
| **Per-source code** (s01, s05, s06 style) | parsing raw payloads (s03), windows and watermarks (s04), several targets from one feed (s05), cleansing that a rule set cannot express (s06) | dozens of near-identical copies: each is code to review, test and keep in step | GA |
| **Python bundle definitions** (`databricks-bundles`) | many similar jobs or pipelines (resources) generated from code | tables inside one pipeline: s08 generates datasets, not resources | GA |
| **`for_each` task over a list** | an imperative step repeated per item in a job: per table extract, per region, per backfill window | declarative tables (a pipeline handles them) | GA |

## In this template

- **Generator.** [generate.py](../../src/pipelines/s08_metadata_driven/transformations/generate.py)
  reads every enabled definition in `src/config/sources` and declares, per source, the bronze table
  `<bronze_schema>.<source_system>_<name>` (Auto Loader), a changes view and the silver table
  `<name>` (AUTO CDC with the definition's keys, `sequence_by`, `scd_type` and rule set). The logic
  is in the shared library (`dataplatform.ingestion.metadata_driven`,
  [dataplatform](../../src/dataplatform/README.md)).
- **Definitions.** [outlets.yml](../../src/config/sources/outlets.yml) (CSV, SCD type 2,
  `track_history_except`), `products.yml` (JSON, SCD type 1) and `depot_stock.yml`
  (`enabled: false`). Rule sets are in `src/config/quality`.
- **Validation twice.** [source.schema.json](../../src/config/schemas/source.schema.json) in CI
  (`tests/contract/test_config_schemas.py`), and the library again when the pipeline graph is
  built, so a typo fails the update before data moves, naming the file and the field.
- **Deployment.** [reference_s08_metadata](../../bundles/reference/resources/s08_metadata.pipeline.yml)
  passes `config_root`, `landing_root` and `bronze_schema` as pipeline configuration and installs
  the library wheel through the pipeline environment.
- **Products.** The template's `ingestion_pattern: metadata-driven` generates a product with its own
  `config/sources/<product>.yml` and `config/quality/<product>.yml`
  ([data product template](../../templates/data-product/README.md)); another source is another YAML
  file in that folder.
- **Per-source code** for comparison: [s01](../../src/pipelines/s01_files_autoloader/README.md),
  [s05](../../src/pipelines/s05_cdc_scd/README.md), [s06](../../src/pipelines/s06_silver/README.md).

## Costs and pitfalls

- Removing a definition removes its datasets from the pipeline, and the tables stop updating; set
  `enabled: false` to keep them as they are.
- Changing `keys`, `sequence_by` or `scd_type` of a live source needs a full refresh of its silver
  table ([s08](../../src/pipelines/s08_metadata_driven/README.md)).
- One pipeline for many sources means one update for all of them: a source whose fail rule stops the
  update stops the others. Split sources with different schedules or owners into separate
  pipelines (one per product).
- Landing folders of two definitions must not nest: Auto Loader reads subfolders.

## Related

- [S8 metadata-driven](../../src/pipelines/s08_metadata_driven/README.md),
  [Ingestion](ingestion.md), [Change data and SCD](change-data.md)
- How-to: [Add a source](../how-to/add-source.md)
- [ADF to Databricks](../migration/adf-mapping.md)

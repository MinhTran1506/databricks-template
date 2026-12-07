# Table layout

**Question.** How is a new table laid out: liquid clustering (`CLUSTER BY AUTO` or explicit keys) or
partitioning; and is it a managed or an external table?

**Recommendation.** Unity Catalog managed tables with `CLUSTER BY AUTO`, maintained by predictive
optimization, which Terraform enables on every domain catalog. Explicit `CLUSTER BY (...)` keys only
where the access path is known and stable. No partitioning or Z-ORDER on new tables. External
storage only for files that other systems write or read (landing volumes) and for legacy data
during the migration.

## Decision tree

```mermaid
flowchart TD
    Q1{"Do other engines or tools write or read the files at a fixed path?"}
    Q1 -->|"yes, files"| EV["External volume (landing)"]
    Q1 -->|"yes, a table"| ET["External table, converted to managed when the other writer is gone"]
    Q1 -->|no| MT["Managed table"]
    MT --> Q2{"Are the filter and join columns known, stable and at most four?"}
    Q2 -->|"no, or not sure"| AUTO["CLUSTER BY AUTO"]
    Q2 -->|yes| KEYS["CLUSTER BY (columns)"]
```

## Options compared

| Option | Use when | Avoid when | Status |
|---|---|---|---|
| **Managed table with `CLUSTER BY AUTO`** (default) | every new table: Databricks picks and changes the clustering keys from the query history, and predictive optimization runs `OPTIMIZE`, `VACUUM` and `ANALYZE` | another engine must write the files at a fixed path | GA (no banner) |
| **Managed table with explicit `CLUSTER BY (...)`** | large tables whose filters are known and stable (a date and a key) and where you want the layout fixed | access paths that are unknown or change; more than four keys | GA |
| **Partitioning** (`PARTITIONED BY`) | existing partitioned tables until they are rebuilt | new tables: Databricks recommends liquid clustering for all new tables and no partitioning under 1 TB; partitioning cannot be combined with liquid clustering | GA |
| **Managed table** (storage) | data that Databricks writes: managed storage per catalog, predictive optimization, lifecycle tied to the table | files that other systems must reach by path | GA |
| **External table** | files written or read by another engine at a fixed path; during the migration, legacy ADLS data exposed read-only | data only Databricks writes: predictive optimization maintains managed tables only, and you manage files, lifecycle and cleanup | GA |
| **External volume** | non-tabular files that other systems deliver: the landing zone | tables | GA |
| `ALTER TABLE ... SET MANAGED` | moving an external table to managed storage once no other system writes it (Databricks Runtime 17.3 LTS and above, or serverless) | tables another engine still writes | GA (no banner) |

## In this template

- **`CLUSTER BY AUTO` everywhere.** Python datasets pass `cluster_by_auto=True`
  ([order_lines_csv.py](../../src/pipelines/s01_files_autoloader/transformations/order_lines_csv.py),
  [fact_order_lines.py](../../src/pipelines/s07_gold/transformations/fact_order_lines.py)), SQL
  datasets say `CLUSTER BY AUTO`
  ([outlets_scd.sql](../../src/pipelines/s05_cdc_scd/transformations/outlets_scd.sql),
  [agg_sales_daily.sql](../../src/pipelines/s07_gold/transformations/agg_sales_daily.sql)), and so
  do the tables jobs create ([backfill_driver.py](../../src/jobs/backfill_driver.py),
  [optimize_report.sql](../../src/jobs/sql/optimize_report.sql)), the dbt models
  (`+auto_liquid_cluster: true` in [dbt_project.yml](../../src/dbt/dbt_project.yml)) and the
  converted Synapse tables (example 01,
  [databricks.sql](../../migration/synapse/examples/01_ctas_distribution/databricks.sql)).
  No table in the repository is partitioned or has explicit clustering keys.
- **Predictive optimization.** The
  [uc-domain module](../../infra/modules/workspace/uc-domain/main.tf) sets
  `enable_predictive_optimization` on each catalog (`ENABLE` by default). There is no `OPTIMIZE` or
  `VACUUM` job;
  [reference_table_maintenance](../../bundles/reference/resources/table_maintenance.job.yml)
  reports what predictive optimization did, from the [PUBLIC PREVIEW] system table
  `system.storage.predictive_optimization_operations_history`.
- **Managed storage per catalog.** Each catalog's `storage_root` lies under the environment's
  managed external location (`<env>_uc_managed`), so a domain's data stays in its environment's
  storage account (layer 30, [main.tf](../../infra/layers/30-databricks-workspace/main.tf)).
- **External only for files.** Each source of a domain gets an external volume
  `landing.<source>` on the landing external location (file events on). Legacy ADF or Synapse
  containers can be added read-only with `additional_external_locations` during the migration
  (commented example in
  [30-databricks-workspace.tfvars](../../infra/envs/dev/30-databricks-workspace.tfvars)).
- **Row tracking** is set where incremental materialized-view refresh depends on it
  (`delta.enableRowTracking` on `s06_order_lines`,
  [order_lines.py](../../src/pipelines/s06_silver/transformations/order_lines.py)).

## Costs and pitfalls

- Predictive optimization records arrive up to about 12 hours after an operation, and new or small
  tables may show no maintenance yet
  ([optimize_report.sql](../../src/jobs/sql/optimize_report.sql)).
- External and foreign tables are not eligible for predictive optimization: maintain them where
  they are written, or convert them.
- Synapse distributions, indexes and partitions do not carry over: they become `CLUSTER BY AUTO`
  ([Synapse to Databricks](../migration/synapse-mapping.md)).
- Dropping a managed table removes its data (after the retention period); dropping an external
  table leaves its files.

## Related

- [Dataset types](dataset-types.md), [Catalogs and schemas](catalog-strategy.md)
- [Unity Catalog](../architecture/unity-catalog.md)
- Official documentation:
  [automatic liquid clustering](https://learn.microsoft.com/en-us/azure/databricks/tables/automatic-liquid-clustering),
  [predictive optimization](https://learn.microsoft.com/en-us/azure/databricks/optimizations/predictive-optimization),
  [when to partition](https://learn.microsoft.com/en-us/azure/databricks/tables/partitions),
  [managed tables](https://learn.microsoft.com/en-us/azure/databricks/tables/managed),
  [convert to managed](https://learn.microsoft.com/en-us/azure/databricks/tables/convert-to-managed)

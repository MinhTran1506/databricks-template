# Lineage

Unity Catalog records lineage by itself: every read and write of a Unity Catalog table, view or
path by a pipeline, job, notebook, SQL query, dashboard or alert, down to the column, from every
workspace on the metastore. The template configures nothing for it beyond keeping all data in Unity
Catalog; what it adds is the access to the lineage system tables and pipeline event logs stored as
tables.

| Need | Where |
|---|---|
| look at one table's upstream and downstream, interactively | Catalog Explorer: the table's **Lineage** tab, then **See Lineage Graph** |
| query lineage, for a product or a report | `system.access.table_lineage`, `system.access.column_lineage` |
| the flows of one pipeline as declared | the pipeline's event log table in the domain's `ops` schema |
| who ran which query | `system.query.history`, joined through `statement_id` |

## What is captured

- Every pipeline, job and notebook of the template writes Unity Catalog tables by name, so its
  lineage is captured without code. The lineage of a pipeline update names the pipeline
  (`entity_type = 'PIPELINE'`), of a job run the job.
- Reads count too: dashboards, SQL queries and notebooks appear downstream of the tables they
  read. A query from an outside tool such as Power BI is recorded with its user and no workspace
  object (every field of `entity_metadata` empty).
- Not captured: work before 2024-09-01, renamed objects (lineage does not follow a rename, one more
  reason the [names](naming.md) are fixed), reads by path instead of by name (recorded with
  `source_path` and no column lineage in Catalog Explorer), RDDs, global temporary views. The full
  list is in [the lineage limitations](https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/data-lineage#limitations).
- Classic compute in the workspace network sends lineage to the control plane: with egress through
  a firewall, allow the region's Event Hubs endpoint of the control plane
  ([networking](../architecture/networking.md)).

Status: lineage and its system tables are GA (no banner), see the
[feature-status register](../reference/feature-status.md).

## Who sees what

| View | Who | Scope |
|---|---|---|
| Catalog Explorer, lineage API | anyone with at least `BROWSE` on the catalog, in a workspace bound to it; objects the viewer cannot browse appear masked | the viewer's environment: catalogs are bound to one workspace each ([access model](access-model.md)) |
| `system.access.*_lineage` | the identities that hold `SELECT` on `system.access`: the prod run service principal and `system_table_readers` | the whole metastore, every environment, regardless of the reader's grants on the tables |

Engineers and analysts hold `BROWSE` on their domain catalog (layer 30), so they see the lineage of
the whole domain in Catalog Explorer, even of tables they cannot read. The `access` system schema is
enabled, and readers are granted, from prod's layer 30 only (`manage_shared_objects`,
[system-schemas module](../../infra/modules/workspace/system-schemas/main.tf)).
Grant `system_table_readers` sparingly: the lineage tables name every table, notebook path and user
of the metastore.

Retention: the system tables keep a rolling 395 days; Catalog Explorer and the lineage API keep
everything captured since 2024-09-01.

## Query the lineage of a data product

The platform-observability bundle has no lineage view; query the system tables directly from a
SQL warehouse. The examples use the sales domain's `orders` product in prod. The tables a
product's jobs and pipelines wrote in the last 30 days, found through the mandatory `domain` and
`product` tags:

```sql
WITH pipelines AS (
  SELECT pipeline_id, tags
  FROM system.lakeflow.pipelines
  QUALIFY row_number() OVER (PARTITION BY workspace_id, pipeline_id ORDER BY change_time DESC) = 1
),
jobs AS (
  SELECT job_id, tags
  FROM system.lakeflow.jobs
  QUALIFY row_number() OVER (PARTITION BY workspace_id, job_id ORDER BY change_time DESC) = 1
)
SELECT DISTINCT l.entity_type, l.source_table_full_name, l.source_path, l.target_table_full_name
FROM system.access.table_lineage AS l
LEFT JOIN pipelines AS p ON l.entity_metadata.dlt_pipeline_info.dlt_pipeline_id = p.pipeline_id
LEFT JOIN jobs AS j ON l.entity_metadata.job_info.job_id = j.job_id
WHERE l.event_date >= current_date() - INTERVAL 30 DAYS
  AND l.target_table_full_name IS NOT NULL
  AND coalesce(p.tags, j.tags)['domain'] = 'sales'
  AND coalesce(p.tags, j.tags)['product'] = 'orders'
ORDER BY l.target_table_full_name;
```

Who reads the product's gold tables, before a change to one of them: a row without a target is a
read.

```sql
SELECT
  source_table_full_name,
  entity_type,
  entity_id,
  created_by,
  max(event_time) AS last_read
FROM system.access.table_lineage
WHERE source_table_full_name LIKE 'prod_sales.gold.orders%'
  AND target_type IS NULL
  AND event_date >= current_date() - INTERVAL 90 DAYS
GROUP BY ALL
ORDER BY last_read DESC;
```

Where each column of a gold table comes from:

```sql
SELECT DISTINCT target_column_name, source_table_full_name, source_column_name
FROM system.access.column_lineage
WHERE target_table_full_name = 'prod_sales.gold.orders_by_day'
  AND event_date >= current_date() - INTERVAL 30 DAYS
ORDER BY target_column_name;
```

The metastore holds every environment, so filter on the catalog prefix (`prod_`) or `workspace_id`.
`entity_id` of a job or pipeline is valid in the workspace that ran it.

## Pipeline event logs

Every pipeline publishes its event log as a table in the domain's `ops` schema: the conformance
check refuses a pipeline without `event_log` (see
[the orders bundle](../../bundles/sales/orders/README.md)), for example
`prod_sales.ops.orders_pipeline_event_log`. Besides expectations and update history it records each
flow's declared inputs and output (`flow_definition` events), the pipeline's own view of its
lineage. The flows of the latest update:

```sql
WITH latest_update AS (
  SELECT origin.update_id AS id
  FROM prod_sales.ops.orders_pipeline_event_log
  WHERE event_type = 'create_update'
  ORDER BY timestamp DESC
  LIMIT 1
)
SELECT
  details:flow_definition.output_dataset AS output_dataset,
  details:flow_definition.input_datasets AS input_datasets,
  details:flow_definition.flow_type AS flow_type
FROM prod_sales.ops.orders_pipeline_event_log AS e
JOIN latest_update AS u ON e.origin.update_id = u.id
WHERE e.event_type = 'flow_definition';
```

The data-quality collector of platform-observability reads the same tables for the expectation
results ([observability](../operations/observability.md)). References:
[lineage](https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/data-lineage),
[lineage system tables](https://learn.microsoft.com/en-us/azure/databricks/admin/system-tables/lineage),
[pipeline event log](https://learn.microsoft.com/en-us/azure/databricks/ldp/monitor-event-logs).

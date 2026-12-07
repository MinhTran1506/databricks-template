# s03 — SaaS and REST APIs

Orders from an ordering portal's REST API, streamed incrementally with the `rest_api` Python data
source of the shared library (`dataplatform.ingestion.rest`):

| Dataset | Kind | Role |
|---|---|---|
| `<bronze_api>.s03_orders_api` | streaming table | each API record as delivered (`record`, raw JSON) with audit columns |
| `s03_orders_parsed` | temporary view | typed orders (`utilities/orders.py`); drops and counts records without key or update time |
| `s03_orders` | streaming table, AUTO CDC SCD 1 | latest version of each order, ordered by `updated_at` |

**Use when** the application has a REST API and no Lakeflow Connect connector. Check the connector
list first (Salesforce, Dynamics 365, ServiceNow, Workday Reports, SharePoint, NetSuite, Google Analytics...):
a connector handles schema changes, deletes and API limits without code.

**Avoid when** it is a one-off pull (a plain job with the library's `RestClient` is enough), the API
pushes events (receive them on Event Hubs or Zerobus Ingest, s04), or the vendor offers bulk
exports (land the files, s01).

**Runs on** serverless Lakeflow Spark Declarative Pipelines, triggered (`reference_s03_api`).

## Settings (pipeline configuration)

| Key | Meaning |
|---|---|
| `bronze_schema` | schema of the bronze table, in the pipeline's catalog |
| `secret_scope`, `api_token_key` | where the bearer token is stored (read when the update runs) |
| `api_base_url`, `api_orders_path`, `api_records_path` | endpoint and the path of the record list in the response |
| `api_pagination` | paging scheme as JSON: `page_number`, `offset`, `next_link` or `cursor` (`pagination.py`) |
| `api_since_param` | query parameter the API filters on (`updated_since=<highest updated_at read>`) |
| `api_requests_per_second` | client-side rate limit, below the API's published limit |

## Things to know

- **Incremental by offset.** The stream's offset is the highest `updated_at` delivered, kept in the
  checkpoint. The API must filter on it (`>=`) and return ISO-8601 UTC values of one format (or a
  growing number, with option `start` set to a number). Records whose `updated_at` equals the offset
  are delivered again with the next batch, so one changed in the same second but visible to the API
  only after the previous fetch is not lost; `s03_orders` (AUTO CDC on `order_id`) absorbs the
  duplicates, and bronze keeps them as delivered.
- **Raw bronze, typed silver.** A new API field lands in `record` without a pipeline change; add it
  to `ORDER_FIELDS` and full-refresh `s03_orders` only (bronze stays).
- **Retries.** 408, 425, 429 and 5xx are retried with backoff, honouring `Retry-After`. Error
  messages carry the URL without its query string, never the token.
- **Deletes** are invisible unless the API reports them (a status or a deleted-records endpoint):
  map that to `apply_as_deletes` in the AUTO CDC flow.
- **[STATUS UNCONFIRMED]** The Python Data Source API needs serverless or Databricks Runtime 15.4 LTS
  and above. Its documentation carried no release label when this was written (2026-12); confirm the
  status of the streaming reader before production use. Fallback: the batch reader in a scheduled
  job that appends to bronze.

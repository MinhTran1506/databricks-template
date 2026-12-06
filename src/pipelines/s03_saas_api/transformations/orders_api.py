"""Scenario 3: orders from a SaaS REST API, streamed incrementally into bronze, typed into silver.

The `rest_api` Python data source (dataplatform.ingestion.rest) pages through the API and, as a
stream, asks only for records updated since the highest `updated_at` already read; that offset
lives in the streaming checkpoint, so each triggered update picks up where the previous stopped.
Bronze keeps the raw record; silver keeps the latest version per order (AUTO CDC, type 1).

Prefer a Lakeflow Connect connector when the SaaS application has one (Salesforce, Dynamics 365,
ServiceNow, Workday...): no code, managed schema changes and deletes. This pattern is for the APIs
it does not cover.
"""

from pyspark import pipelines as dp
from utilities.orders import parse_orders

from dataplatform.common.audit import add_audit_columns
from dataplatform.common.config import setting
from dataplatform.common.secrets import get_secret
from dataplatform.ingestion.rest.datasource import RestDataSource

spark.dataSource.register(RestDataSource)

BRONZE_TABLE = f"{setting(spark, 'bronze_schema')}.s03_orders_api"
# The token is read from the secret scope when the update runs, never stored in the pipeline
# configuration; the data source redacts option keys containing "token" from plans and the UI.
SECRET_SCOPE = setting(spark, "secret_scope")
TOKEN_KEY = setting(spark, "api_token_key")
API_OPTIONS = {
    "url": setting(spark, "api_base_url"),
    "path": setting(spark, "api_orders_path"),
    "records_path": setting(spark, "api_records_path"),
    "pagination": setting(spark, "api_pagination"),
    "since_param": setting(spark, "api_since_param"),
    # Stay below the API's published rate limit; a 429 is retried after Retry-After anyway.
    "requests_per_second": setting(spark, "api_requests_per_second"),
    "incremental_field": "updated_at",
}


@dp.table(
    name=BRONZE_TABLE,
    cluster_by_auto=True,
    comment="Order records of the SaaS API as delivered (raw JSON in `record`), with audit columns.",
)
def s03_orders_api():
    token = get_secret(SECRET_SCOPE, TOKEN_KEY)
    records = spark.readStream.format("rest_api").options(**API_OPTIONS, auth_token=token).load()
    return add_audit_columns(records, "api")


@dp.temporary_view(name="s03_orders_parsed")
@dp.expect_all_or_drop({"has_order_id": "order_id IS NOT NULL", "has_update_time": "updated_at IS NOT NULL"})
def s03_orders_parsed():
    return parse_orders(spark.readStream.table(BRONZE_TABLE))


dp.create_streaming_table(
    "s03_orders",
    comment="Latest version of each API order (AUTO CDC type 1 on order_id, ordered by updated_at).",
    cluster_by_auto=True,
)
dp.create_auto_cdc_flow(
    name="s03_orders_cdc",
    target="s03_orders",
    source="s03_orders_parsed",
    keys=["order_id"],
    sequence_by="updated_at",
    except_column_list=["record"],  # the raw payload stays in bronze
    stored_as_scd_type=1,
)

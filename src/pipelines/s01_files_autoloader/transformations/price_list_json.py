"""Bronze: the price list, JSON lines, with a fixed schema (`rescue` mode).

`rescue` keeps the table's columns fixed: a field the schema does not know (here `discount_pct`,
added by the source without notice) is kept in `_rescued_data` instead of becoming a column. Use it
where consumers depend on a stable bronze schema and new fields are adopted deliberately; use
`addNewColumns` (s01_order_lines_csv) where every new source field should flow through.
"""

from pyspark import pipelines as dp

from dataplatform.common.audit import add_audit_columns
from dataplatform.ingestion.autoloader import file_event_options, landing_path, read_stream

# Read at import, when the pipeline graph is built: a missing setting fails before any data moves.
SOURCE = landing_path(spark, "s01/price_list_json")
FILE_OPTIONS = file_event_options(spark)


@dp.table(
    name="s01_price_list_json",
    comment="List prices per SKU as received (JSON lines). Unknown fields are kept in _rescued_data.",
    cluster_by_auto=True,
)
def s01_price_list_json():
    files = read_stream(
        spark,
        SOURCE,
        "json",
        schema_hints="sku STRING, list_price DECIMAL(10,2), currency STRING, valid_from DATE",
        options=FILE_OPTIONS,
        schema_evolution_mode="rescue",
    )
    return add_audit_columns(files, "erp", from_files=True)

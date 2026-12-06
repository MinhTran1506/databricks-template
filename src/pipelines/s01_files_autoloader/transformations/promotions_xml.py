"""Bronze: trade promotions, XML files with one `<promotion>` element per record.

`rowTag` names the element that wraps one record; its attributes become columns prefixed with `_`
(`id` -> `_id`) and child elements become columns. Nested elements become structs, which silver
flattens. Native XML support needs Databricks Runtime 14.3+ or serverless.
"""

from pyspark import pipelines as dp

from dataplatform.common.audit import add_audit_columns
from dataplatform.ingestion.autoloader import file_event_options, landing_path, read_stream

# Read at import, when the pipeline graph is built: a missing setting fails before any data moves.
SOURCE = landing_path(spark, "s01/promotions_xml")
FILE_OPTIONS = file_event_options(spark)


@dp.table(
    name="s01_promotions_xml",
    comment="Trade promotions as received (XML, one row per <promotion>), plus audit columns.",
    cluster_by_auto=True,
)
def s01_promotions_xml():
    files = read_stream(
        spark,
        SOURCE,
        "xml",
        schema_hints="start_date DATE, end_date DATE, discount_pct DECIMAL(5,2)",
        options={"rowTag": "promotion", **FILE_OPTIONS},
        schema_evolution_mode="rescue",
    )
    return add_audit_columns(files, "trade_marketing", from_files=True)

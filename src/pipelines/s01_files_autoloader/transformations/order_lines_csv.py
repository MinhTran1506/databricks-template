"""Bronze: order lines from the distributor portal, daily CSV exports separated by semicolons.

The CSV pattern: schema hints pin the columns whose inferred type would be wrong (IDs that look
numeric, money that would become DOUBLE), everything else is inferred, and a new column in a later
file is added to the table (`addNewColumns`: the stream stops once and the pipeline restarts it with
the wider schema). A value that does not fit its type (a quantity of "five") becomes NULL and is
kept, as text, in `_rescued_data`, so nothing is lost and silver decides what to do with it.
Bronze keeps the source's column names; silver renames them (s06_silver).
"""

from pyspark import pipelines as dp

from dataplatform.common.audit import add_audit_columns
from dataplatform.ingestion.autoloader import file_event_options, landing_path, read_stream

# Read at import, when the pipeline graph is built: a missing setting fails before any data moves.
SOURCE = landing_path(spark, "s01/order_lines_csv")
FILE_OPTIONS = file_event_options(spark)


@dp.table(
    name="s01_order_lines_csv",
    comment="Order lines from the distributor portal as received (CSV), plus audit columns. Source of s06_silver.",
    cluster_by_auto=True,
)
def s01_order_lines_csv():
    files = read_stream(
        spark,
        SOURCE,
        "csv",
        schema_hints=(
            "OrderID STRING, LineNumber INT, OutletID STRING, SKU STRING, OrderDate DATE, "
            "QuantityCases INT, NetAmount DECIMAL(12,2), Currency STRING, ModifiedAt TIMESTAMP"
        ),
        options={"delimiter": ";", **FILE_OPTIONS},
        schema_evolution_mode="addNewColumns",
    )
    return add_audit_columns(files, "portal", from_files=True)

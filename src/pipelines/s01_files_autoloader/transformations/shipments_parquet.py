"""Bronze: shipments from the warehouse system, Parquet files.

Parquet carries its own schema, so no hints are needed: Auto Loader reads it from the files and
adds new columns as they appear. The usual drop-in for files written by ADF copy activities or
Synapse/Spark exports during a migration.
"""

from pyspark import pipelines as dp

from dataplatform.common.audit import add_audit_columns
from dataplatform.ingestion.autoloader import file_event_options, landing_path, read_stream

# Read at import, when the pipeline graph is built: a missing setting fails before any data moves.
SOURCE = landing_path(spark, "s01/shipments_parquet")
FILE_OPTIONS = file_event_options(spark)


@dp.table(
    name="s01_shipments_parquet",
    comment="Shipments per order and depot as received (Parquet), plus audit columns.",
    cluster_by_auto=True,
)
def s01_shipments_parquet():
    files = read_stream(spark, SOURCE, "parquet", options=FILE_OPTIONS)
    return add_audit_columns(files, "wms", from_files=True)

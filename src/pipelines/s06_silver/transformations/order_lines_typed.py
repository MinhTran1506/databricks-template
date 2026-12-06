"""Bronze order lines (s01) in silver shape: names, types and values conformed (utilities/cleansing.py).

A temporary view: computed inside the pipeline for its two readers (the silver table and its
quarantine), never published. It reads the bronze table that the s01 pipeline owns; reading a
streaming table of another pipeline is an ordinary streaming read of a Delta table.
"""

from pyspark import pipelines as dp
from utilities.cleansing import cleanse_order_lines

from dataplatform.common.config import setting

BRONZE_TABLE = f"{setting(spark, 'bronze_schema')}.s01_order_lines_csv"


@dp.temporary_view(name="s06_order_lines_typed", comment="s01 order lines with silver names, types and values.")
def s06_order_lines_typed():
    return cleanse_order_lines(spark.readStream.table(BRONZE_TABLE))

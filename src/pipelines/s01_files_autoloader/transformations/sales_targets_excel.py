"""Bronze (optional): monthly sales targets that finance maintains in an Excel workbook.

Declared only when the pipeline configuration sets `excel_folder` (a folder below landing_root):
Auto Loader cannot infer a schema from an empty folder, and the seed job writes no Excel files.

Excel ingestion caveats (verified 2026-12; re-check for your runtime): Databricks Runtime 17.1+ or
serverless; streaming reads need `schemaEvolutionMode = none` (the library sets it); one sheet and
range per table (`dataAddress`, e.g. `Targets!A1`), at most one header row. Prefer a CSV export
when the producing team can provide one: workbooks get reformatted by hand far more often.
"""

from pyspark import pipelines as dp

from dataplatform.common.audit import add_audit_columns
from dataplatform.common.config import setting
from dataplatform.ingestion.autoloader import file_event_options, landing_path, read_stream

EXCEL_FOLDER = setting(spark, "excel_folder", "")

if EXCEL_FOLDER:
    SOURCE = landing_path(spark, EXCEL_FOLDER)
    FILE_OPTIONS = file_event_options(spark)
    DATA_ADDRESS = setting(spark, "excel_data_address", "Targets!A1")

    @dp.table(
        name="s01_sales_targets_excel",
        comment="Monthly sales targets per country and brand from the finance workbook (Excel).",
        cluster_by_auto=True,
    )
    def s01_sales_targets_excel():
        files = read_stream(
            spark,
            SOURCE,
            "excel",
            schema_hints="month DATE, country_code STRING, brand STRING, target_hl DECIMAL(12,2)",
            options={"dataAddress": DATA_ADDRESS, **FILE_OPTIONS},
        )
        return add_audit_columns(files, "finance", from_files=True)

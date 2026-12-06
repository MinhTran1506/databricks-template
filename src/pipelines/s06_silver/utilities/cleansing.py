"""Bronze order lines -> silver shape: snake_case names, explicit types, trimmed and conformed values.

Cleansing changes how a value is written, never what it means: `" eur "` becomes `EUR`, a blank
outlet becomes NULL (so the `has_outlet` rule catches it instead of letting an empty key through),
but a quantity of zero stays zero for the rule set to judge. Every rule decision lives in the YAML
rule set (src/config/quality/orders.yml), where data stewards review it.
"""

from __future__ import annotations

from pyspark.sql import Column, DataFrame
from pyspark.sql import functions as F

from dataplatform.common.naming import standardize_column_names

# Silver contract, in this column order. Columns the source has not sent yet (promotion_code arrived
# with the second batch) are added as NULL, so silver's schema never depends on what has landed.
ORDER_LINE_COLUMNS: dict[str, str] = {
    "order_id": "string",
    "line_number": "int",
    "outlet_id": "string",
    "sku": "string",
    "order_date": "date",
    "quantity_cases": "int",
    "net_amount": "decimal(12,2)",
    "currency": "string",
    "modified_at": "timestamp",
    "promotion_code": "string",
}
_UPPER_CASE = {"currency"}


def _conform(name: str, data_type: str) -> Column:
    column = F.col(name).cast(data_type)
    if data_type != "string":
        return column
    text = F.nullif(F.trim(column), F.lit(""))
    return F.upper(text) if name in _UPPER_CASE else text


def cleanse_order_lines(bronze: DataFrame) -> DataFrame:
    """Silver columns first (ORDER_LINE_COLUMNS), then every other column unchanged (audit, rescued data)."""
    named = standardize_column_names(bronze)
    missing = {name: F.lit(None).cast(t) for name, t in ORDER_LINE_COLUMNS.items() if name not in named.columns}
    conformed = named.withColumns(missing).withColumns({n: _conform(n, t) for n, t in ORDER_LINE_COLUMNS.items()})
    others = [c for c in conformed.columns if c not in ORDER_LINE_COLUMNS]
    return conformed.select(*ORDER_LINE_COLUMNS, *others)

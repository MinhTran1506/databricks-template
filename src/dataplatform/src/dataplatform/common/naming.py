"""Column naming convention: snake_case everywhere from silver on.

Sources deliver `OrderID`, `Order Date` or `customerName`; consumers (SQL, Power BI, metric views)
get one predictable style. Bronze keeps the source names untouched (it is the record of what
arrived); the rename happens on the way to silver.
"""

from __future__ import annotations

import re
from collections import Counter

from pyspark.sql import DataFrame

_NON_ALNUM = re.compile(r"[^0-9a-zA-Z]+")
# Word boundaries: lower/digit -> upper (orderDate) and the end of an acronym (HTTPStatus -> HTTP_Status).
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def snake_case(name: str) -> str:
    """`OrderID` -> `order_id`, `Order Date` -> `order_date`; a leading underscore is kept (_rescued_data)."""
    prefix = "_" if name.startswith("_") else ""
    words = _NON_ALNUM.sub("_", _CAMEL.sub("_", name)).strip("_")
    return prefix + words.lower()


def standardize_column_names(df: DataFrame) -> DataFrame:
    """Rename every top-level column to snake_case; fail if two columns end up with the same name."""
    new_names = [snake_case(c) for c in df.columns]
    duplicates = sorted(name for name, count in Counter(new_names).items() if count > 1)
    if duplicates:
        raise ValueError(f"columns collide after renaming to snake_case: {duplicates}")
    return df.toDF(*new_names)

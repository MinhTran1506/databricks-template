"""Surrogate keys for the star schema: deterministic 64-bit hashes of the business key.

Why hashes instead of `GENERATED ALWAYS AS IDENTITY`:
- the same business key gets the same surrogate key in every environment and after every rebuild,
  so a full refresh of a dimension never orphans fact rows and dev/test keys match prod;
- facts compute the key themselves (no lookup round trip, no ordering between dimension and fact);
- materialized views can compute them; identity columns need a table that one writer appends to
  (identity columns are BIGINT only, have gaps, and block concurrent writes to the table).

Collisions: `xxhash64` gives 2^64 values. For n distinct keys in one dimension the chance of any
collision is about n^2 / 2^65: 1e-7 for 2 million keys, 3e-4 for 100 million. Dimensions of an
FMCG company (outlets, products, customers) stay far below that; a fact table never needs a hashed
key of its own. If a dimension approaches 1e9 rows, use `sha2` (STRING keys) instead.

Keys hash the typed values: hash the same columns with the same types everywhere (a date and the
same date as a string give different keys).
"""

from __future__ import annotations

from functools import reduce

from pyspark.sql import Column
from pyspark.sql import functions as F

# Key of the "Unknown" member every dimension carries: facts whose business key is NULL or matches
# no version point here, so every fact row joins to its dimensions (Power BI relationships, inner joins).
UNKNOWN_KEY = -1


def hash_key(*parts: str | Column) -> Column:
    """BIGINT surrogate key of the business key `parts`; UNKNOWN_KEY when every part is NULL."""
    if not parts:
        raise ValueError("a surrogate key needs at least one business key column")
    columns = [F.col(p) if isinstance(p, str) else p for p in parts]
    all_null = reduce(lambda left, right: left & right, [c.isNull() for c in columns])
    return F.when(all_null, F.lit(UNKNOWN_KEY).cast("bigint")).otherwise(F.xxhash64(*columns))

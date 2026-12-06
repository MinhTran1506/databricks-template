"""Settings of pipelines and jobs, and fully qualified Unity Catalog names.

Pipelines receive their settings through the pipeline `configuration` (bundle YAML) and read them
with `spark.conf.get`; jobs receive job parameters. Code never hard-codes catalogs, schemas or
paths, so one definition serves dev, test and prod.
"""

from __future__ import annotations

import re
from typing import Protocol

_PLAIN_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class MissingSettingError(KeyError):
    """A required setting is absent from the pipeline configuration."""


class _SparkWithConf(Protocol):
    @property
    def conf(self): ...


def setting(spark: _SparkWithConf, key: str, default: str | None = None) -> str:
    """Value of a pipeline configuration key, or `default`; a missing or blank required key fails.

    Failing at import time (when the pipeline graph is built) with the key's name is far easier to
    act on than a NULL path or an `AnalysisException` deep inside a query.
    """
    value = spark.conf.get(key, None)
    if value is None or not str(value).strip():
        if default is not None:
            return default
        raise MissingSettingError(
            f"setting {key!r} is missing: add it to the pipeline `configuration` (or the job parameters) in the bundle"
        )
    return str(value)


def _quote(part: str) -> str:
    if not part:
        raise ValueError("an empty name part cannot be qualified")
    if _PLAIN_IDENTIFIER.fullmatch(part):
        return part
    return "`" + part.replace("`", "``") + "`"


def qualified(*parts: str) -> str:
    """`catalog.schema.name`, back-quoting only the parts that need it (dashes, spaces, back-quotes)."""
    return ".".join(_quote(p) for p in parts)

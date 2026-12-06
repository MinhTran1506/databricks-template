"""Create or replace the metric views defined in src/jobs/metric_views/*.yml in one gold schema.

A metric view (Unity Catalog, YAML spec 1.1, Databricks Runtime 17.2+ or serverless) is a view
whose body is YAML: dimensions, measures and joins that every consumer (SQL, dashboards, Genie,
Power BI through `MEASURE()` queries) reads the same way. Bundles have no metric view resource, so
the definitions live in the repository and this job applies them on every run of reference_e2e.

Why a job and not a SQL file task: the YAML must name its source tables with three-part names, and
the body of a view cannot contain query parameters. The job substitutes `${gold}` (the gold
schema, `catalog.schema`) and runs the statement; definitions stay plain YAML that tests parse.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

import yaml

from dataplatform.common.config import qualified
from dataplatform.common.logging import get_logger, log_event

_LOG = get_logger("create_metric_views")
_PLACEHOLDER = re.compile(r"\$\{([^}]*)\}")


def create_statement(name: str, body: str, gold: str) -> str:
    """`CREATE OR REPLACE VIEW <gold>.<name> WITH METRICS ...` with `${gold}` filled in; validated first."""
    unknown = sorted({p for p in _PLACEHOLDER.findall(body) if p != "gold"})
    if unknown:
        raise ValueError(f"{name}: unknown placeholder(s) {unknown}; only ${{gold}} is substituted")
    rendered = body.replace("${gold}", gold)
    if "$$" in rendered:
        raise ValueError(f"{name}: the definition must not contain $$ (it delimits the YAML body)")
    try:
        definition = yaml.safe_load(rendered)
    except yaml.YAMLError as error:
        raise ValueError(f"{name}: not valid YAML: {error}") from error
    missing = [key for key in ("source", "dimensions", "measures") if key not in (definition or {})]
    if missing:
        raise ValueError(f"{name}: a metric view needs {missing}")
    return f"CREATE OR REPLACE VIEW {gold}.{name}\nWITH METRICS\nLANGUAGE YAML\nAS $$\n{rendered.rstrip()}\n$$"


def create_metric_views(spark: Any, definitions: Path, catalog: str, gold_schema: str) -> list[str]:
    """Apply every `<name>.yml` of `definitions` as metric view `<catalog>.<gold_schema>.<name>`."""
    gold = qualified(catalog, gold_schema)
    created = []
    for path in sorted(Path(definitions).glob("*.yml")):
        spark.sql(create_statement(path.stem, path.read_text(encoding="utf-8"), gold))
        created.append(f"{gold}.{path.stem}")
        log_event(_LOG, "metric_view_created", view=created[-1])
    return created


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--gold-schema", required=True)
    parser.add_argument("--definitions", type=Path, required=True, help="folder of <name>.yml, src/jobs/metric_views")
    args = parser.parse_args(argv)

    from pyspark.sql import SparkSession

    create_metric_views(SparkSession.builder.getOrCreate(), args.definitions, args.catalog, args.gold_schema)


if __name__ == "__main__":
    main()

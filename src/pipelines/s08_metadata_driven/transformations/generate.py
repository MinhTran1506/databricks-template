"""Metadata-driven bronze and silver: one set of datasets per enabled source in src/config/sources.

Adding a source is a YAML file and a pull request, no pipeline code: the definition says where the
files land, their format and Auto Loader options, the keys, the change order, SCD type 1 or 2 and
the expectation rule set. For each source the generator (dataplatform.ingestion.metadata_driven)
declares the bronze table `<bronze_schema>.<source_system>_<name>`, a changes view and the silver
table `<name>` (AUTO CDC). Definitions are validated against src/config/schemas/source.schema.json
in CI and again here, at graph build, before any data moves.

Use per-source code (s01, s05, s06) instead when a source needs cleansing logic the definition
cannot express; the two styles coexist.
"""

from pyspark import pipelines as dp

from dataplatform.common.config import setting
from dataplatform.ingestion.metadata_driven.generator import Settings, register
from dataplatform.ingestion.metadata_driven.model import load_sources
from dataplatform.quality.rules import load_rule_set

CONFIG_ROOT = setting(spark, "config_root").rstrip("/")
SOURCES = load_sources(f"{CONFIG_ROOT}/sources")
# Rule sets are files named after the set (src/config/quality/<rule_set>.yml).
RULE_SETS = {name: load_rule_set(f"{CONFIG_ROOT}/quality/{name}.yml") for name in {s.rule_set for s in SOURCES} if name}
SETTINGS = Settings(
    bronze_schema=setting(spark, "bronze_schema"),
    landing_root=setting(spark, "landing_root"),
    rule_sets=RULE_SETS,
)

for source in SOURCES:
    register(dp, spark, source, SETTINGS)

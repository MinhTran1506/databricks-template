"""Every YAML configuration under src/config, and under a data product's `config/` folder
(bundles/<domain>/<product>/config/{sources,quality}), matches its JSON schema (src/config/schemas).

The pipelines load these files at graph-build time; a typo found here costs seconds, the same typo
found by a failed pipeline update in test costs a deploy cycle.
"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = REPO_ROOT / "src" / "config"
SCHEMAS = {"quality": "rule_set.schema.json", "sources": "source.schema.json"}


def _files(folder: str) -> list[Path]:
    # A product's own sources and rule sets use the same schemas as the shared ones.
    return sorted([*(CONFIG / folder).glob("*.yml"), *REPO_ROOT.glob(f"bundles/*/*/config/{folder}/*.yml")])


@pytest.mark.parametrize("schema_file", sorted(SCHEMAS.values()))
def test_schemas_are_valid_json_schema(schema_file):
    schema = json.loads((CONFIG / "schemas" / schema_file).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize(
    "path",
    [p for folder in SCHEMAS for p in _files(folder)],
    ids=lambda p: f"{p.parent.name}/{p.name}",
)
def test_config_matches_schema(path: Path):
    schema = json.loads((CONFIG / "schemas" / SCHEMAS[path.parent.name]).read_text(encoding="utf-8"))
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(document), key=lambda e: list(e.path))
    assert not errors, "\n".join(f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errors)


def test_rule_set_names_match_file_names():
    for path in _files("quality"):
        assert yaml.safe_load(path.read_text(encoding="utf-8"))["name"] == path.stem, path.name

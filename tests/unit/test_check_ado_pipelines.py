"""ci/scripts/check_ado_pipelines.py: the Azure Pipelines YAML checked offline (schema, templates)."""

from __future__ import annotations

import hashlib
import io
import json
import urllib.error
from pathlib import Path

import pytest

# A schema that knows two keys, so a finding is easy to provoke.
SCHEMA = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "type": "object",
    "properties": {"trigger": {"type": "string"}, "steps": {"type": "array"}},
    "additionalProperties": True,
}
SCHEMA_BYTES = json.dumps(SCHEMA).encode()


@pytest.fixture(scope="module")
def ado(script_module):
    return script_module("ci/scripts/check_ado_pipelines.py")


def write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


TEMPLATE = """\
parameters:
  - name: environment
    type: string
  - name: timeout
    type: number
    default: 60
steps:
  - bash: bash ci/scripts/bundle-deploy.sh "$BUNDLE" "$ENVIRONMENT"
"""


def findings(ado, root: Path) -> list[str]:
    return [finding for path in ado.pipeline_files(root) for finding in ado.template_findings(path)]


def test_template_references_resolve_relative_to_the_file(ado, tmp_path):
    write(tmp_path, "templates/deploy.yml", TEMPLATE)
    write(
        tmp_path,
        "pipelines/cd.yml",
        "steps:\n  - template: ../templates/deploy.yml\n    parameters:\n      environment: test\n"
        "  - template: ../templates/missing.yml\n",
    )
    (finding,) = findings(ado, tmp_path)
    assert "pipelines/cd.yml" in finding and "../templates/missing.yml" in finding and "does not exist" in finding


def test_a_template_path_starting_with_a_slash_is_relative_to_the_repository(ado, tmp_path):
    write(tmp_path, ".azuredevops/templates/deploy.yml", TEMPLATE)
    pipeline = write(
        tmp_path,
        ".azuredevops/pipelines/cd.yml",
        "steps:\n  - template: /.azuredevops/templates/deploy.yml\n    parameters:\n      environment: test\n"
        "  - template: /templates/missing.yml\n",
    )
    (finding,) = ado.template_findings(pipeline, repo_root=tmp_path)
    assert "/templates/missing.yml" in finding and "does not exist" in finding


def test_parameters_must_be_declared_and_the_required_ones_passed(ado, tmp_path):
    write(tmp_path, "templates/deploy.yml", TEMPLATE)
    write(
        tmp_path,
        "pipelines/cd.yml",
        "steps:\n  - template: ../templates/deploy.yml\n    parameters:\n      enviroment: test\n",
    )
    result = findings(ado, tmp_path)
    assert any("'enviroment'" in f and "not declared" in f for f in result), result
    assert any("'environment'" in f and "required" in f for f in result), result
    assert len(result) == 2


def test_conditional_parameters_count_as_passed(ado, tmp_path):
    write(tmp_path, "templates/deploy.yml", TEMPLATE)
    write(
        tmp_path,
        "pipelines/cd.yml",
        "parameters:\n  - name: dev\n    type: boolean\n    default: false\n"
        "steps:\n  - template: ../templates/deploy.yml\n    parameters:\n"
        "      ${{ if parameters.dev }}:\n        environment: dev\n"
        "      ${{ else }}:\n        environment: test\n",
    )
    assert findings(ado, tmp_path) == []


def test_templates_of_other_repositories_and_computed_paths_are_not_followed(ado, tmp_path):
    write(
        tmp_path,
        "pipelines/cd.yml",
        "steps:\n  - template: steps/build.yml@tools\n  - template: ${{ parameters.steps }}\n",
    )
    assert findings(ado, tmp_path) == []


def test_schema_findings_name_the_file_and_the_place(ado, tmp_path):
    path = write(tmp_path, "pipelines/ci.yml", "trigger: [main]\nsteps: []\n")
    (finding,) = ado.schema_findings(path, ado.validator(SCHEMA))
    assert "pipelines/ci.yml" in finding and "trigger" in finding


def test_scalars_are_compared_as_text_like_azure_reads_them(ado, tmp_path):
    """The published schema types every scalar as a string (the service reads YAML that way)."""
    schema = {
        "type": "object",
        "properties": {"timeoutInMinutes": {"type": "string", "pattern": "^[0-9]+$"}, "batch": {"type": "string"}},
    }
    path = write(tmp_path, "pipelines/ci.yml", "timeoutInMinutes: 20\nbatch: true\n")
    assert ado.schema_findings(path, ado.validator(schema)) == []


def test_a_variables_template_is_checked_against_the_variables_definition(ado, tmp_path):
    schema = {
        "type": "object",
        "required": ["steps"],  # a pipeline needs stages, jobs or steps; a variables template has none
        "definitions": {"variables": {"type": "object", "additionalProperties": {"type": "string"}}},
    }
    good = write(tmp_path, "templates/variables.yml", "variables:\n  RELEASE_POOL: agents\n")
    assert ado.schema_findings(good, ado.validator(schema)) == []
    bad = write(tmp_path, "templates/bad.yml", "variables:\n  RELEASE_POOL: [agents]\n")
    (finding,) = ado.schema_findings(bad, ado.validator(schema))
    assert "variables/RELEASE_POOL" in finding


def test_insertions_are_checked_as_inserted(ado, tmp_path):
    """`${{ if }}`, `${{ else }}` and `${{ each }}` are expanded when a run is queued: each branch's
    content is checked where it lands, the expression itself is not a key the schema knows."""
    schema = {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "items": {"type": "object", "properties": {"bash": {"type": "string"}}, "additionalProperties": False},
            },
            "env": {"type": "object", "additionalProperties": {"type": "string"}},
        },
        "additionalProperties": False,
    }
    good = write(
        tmp_path,
        "templates/steps.yml",
        "steps:\n  - ${{ each tool in parameters.tools }}:\n      - bash: install $TOOL\n"
        "  - ${{ if parameters.java }}:\n      - bash: java\n"
        "env:\n  ${{ if eq(parameters.selection, 'x') }}:\n    TOKEN: value\n",
    )
    assert ado.schema_findings(good, ado.validator(schema)) == []
    bad = write(tmp_path, "templates/bad.yml", "steps:\n  - ${{ if parameters.java }}:\n      - script: java\n")
    (finding,) = ado.schema_findings(bad, ado.validator(schema))
    assert "steps/0" in finding and "script" in finding


def test_a_finding_points_at_the_deepest_failing_place(ado, tmp_path):
    """The schema's root is a oneOf of everything a file can be: name the property that fails."""
    schema = {
        "oneOf": [
            {
                "type": "object",
                "properties": {"jobs": {"type": "array", "items": {"properties": {"pool": {"type": "string"}}}}},
            },
            {"type": "string"},
        ]
    }
    path = write(tmp_path, "pipelines/ci.yml", "jobs:\n  - pool: [hosted]\n")
    (finding,) = ado.schema_findings(path, ado.validator(schema))
    assert "jobs/0/pool" in finding


def test_every_failing_place_of_a_file_is_reported(ado, tmp_path):
    schema = {
        "oneOf": [
            {
                "type": "object",
                "properties": {
                    "jobs": {
                        "type": "array",
                        "items": {"properties": {"pool": {"type": "string"}, "timeout": {"pattern": "^[0-9]+$"}}},
                    }
                },
            },
            {"type": "string"},
        ]
    }
    path = write(tmp_path, "pipelines/ci.yml", "jobs:\n  - pool: [hosted]\n  - timeout: soon\n")
    found = ado.schema_findings(path, ado.validator(schema))
    assert [f.split(": ")[1] for f in found] == ["jobs/0/pool", "jobs/1/timeout"]


class FakeDownload:
    def __init__(self, body: bytes | None = None):
        self.body, self.urls = body, []

    def __call__(self, url, timeout):
        self.urls.append(url)
        if self.body is None:
            raise urllib.error.URLError("offline")
        return io.BytesIO(self.body)


def test_the_schema_is_downloaded_once_and_its_checksum_checked(ado, tmp_path):
    cache = tmp_path / "cache" / "schema.json"
    download = FakeDownload(SCHEMA_BYTES)
    sha256 = hashlib.sha256(SCHEMA_BYTES).hexdigest()
    assert ado.load_schema(cache, "https://example.test/schema.json", sha256, opener=download) == SCHEMA
    assert ado.load_schema(cache, "https://example.test/schema.json", sha256, opener=download) == SCHEMA
    assert download.urls == ["https://example.test/schema.json"]  # the second call read the cache


def test_a_schema_with_another_checksum_is_refused_and_not_cached(ado, tmp_path):
    cache = tmp_path / "schema.json"
    with pytest.raises(ado.SchemaUnavailable, match="SHA-256"):
        ado.load_schema(cache, "https://example.test/schema.json", "0" * 64, opener=FakeDownload(SCHEMA_BYTES))
    assert not cache.exists()


def test_a_changed_cache_is_downloaded_again(ado, tmp_path):
    cache = tmp_path / "schema.json"
    cache.write_bytes(b"{}")
    sha256 = hashlib.sha256(SCHEMA_BYTES).hexdigest()
    assert ado.load_schema(cache, "https://example.test/s.json", sha256, opener=FakeDownload(SCHEMA_BYTES)) == SCHEMA


def test_offline_the_schema_is_unavailable(ado, tmp_path):
    with pytest.raises(ado.SchemaUnavailable, match="offline"):
        ado.load_schema(tmp_path / "s.json", "https://example.test/s.json", "0" * 64, opener=FakeDownload())


def test_main_lists_every_finding_and_exits_1(ado, tmp_path, capsys):
    root = tmp_path / ".azuredevops"
    write(root, "pipelines/ci.yml", "trigger: [main]\nsteps:\n  - template: ../templates/missing.yml\n")
    schema = write(tmp_path, "schema.json", json.dumps(SCHEMA))
    assert ado.main(["--root", str(root), "--schema", str(schema)]) == 1
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 2 and any("trigger" in line for line in out) and any("missing.yml" in line for line in out)


def test_main_passes_a_clean_folder(ado, tmp_path, capsys):
    root = tmp_path / ".azuredevops"
    write(root, "templates/deploy.yml", TEMPLATE)
    write(
        root, "pipelines/cd.yml", "steps:\n  - template: ../templates/deploy.yml\n    parameters: {environment: test}\n"
    )
    schema = write(tmp_path, "schema.json", json.dumps(SCHEMA))
    assert ado.main(["--root", str(root), "--schema", str(schema)]) == 0
    assert "2 files" in capsys.readouterr().out


def test_main_fails_when_the_schema_cannot_be_had(ado, tmp_path, capsys, monkeypatch):
    """lint.sh runs it in CI: an unreachable schema fails the check instead of skipping it."""
    root = tmp_path / ".azuredevops"
    write(root, "pipelines/ci.yml", "steps: []\n")
    monkeypatch.setattr(ado, "CACHE", tmp_path / "cache.json")
    assert ado.main(["--root", str(root)], opener=FakeDownload()) == 1
    assert "offline" in capsys.readouterr().err

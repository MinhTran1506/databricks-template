"""Check the Azure Pipelines YAML offline: the published schema, and the template references.

    python ci/scripts/check_ado_pipelines.py [--root .azuredevops] [--schema <file>]

Azure DevOps has no local validator (actionlint's counterpart): a mistake shows when a run is
queued. Two checks catch most of them before that:

1. every file validates against the Azure Pipelines schema (service-schema.json of
   microsoft/azure-pipelines-vscode, the schema of the VS Code extension, at a pinned commit),
   downloaded once into .cache/azure-pipelines and refused unless its SHA-256 matches;
2. every `template:` reference to a file of this repository exists, and each use passes only
   parameters the template declares and every parameter that has no default.

Expressions (`${{ }}`) are not evaluated: a computed template path, or one in another repository
(`file.yml@repo`), is not followed. Exit 0 when clean, 1 with one line per finding (also when the
schema cannot be had: lint.sh runs this in CI), 2 on wrong arguments. --schema uses a local copy
instead (no download, no checksum).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

import yaml
from jsonschema import Draft7Validator

REPO_ROOT = Path(__file__).resolve().parents[2]
# Update both together: download the file at the new commit and take its SHA-256 (sha256sum).
SCHEMA_COMMIT = "9e40e814abd20917f273dd587497086f0476a563"  # 2025-09-25, schema of sprint 261
SCHEMA_URL = f"https://raw.githubusercontent.com/microsoft/azure-pipelines-vscode/{SCHEMA_COMMIT}/service-schema.json"
SCHEMA_SHA256 = "f00a9630f6550204148634d9a13f634b5750a225559886effe09a751482f0459"
CACHE = REPO_ROOT / ".cache" / "azure-pipelines" / f"service-schema-{SCHEMA_COMMIT[:12]}.json"
MESSAGE_LIMIT = 300  # an anyOf failure repeats the whole instance


class SchemaUnavailable(Exception):
    """The schema could not be downloaded, or what was downloaded is not the pinned file."""


def _decode(body: bytes) -> dict:
    return json.loads(body.decode("utf-8-sig"))  # the published file starts with a byte order mark


def load_schema(
    cache: Path = CACHE,
    url: str = SCHEMA_URL,
    sha256: str = SCHEMA_SHA256,
    opener: Callable = urllib.request.urlopen,
) -> dict:
    if cache.is_file():
        body = cache.read_bytes()
        if hashlib.sha256(body).hexdigest() == sha256:
            return _decode(body)
    try:
        with opener(url, timeout=60) as response:
            body = response.read()
    except (urllib.error.URLError, OSError) as error:
        raise SchemaUnavailable(f"cannot download {url}: {error} (offline?)") from error
    digest = hashlib.sha256(body).hexdigest()
    if digest != sha256:
        raise SchemaUnavailable(f"{url} has SHA-256 {digest}, expected {sha256}: not used")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(body)
    return _decode(body)


class Validators:
    """The schema's root (pipelines, stage/job/step templates) and its `variables` definition: a
    variables template holds only `variables`, which the root (stages, jobs or steps) rejects."""

    def __init__(self, schema: dict):
        self.root = Draft7Validator(schema)
        definitions = schema.get("definitions", {})
        self.variables = (
            Draft7Validator({"definitions": definitions, "$ref": "#/definitions/variables"})
            if "variables" in definitions
            else None
        )

    def errors(self, document):
        """(where the validated part sits in the file, error) for every error."""
        if isinstance(document, dict) and set(document) <= {"parameters", "variables"} and self.variables:
            for error in self.variables.iter_errors(document.get("variables")):
                yield ["variables"], error
        else:
            for error in self.root.iter_errors(document):
                yield [], error


def validator(schema: dict) -> Validators:
    return Validators(schema)


def pipeline_files(root: Path) -> list[Path]:
    return sorted(p for pattern in ("*.yml", "*.yaml") for p in root.rglob(pattern))


def _display(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _load(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _load_as_text(path: Path):
    """Every scalar as a string, as Azure Pipelines reads YAML: the schema types `20` and `true` as
    strings with patterns, so PyYAML's int and bool would fail where the service accepts them."""
    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)  # BaseLoader builds no objects


def _is_expression(key) -> bool:
    return isinstance(key, str) and key.startswith("${{")


def _inserted(node):
    """The document as the service sees it after template expansion, every branch inserted:
    `- ${{ if ... }}: [items]` in a list adds the items; `${{ if ... }}: {mapping}` in a mapping adds
    its keys (`${{ else }}` and `${{ each }}` alike)."""
    if isinstance(node, list):
        items = []
        for item in node:
            if isinstance(item, dict) and len(item) == 1:
                key, value = next(iter(item.items()))
                if _is_expression(key) and isinstance(value, list):
                    items.extend(_inserted(value))
                    continue
            items.append(_inserted(item))
        return items
    if isinstance(node, dict):
        mapping = {}
        for key, value in node.items():
            if _is_expression(key) and isinstance(value, dict):
                mapping.update(_inserted(value))
            else:
                mapping[key] = _inserted(value)
        return mapping
    return node


def _depth(error) -> int:
    return max([len(error.absolute_path), *(_depth(cause) for cause in error.context)])


def _causes(error) -> list:
    """A oneOf/anyOf error says only "not valid under any": take the alternative whose errors reach
    deepest into the file (the one the file meant) and every place that fails in it."""
    if not error.context:
        return [error]
    branch = max(error.context, key=_depth).relative_schema_path[0]
    return [leaf for cause in error.context if cause.relative_schema_path[0] == branch for leaf in _causes(cause)]


def schema_findings(path: Path, schema_validator: Validators) -> list[str]:
    found = []
    for base, error in schema_validator.errors(_inserted(_load_as_text(path))):
        for cause in _causes(error):
            where = "/".join(str(part) for part in [*base, *cause.absolute_path]) or "(top)"
            message = cause.message if len(cause.message) <= MESSAGE_LIMIT else cause.message[:MESSAGE_LIMIT] + "..."
            found.append(f"{_display(path)}: {where}: {message}")
    return sorted(set(found))


def _references(node) -> Iterator[dict]:
    """Every mapping with a `template` key (steps, jobs, stages, variables, extends)."""
    if isinstance(node, dict):
        if isinstance(node.get("template"), str):
            yield node
        for value in node.values():
            yield from _references(value)
    elif isinstance(node, list):
        for item in node:
            yield from _references(item)


def _passed(parameters) -> set[str]:
    """The names a use passes; names inside `${{ if }}` / `${{ else }}` branches count as passed."""
    names: set[str] = set()
    for key, value in (parameters or {}).items():
        if str(key).startswith("${{") and isinstance(value, dict):
            names |= _passed(value)
        else:
            names.add(str(key))
    return names


def _declared(template: dict) -> tuple[set[str], set[str]]:
    """(every declared parameter, the required ones). Lists of {name, default} or the old mapping form."""
    parameters = (template or {}).get("parameters") or []
    if isinstance(parameters, dict):
        return set(parameters), set()
    names = {p["name"] for p in parameters}
    return names, {p["name"] for p in parameters if "default" not in p}


def template_findings(path: Path, repo_root: Path = REPO_ROOT) -> list[str]:
    found = []
    for use in _references(_load(path)):
        reference = use["template"]
        if "@" in reference or "${{" in reference:
            continue
        # Azure Pipelines resolves a path starting with / from the repository root, others from the file.
        base = repo_root if reference.startswith("/") else path.parent
        target = (base / reference.lstrip("/")).resolve()
        where = f"{_display(path)}: template {reference}"
        if not target.is_file():
            found.append(f"{where}: does not exist")
            continue
        declared, required = _declared(_load(target))
        passed = _passed(use.get("parameters"))
        found += [f"{where}: parameter '{name}' is not declared" for name in sorted(passed - declared)]
        found += [f"{where}: required parameter '{name}' is not passed" for name in sorted(required - passed)]
    return found


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT / ".azuredevops")
    parser.add_argument("--schema", type=Path, help="a local schema file instead of the pinned download")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, opener: Callable = urllib.request.urlopen) -> int:
    args = parse_args(argv)
    files = pipeline_files(args.root)
    try:
        schema = _decode(args.schema.read_bytes()) if args.schema else load_schema(CACHE, opener=opener)
    except SchemaUnavailable as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    schema_validator = validator(schema)
    found = [
        finding for path in files for finding in (*schema_findings(path, schema_validator), *template_findings(path))
    ]
    for finding in found:
        print(finding)
    if found:
        return 1
    print(f"Azure Pipelines YAML: {len(files)} files valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Which bundles a change touches: the bundle matrix of the CI and CD pipelines.

The registry ci/bundle-paths.yml lists every bundle with the paths that trigger it (its own folder,
the shared includes, and what it syncs or builds outside its folder), the environments CI deploys it
to, and whether the integration suite tests it. A changed file selects every bundle with a matching
path; a file under `global_paths` (tool versions, the deploy scripts) selects every bundle.

Usage (from the repository root, with the dev environment: `uv run python ci/scripts/changed_bundles.py`):
    changed_bundles.py --base origin/main [--head HEAD]   # files of `git diff --no-renames BASE...HEAD`
    changed_bundles.py --files changed.txt                # one path per line
    changed_bundles.py --all                              # every bundle (a full redeploy)
    ... [--target dev|test|prod] [--integration] [--format json|lines] [--registry ci/bundle-paths.yml]

`--target` keeps the bundles CI deploys to that environment; `dev` (the manual deployment to the
shared dev workspace) keeps every bundle CD deploys anywhere. `--integration` keeps the bundles the
integration suite tests. JSON output is a list for a CI matrix (`[]` when nothing changed, so the
pipeline can skip the job).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY = REPO_ROOT / "ci" / "bundle-paths.yml"
DEPLOY_TARGETS = ("test", "prod")  # dev is personal (each engineer deploys their own copy)
# dev: the manual CD run to the shared dev workspace deploys whatever CD deploys somewhere.
SELECT_TARGETS = ("dev", *DEPLOY_TARGETS)
_ENTRY_KEYS = {"paths", "deploy", "integration"}


@dataclass(frozen=True)
class BundleEntry:
    paths: tuple[str, ...]
    deploy: tuple[str, ...]
    integration: bool = False


class RegistryError(ValueError):
    """ci/bundle-paths.yml is malformed: one error type for every mistake in the file."""


@cache
def _glob_regex(pattern: str) -> re.Pattern[str]:
    """`**` spans folders, `*` and `?` stay inside one path segment (as in .gitignore and GitHub path filters)."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:[^/]+/)*")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".+")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def glob_match(pattern: str, path: str) -> bool:
    return _glob_regex(pattern).match(path.replace("\\", "/")) is not None


def _list_of_strings(value, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise RegistryError(f"{where} must be a list of non-empty strings")
    return tuple(value)


def load_registry(path: Path = DEFAULT_REGISTRY) -> dict[str, BundleEntry]:
    """The registry's bundles; `global_paths` are folded into every entry's paths."""
    document = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    raw_global = document.get("global_paths", [])
    if not isinstance(raw_global, list):
        raise RegistryError("global_paths must be a list of globs")
    global_paths = _list_of_strings(raw_global, "global_paths")
    raw_bundles = document.get("bundles") or {}
    if not isinstance(raw_bundles, dict) or not raw_bundles:
        raise RegistryError(f"{path} registers no bundles")
    bundles = {}
    for folder, raw in raw_bundles.items():
        if not isinstance(raw, dict):
            raise RegistryError(f"{folder}: expected a mapping with paths, deploy and integration")
        unknown = sorted(set(raw) - _ENTRY_KEYS)
        if unknown:
            raise RegistryError(f"{folder}: unknown keys {', '.join(unknown)}")
        paths = raw.get("paths") or []
        if not paths:
            raise RegistryError(f"{folder}: paths must list at least one glob")
        deploy = tuple(raw.get("deploy") or ())
        if not set(deploy) <= set(DEPLOY_TARGETS):
            raise RegistryError(f"{folder}: deploy may only name test and prod (dev deploys are personal)")
        if "prod" in deploy and "test" not in deploy:
            # CD deploys to prod only after its test deployment succeeded: without test, never.
            raise RegistryError(f"{folder}: deploy to prod needs test as well (prod follows a successful test)")
        integration = raw.get("integration", False)
        if not isinstance(integration, bool):
            raise RegistryError(f"{folder}: integration must be true or false")
        bundles[folder] = BundleEntry(
            paths=_list_of_strings(paths, f"{folder}: paths") + global_paths,
            deploy=deploy,
            integration=integration,
        )
    return bundles


def selected(entry: BundleEntry, target: str | None = None, integration: bool = False) -> bool:
    """Whether CI deploys the bundle to `target` (any target when None) and, with `integration`, tests it."""
    if integration and not entry.integration:
        return False
    if target == "dev":
        return bool(entry.deploy)
    return target is None or target in entry.deploy


def changed(
    files: Iterable[str],
    registry: dict[str, BundleEntry],
    target: str | None = None,
    integration: bool = False,
) -> list[str]:
    """Bundle folders (sorted) with a trigger path matching any of the files, kept by `selected`."""
    paths = [f.strip().replace("\\", "/") for f in files if f.strip()]
    return sorted(
        folder
        for folder, entry in registry.items()
        if selected(entry, target, integration) and any(glob_match(g, p) for g in entry.paths for p in paths)
    )


def git_changed_files(base: str, head: str) -> list[str]:
    """Files changed on head since its merge base with base (three-dot diff: what a pull request changes).

    --no-renames lists a moved file at its old and its new path (git lists only the new one), so the
    bundle a resource left is deployed again too and drops it."""
    out = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", f"{base}...{head}"],
        capture_output=True,
        text=True,
        check=True,
        cwd=REPO_ROOT,
    ).stdout
    return out.splitlines()


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--base", help="Git ref to diff against (merge base with --head)")
    source.add_argument("--files", type=Path, help="file with one changed path per line")
    source.add_argument("--all", action="store_true", help="select every bundle")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--target", choices=SELECT_TARGETS, help="keep the bundles CI deploys to this environment")
    parser.add_argument("--integration", action="store_true", help="keep the bundles the integration suite tests")
    parser.add_argument("--format", choices=("json", "lines"), default="lines")
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    registry = load_registry(args.registry)
    if args.all:
        bundles = sorted(f for f, e in registry.items() if selected(e, args.target, args.integration))
    else:
        files = (
            args.files.read_text(encoding="utf-8").splitlines()
            if args.files
            else git_changed_files(args.base, args.head)
        )
        bundles = changed(files, registry, args.target, args.integration)
    if args.format == "json":
        print(json.dumps(bundles))
    elif bundles:  # no output at all when nothing changed: `while read` loops then run zero times
        print("\n".join(bundles))
    return 0


if __name__ == "__main__":
    sys.exit(main())

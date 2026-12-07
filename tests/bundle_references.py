"""What a bundle reaches outside its folder: the paths its CI trigger globs must cover.

Shared by the registry contract test (tests/contract/test_ci.py, the committed bundles) and the
template test (tests/bundles/test_template.py, every generated product), so both check coverage
the same way. A top-level helper module (like sql_script.py): tests/ is on sys.path, and the name
must not collide with a test module.
"""

from __future__ import annotations

import posixpath
from collections.abc import Iterator
from pathlib import Path

import yaml


def _strings(node) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def bundle_files(bundle: Path) -> list[Path]:
    """databricks.yml and the bundle's own included files (shared includes are covered by bundles/_shared/**)."""
    config = yaml.safe_load((bundle / "databricks.yml").read_text(encoding="utf-8"))
    files = [bundle / "databricks.yml"]
    for pattern in config.get("include", []):
        files += [p for p in sorted(bundle.glob(pattern)) if p.resolve().is_relative_to(bundle.resolve())]
    return files


def outside_references(root: Path, folder: str) -> set[str]:
    """Repository paths (relative to `root`) the bundle `folder` uses outside its folder.

    Sync paths, artifacts, includes and task files are relative to the file that holds them, so
    `../../../src/jobs/x.py` in `resources/x.job.yml` is `src/jobs/x.py`. A referenced folder becomes
    `<folder>/x` (any file below it must trigger the bundle); wildcards are replaced by sample names,
    so the trigger globs must cover any file the pattern could match.
    """
    references = set()
    for file in bundle_files(root / folder):
        base = file.parent.relative_to(root).as_posix()
        for value in _strings(yaml.safe_load(file.read_text(encoding="utf-8"))):
            if not value.startswith("../"):
                continue
            path = posixpath.normpath(posixpath.join(base, value))
            if (root / path).is_dir():
                path += "/x"
            if not (path + "/").startswith(folder + "/"):
                references.add(path.replace("**", "a/b").replace("*", "x"))
    return references

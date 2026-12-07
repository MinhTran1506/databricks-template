"""The `dataplatform` wheel artifact of every bundle builds where the bundle installs it from.

Bundles install `<path>/dist/*.whl` (the CLI's default for whl artifacts). `bundle validate` does
not build artifacts, so a build command that writes the wheel elsewhere only fails at deploy. The
library is a member of the repository's uv workspace, where a plain `uv build` writes to the
workspace root's `dist/`; this test runs each bundle's build command in a copy of the workspace.
"""

from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_FILES = ("pyproject.toml", "uv.lock", "README.md")


def _artifacts() -> list[tuple[str, dict]]:
    found = []
    for path in sorted([*REPO_ROOT.glob("bundles/*/databricks.yml"), *REPO_ROOT.glob("migration/*/databricks.yml")]):
        for name, artifact in (yaml.safe_load(path.read_text(encoding="utf-8")).get("artifacts") or {}).items():
            found.append((f"{path.parent.name}:{name}", {**artifact, "bundle_dir": path.parent}))
    return found


ARTIFACTS = _artifacts()


def test_library_bundles_declare_the_artifact():
    expected = {"reference", "reference-sources", "platform-observability", "reconciliation"}
    assert {key.split(":")[0] for key, _ in ARTIFACTS} >= expected


@pytest.fixture(scope="module")
def workspace_copy(tmp_path_factory) -> Path:
    """The uv workspace (root project files and the library) without the rest of the repository."""
    root = tmp_path_factory.mktemp("workspace")
    for name in WORKSPACE_FILES:
        if (REPO_ROOT / name).exists():
            shutil.copy(REPO_ROOT / name, root / name)
    shutil.copytree(
        REPO_ROOT / "src" / "dataplatform",
        root / "src" / "dataplatform",
        ignore=shutil.ignore_patterns("dist", "__pycache__", "*.egg-info"),
    )
    return root


@pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv, which the bundles use to build the wheel")
@pytest.mark.parametrize(("key", "artifact"), ARTIFACTS, ids=[key for key, _ in ARTIFACTS])
def test_artifact_build_writes_the_wheel_the_bundle_installs(key, artifact, workspace_copy):
    assert artifact["type"] == "whl"
    library = (artifact["bundle_dir"] / artifact["path"]).resolve()
    assert library == REPO_ROOT / "src" / "dataplatform", key
    built_in = workspace_copy / library.relative_to(REPO_ROOT)
    stale = built_in / "dist" / "dataplatform-0.0.0-py3-none-any.whl"
    stale.parent.mkdir(exist_ok=True)
    stale.write_bytes(b"an older version: two wheels would make the install fail")

    # The CLI runs the build command in the artifact's path.
    result = subprocess.run(
        shlex.split(artifact["build"]), cwd=built_in, capture_output=True, text=True, check=False, timeout=300
    )

    assert result.returncode == 0, result.stdout + result.stderr
    wheels = sorted(p.name for p in (built_in / "dist").glob("*.whl"))
    assert len(wheels) == 1 and wheels[0].startswith("dataplatform-") and wheels != [stale.name], wheels

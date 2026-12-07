"""Fixtures for offline bundle tests: Databricks CLI discovery, fake workspace, prepared repo copy."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from bundle_support import MIN_CLI, REPO_ROOT, prepare
from fake_workspace import serve
from skips import skip_or_fail


@pytest.fixture(scope="session")
def cli() -> str:
    """Path to a Databricks CLI >= 1.30 (env DATABRICKS_CLI, else `databricks` on PATH).

    Skips without one; CI sets REQUIRE_DATABRICKS_CLI=1 (ci/scripts/test.sh bundles) to fail instead.
    """
    path = os.environ.get("DATABRICKS_CLI") or shutil.which("databricks")
    if not path:
        skip_or_fail("Databricks CLI not found: install it or set DATABRICKS_CLI", "REQUIRE_DATABRICKS_CLI")
    out = subprocess.run([path, "--version"], capture_output=True, text=True, check=True).stdout
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", out)
    version = tuple(int(x) for x in match.groups()) if match else (0, 0, 0)
    if version < MIN_CLI:
        skip_or_fail(
            f"Databricks CLI {'.'.join(map(str, version))} is older than 1.30.0 (DATABRICKS_CLI)",
            "REQUIRE_DATABRICKS_CLI",
        )
    return path


@pytest.fixture(scope="session")
def fake_workspace() -> str:
    url, stop = serve()
    yield url
    stop()


@pytest.fixture(scope="session")
def repo(tmp_path_factory, fake_workspace) -> Path:
    dest = tmp_path_factory.mktemp("repo")
    prepare(REPO_ROOT, dest, fake_workspace)
    return dest

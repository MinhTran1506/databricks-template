"""tests/integration runs only against a deployed workspace: offline it skips, in CI it cannot.

The suite is collected in a subprocess, as `ci/scripts/test.sh integration` runs it, with the
workspace settings removed from the environment. This also imports every integration module, so a
broken import fails here and not in the first CD run.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = REPO_ROOT / "tests" / "integration"
_WORKSPACE_VARIABLES = ("INTEGRATION_", "DATABRICKS_", "REQUIRE_", "ARM_", "AZURE_")


def _pytest(*args: str, **variables: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith(_WORKSPACE_VARIABLES)}
    env.update(variables)
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(INTEGRATION), "-p", "no:cacheprovider", "-q", "-rs", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


def test_without_a_target_every_test_skips():
    result = _pytest("-m", "integration")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "INTEGRATION_TARGET is not set" in result.stdout
    assert " skipped" in result.stdout and " passed" not in result.stdout and "error" not in result.stdout


def test_ci_fails_instead_of_skipping():
    result = _pytest("-m", "integration", "-x", REQUIRE_INTEGRATION="1")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "(REQUIRE_INTEGRATION=1)" in result.stdout


def test_a_target_without_chosen_credentials_never_uses_a_default_profile():
    result = _pytest("-m", "integration", INTEGRATION_TARGET="test")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "never falls back to a default profile" in result.stdout


def test_every_integration_test_is_marked():
    """`-m "not integration"` (the default runs) must collect nothing from the folder."""
    result = _pytest("--collect-only", "-m", "not integration")
    assert result.returncode == 5, result.stdout + result.stderr  # 5: no tests collected
    assert "deselected" in result.stdout

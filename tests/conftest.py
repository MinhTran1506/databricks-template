"""Shared fixtures: a local Spark session and the fake `pyspark.pipelines` module (tests/fake_dp.py).

Unit, contract and data-quality tests run on a laptop or CI agent without a workspace. Spark starts
once per test session (about a minute); tests that do not request `spark` never start it.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

import fake_dp
from skips import NO_FILE_WRITES, WINDOWS_WITHOUT_HADOOP, skip_or_fail


@pytest.fixture(scope="session")
def spark():
    """Local Spark Connect session for tiny test data (UTC, one shuffle partition).

    Spark Connect, not classic PySpark: serverless compute runs the Connect API, so tests fail on
    anything serverless would reject (RDDs, sparkContext), and local data travels as Arrow instead
    of through Python worker processes (seconds per query on Windows). Startup takes about a
    minute once per test session; queries then take well under a second.
    """
    # Python UDF workers (if any test needs them) must use this interpreter, not `python3` on PATH.
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    # JVM in UTC, as on Databricks compute: Spark's JDBC source converts timestamps through the JVM
    # default zone, so a laptop's local zone would shift values read from or written to a database.
    java_options = os.environ.get("JAVA_TOOL_OPTIONS", "")
    if "user.timezone" not in java_options:
        os.environ["JAVA_TOOL_OPTIONS"] = f"{java_options} -Duser.timezone=UTC".strip()
    from pyspark.sql import SparkSession

    session = (
        SparkSession.builder.remote("local[2]")
        .appName("dataplatform-tests")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    yield session
    session.stop()


@pytest.fixture(scope="session")
def delta_spark():
    """Classic local Spark with Delta Lake, for the tests that must execute MERGE (marker `delta`).

    Skipped unless delta-spark matching the installed PySpark is present (REQUIRE_DELTA=1 fails
    instead). It lags PySpark releases, so the default environment does not include it:
    `ci/scripts/test.sh delta` overlays a matching pair (ci/versions.env), and the workspace
    integration tests execute the same statements on Databricks.
    """
    try:
        import delta
    except ImportError:
        skip_or_fail(
            "delta-spark is not installed (it lags PySpark releases; ci/scripts/test.sh delta)", "REQUIRE_DELTA"
        )
    if WINDOWS_WITHOUT_HADOOP:
        skip_or_fail(NO_FILE_WRITES, "REQUIRE_DELTA")
    from pyspark.sql import SparkSession

    builder = (
        SparkSession.builder.master("local[1]")
        .appName("dataplatform-delta-tests")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.sql.session.timeZone", "UTC")
    )
    session = delta.configure_spark_with_delta_pip(builder).getOrCreate()
    yield session
    session.stop()


@pytest.fixture
def pipeline_graph():
    """Import a pipeline folder with the fake `dp` and return the declared graph (see fake_dp.load)."""
    return fake_dp.load


REPO_ROOT = Path(__file__).resolve().parents[1]
JOBS_DIR = REPO_ROOT / "src" / "jobs"
PIPELINES_DIR = REPO_ROOT / "src" / "pipelines"


def _load_by_path(name: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def scenario_module():
    """Import `src/pipelines/<scenario>/utilities/<module>.py` (`scenario_module("s05_cdc_scd", "snapshots")`).

    As the pipeline runtime does, the scenario's root goes on sys.path and the module is imported as
    `utilities.<module>`, so utilities can import each other. Every scenario has its own `utilities`
    package: the cached `utilities` modules are removed afterwards so the next scenario gets its own.
    """

    def load(scenario: str, module: str) -> types.ModuleType:
        root = str(PIPELINES_DIR / scenario)
        sys.path.insert(0, root)
        try:
            return importlib.import_module(f"utilities.{module}")
        finally:
            sys.path.remove(root)
            for name in [m for m in sys.modules if m == "utilities" or m.startswith("utilities.")]:
                del sys.modules[name]

    return load


@pytest.fixture(scope="session")
def job_module():
    """Import a job script of src/jobs by name (`job_module("seed_reference_data")`).

    Jobs are plain files run by spark_python_task, not a package; loading them by path keeps them
    deployable as they are while their functions stay unit-testable.
    """
    loaded: dict[str, types.ModuleType] = {}

    def load(name: str) -> types.ModuleType:
        if name not in loaded:
            loaded[name] = _load_by_path(f"jobs_{name}", JOBS_DIR / f"{name}.py")
        return loaded[name]

    return load


@pytest.fixture(scope="session")
def script_module():
    """Import a repository script by its path (`script_module("migration/adf/scripts/adf_inventory.py")`).

    For scripts outside src/jobs (the migration toolkit, bundle-local job scripts), run as files by
    people or by spark_python_task, so they are not part of a package either.
    """
    loaded: dict[str, types.ModuleType] = {}

    def load(relative_path: str) -> types.ModuleType:
        if relative_path not in loaded:
            path = REPO_ROOT / relative_path
            loaded[relative_path] = _load_by_path(f"script_{path.stem}", path)
        return loaded[relative_path]

    return load


class GitHistory:
    """A scratch repository with commits a test shapes (renames, older and diverged commits).

    The change-detection scripts run git in the repository root; `env` points git at this repository
    instead (GIT_DIR, GIT_WORK_TREE), so tests never touch the real history.
    """

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True)
        self.env = {"GIT_DIR": (root / ".git").as_posix(), "GIT_WORK_TREE": root.as_posix()}
        self._git("init", "-q")

    def _git(self, *args: str) -> str:
        identity = {
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
        return subprocess.run(
            ["git", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
            capture_output=True,
            text=True,
            check=True,
            cwd=self.root,
            env={**os.environ, **identity, **self.env},
        ).stdout.strip()

    def commit(self, files: dict[str, str | None]) -> str:
        """Write (text) or delete (None) files, commit everything, return the commit SHA."""
        for name, text in files.items():
            path = self.root / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8", newline="\n")
        self._git("add", "-A")
        self._git("commit", "-q", "--allow-empty", "-m", "change")
        return self._git("rev-parse", "HEAD")

    def checkout(self, sha: str) -> None:
        self._git("checkout", "-q", "--detach", sha)


@pytest.fixture
def git_history(tmp_path):
    return GitHistory(tmp_path / "repository")

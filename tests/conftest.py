"""Shared fixtures: a local Spark session and the fake `pyspark.pipelines` module (tests/fake_dp.py).

Unit, contract and data-quality tests run on a laptop or CI agent without a workspace. Spark starts
once per test session (about a minute); tests that do not request `spark` never start it.
"""

from __future__ import annotations

import os
import sys

import pytest

import fake_dp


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


@pytest.fixture
def pipeline_graph():
    """Import a pipeline folder with the fake `dp` and return the declared graph (see fake_dp.load)."""
    return fake_dp.load

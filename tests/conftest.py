"""Shared fixtures: a local Spark session and the fake `pyspark.pipelines` module (tests/fake_dp.py).

Unit, contract and data-quality tests run on a laptop or CI agent without a workspace. Spark starts
once per test session (about 10 s); tests that do not request `spark` never start it.
"""

from __future__ import annotations

import os
import sys

import pytest

import fake_dp


@pytest.fixture(scope="session")
def spark():
    """Local SparkSession tuned for tiny test data (UTC, one shuffle partition, no UI)."""
    # The Python workers must use this interpreter, or Spark looks for `python3` on PATH and times out.
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    os.environ.setdefault("PYSPARK_DRIVER_PYTHON", sys.executable)
    from pyspark.sql import SparkSession

    session = (
        SparkSession.builder.master("local[2]")
        .appName("dataplatform-tests")
        .config("spark.driver.host", "127.0.0.1")
        .config("spark.driver.bindAddress", "127.0.0.1")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    yield session
    session.stop()


@pytest.fixture
def pipeline_graph():
    """Import a pipeline folder with the fake `dp` and return the declared graph (see fake_dp.load)."""
    return fake_dp.load

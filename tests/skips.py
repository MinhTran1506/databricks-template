"""Skip a suite whose tool is missing, unless CI requires it (`<VARIABLE>=1`), then fail.

On a laptop the bundle tests skip without a Databricks CLI and the Delta tests without delta-spark.
In CI a skip would pass silently, so ci/scripts/test.sh sets REQUIRE_DATABRICKS_CLI=1 and
REQUIRE_DELTA=1. A top-level helper module (like sql_script.py): tests/ is on sys.path.
"""

from __future__ import annotations

import os
import sys
from typing import NoReturn

import pytest

# Local Spark writes files (streaming checkpoints, file sinks, Delta tables) through Hadoop, which on
# Windows needs winutils.exe under HADOOP_HOME. CI runs on Linux; reading files works everywhere.
WINDOWS_WITHOUT_HADOOP = sys.platform == "win32" and not os.environ.get("HADOOP_HOME")
NO_FILE_WRITES = "local Spark cannot write files on Windows without HADOOP_HOME (winutils.exe); CI runs on Linux"
needs_local_file_writes = pytest.mark.skipif(WINDOWS_WITHOUT_HADOOP, reason=NO_FILE_WRITES)


def skip_or_fail(reason: str, variable: str) -> NoReturn:
    if os.environ.get(variable) == "1":
        pytest.fail(f"{reason} ({variable}=1)", pytrace=False)
    pytest.skip(reason)

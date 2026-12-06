"""src/jobs/merge_upsert.py: the customer change feed MERGEd into a job-owned table (scenario 5b)."""

from __future__ import annotations

import datetime as dt

import pytest

from dataplatform.cdc.merge import latest_per_key
from recording_session import RecordingSession

TARGET = "test_reference.silver.s05_customers_merged"
CHANGES = (
    "customer_id STRING, customer_name STRING, segment STRING, country_code STRING, credit_limit INT, "
    "op STRING, changed_at TIMESTAMP, change_seq INT"
)
T0930 = dt.datetime(2026, 1, 6, 9, 30)


@pytest.fixture(scope="module")
def job(job_module):
    return job_module("merge_upsert")


@pytest.fixture(scope="module")
def batch(spark):
    return spark.createDataFrame(
        [
            ("C004", "Festival Events", "key_account", "BE", 10000, "U", T0930, 1),
            ("C004", "Festival Events", "key_account", "BE", 12000, "U", T0930, 2),  # same time: seq decides
            ("C003", None, None, None, None, "D", dt.datetime(2026, 1, 6, 9), 1),
            (None, "No key", None, None, None, "I", T0930, 1),  # cannot be applied
            ("C009", "No time", None, None, None, "I", None, 1),  # cannot be ordered
        ],
        CHANGES,
    )


def test_changes_are_ordered_by_time_then_sequence(job, batch):
    changes = job.changes_to_apply(batch)
    assert {row.customer_id for row in changes.collect()} == {"C004", "C003"}
    latest = {
        r.customer_id: r.credit_limit for r in latest_per_key(changes, ["customer_id"], "_change_order").collect()
    }
    assert latest["C004"] == 12000


def test_apply_changes_creates_the_target_and_merges_with_the_order_guard(spark, job, batch):
    session = RecordingSession(spark)
    job.apply_changes(session, batch, TARGET)

    create, merge = session.statements
    assert create.startswith(f"CREATE TABLE IF NOT EXISTS {TARGET} CLUSTER BY AUTO AS SELECT ")
    # One guard over (changed_at, change_seq): a tie across two batches is still ordered.
    assert "s._change_order > t._change_order" in merge
    # A NULL op is an upsert: NOT (NULL) is NULL, which would skip the row in every clause.
    assert "AND coalesce((s.op = 'D'), false) THEN DELETE" in merge
    assert merge.count("AND NOT coalesce((s.op = 'D'), false)") == 2  # update and insert
    assert "t.op" not in merge and "_rescued_data" not in merge  # read, not written


def test_checkpoint_volume_is_created_by_the_run_identity(spark, job):
    session = RecordingSession(spark)
    path = job.ensure_checkpoint_volume(session, "test_reference", "ops", "reference_checkpoints")
    assert path == "/Volumes/test_reference/ops/reference_checkpoints"
    assert session.statements[0].startswith("CREATE VOLUME IF NOT EXISTS test_reference.ops.reference_checkpoints")


def test_arguments(job):
    args = job.parse_args(
        [
            "--catalog=test_reference",
            "--silver-schema=silver",
            "--ops-schema=ops",
            "--landing-root=/Volumes/test_reference/landing/files",
            "--checkpoint-volume=reference_checkpoints",
        ]
    )
    assert (args.catalog, args.silver_schema, args.ops_schema) == ("test_reference", "silver", "ops")
    with pytest.raises(SystemExit):
        job.parse_args(["--catalog=test_reference"])

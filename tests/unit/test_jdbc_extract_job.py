"""src/jobs/jdbc_incremental_extract.py: watermark extract of one source table into bronze (scenario 2c)."""

from __future__ import annotations

import datetime as dt
import uuid
from unittest import mock

import pytest

from dataplatform.ingestion.jdbc.extract import MemoryWatermarkStore, extract_increment
from dataplatform.ingestion.jdbc.watermark import WatermarkWindow
from recording_session import RecordingSession

DERBY_DRIVER = "org.apache.derby.iapi.jdbc.AutoloadedDriver"
COMMON = [
    "--catalog=test_reference",
    "--bronze-schema=bronze_erp",
    "--ops-schema=ops",
    "--target-table=s02_order_lines_jdbc",
    "--source-table=ORDER_LINES",
    "--watermark-column=MODIFIED_AT",
    "--secret-scope=keyvault",
    "--user-secret=erp-sql-user",
    "--password-secret=erp-sql-password",
    "--run-id=123",
]


@pytest.fixture(scope="module")
def job(job_module):
    return job_module("jdbc_incremental_extract")


def test_arguments_build_the_source(job):
    args = job.parse_args(
        [
            *COMMON,
            "--jdbc-url=jdbc:sqlserver://erp.example.net:1433;database=erp;encrypt=true",
            "--columns=ORDER_ID, LINE_NUMBER,QTY,MODIFIED_AT",
            "--overlap=5",
            "--partition-column=ORDER_ID",
            "--lower-bound=1",
            "--upper-bound=1000000",
            "--num-partitions=8",
            "--option=trustServerCertificate=false",
            "--option=authentication=ActiveDirectoryServicePrincipal",
        ]
    )
    source = job.source_from_args(args)
    assert (source.table, source.watermark_column, source.kind) == ("ORDER_LINES", "MODIFIED_AT", "timestamp")
    assert source.columns == ("ORDER_ID", "LINE_NUMBER", "QTY", "MODIFIED_AT")
    assert source.overlap == dt.timedelta(minutes=5)  # minutes for timestamp watermarks
    assert source.partitioning == ("ORDER_ID", 1, 1000000, 8)
    assert source.options == {"trustServerCertificate": "false", "authentication": "ActiveDirectoryServicePrincipal"}
    # One high mark per bronze table (its only writer): two products extracting the same source
    # table into their own bronze tables must not share one.
    assert source.key == job.target_of(args) == "test_reference.bronze_erp.s02_order_lines_jdbc"
    assert job.watermark_table_of(args) == "test_reference.ops.jdbc_watermarks"


def test_integer_watermarks_overlap_in_units(job):
    args = job.parse_args([*COMMON, "--jdbc-url=jdbc:x", "--kind=integer", "--overlap=100"])
    source = job.source_from_args(args)
    assert (source.kind, source.overlap, source.partitioning, source.columns) == ("integer", 100, None, ())


@pytest.mark.parametrize(
    "extra",
    [
        ["--partition-column=ORDER_ID", "--num-partitions=4"],  # bounds missing
        ["--option=password=hunter2"],  # credentials only from the secret scope
        ["--option=user=sa"],
        ["--option=trustStorePassword=hunter2"],  # any option that looks like a credential
        ["--option=accessToken=abc"],
        ["--jdbc-url=jdbc:sqlserver://db:1433;databaseName=erp;password=hunter2"],  # nor in the URL
        ["--jdbc-url=jdbc:sqlserver://db:1433;PWD=hunter2"],
        ["--option=no-equals-sign"],
        ["--num-partitions=0", "--partition-column=ID", "--lower-bound=1", "--upper-bound=2"],
    ],
)
def test_invalid_arguments(job, extra):
    with pytest.raises(SystemExit):
        job.source_from_args(job.parse_args([*COMMON, "--jdbc-url=jdbc:x", *extra]))


def test_credentials_come_from_the_secret_scope(job):
    args = job.parse_args([*COMMON, "--jdbc-url=jdbc:x"])
    secrets = {("keyvault", "erp-sql-user"): "etl_reader", ("keyvault", "erp-sql-password"): "s3cret"}
    assert job.credentials(args, lambda scope, key: secrets[(scope, key)]) == {
        "user": "etl_reader",
        "password": "s3cret",
    }


def test_append_creates_the_bronze_table_once_and_appends_with_new_columns(spark, job):
    session, frame = RecordingSession(spark), mock.MagicMock(name="increment")
    job.append_to(session, "test_reference.bronze_erp.s02_order_lines_jdbc")(frame)

    frame.createOrReplaceTempView.assert_called_once_with("_jdbc_increment")
    (create,) = session.statements
    assert create == (
        "CREATE TABLE IF NOT EXISTS test_reference.bronze_erp.s02_order_lines_jdbc CLUSTER BY AUTO "
        "AS SELECT * FROM _jdbc_increment WHERE false"
    )
    writer = frame.write.mode.return_value.option.return_value
    frame.write.mode.assert_called_once_with("append")
    frame.write.mode.return_value.option.assert_called_once_with("mergeSchema", "true")  # a new source column
    writer.saveAsTable.assert_called_once_with("test_reference.bronze_erp.s02_order_lines_jdbc")


def test_source_from_arguments_extracts_from_a_real_database(spark, job):
    url = f"jdbc:derby:memory:s02_{uuid.uuid4().hex[:8]};create=true"
    t = dt.datetime(2026, 1, 5, 8, 0)
    rows = [(1, 1, 10, t), (1, 2, 4, t), (2, 1, 6, t + dt.timedelta(minutes=3))]
    (
        spark.createDataFrame(rows, "ORDER_ID int, LINE_NUMBER int, QTY int, MODIFIED_AT timestamp_ntz")
        .write.format("jdbc")
        .options(url=url, driver=DERBY_DRIVER, dbtable="ORDER_LINES")
        .mode("append")
        .save()
    )
    args = job.parse_args(
        [
            *COMMON,
            f"--jdbc-url={url}",
            f"--option=driver={DERBY_DRIVER}",
            "--partition-column=ORDER_ID",
            "--lower-bound=1",
            "--upper-bound=2",
            "--num-partitions=2",
        ]
    )
    # Derby without authentication: the user name is the default schema (APP), the password is ignored.
    credentials = job.credentials(args, lambda scope, key: "APP" if key == "erp-sql-user" else "unused")
    written = []
    store = MemoryWatermarkStore()

    window = extract_increment(
        spark, job.source_from_args(args), store, written.append, credentials=credentials, load_id=args.run_id
    )

    assert window == WatermarkWindow(None, "2026-01-05 08:03:00.000000")
    (frame,) = written
    assert sorted((r.ORDER_ID, r.LINE_NUMBER) for r in frame.collect()) == [(1, 1), (1, 2), (2, 1)]
    assert {r._load_id for r in frame.select("_load_id").collect()} == {"123"}
    assert store.marks == {job.target_of(args): "2026-01-05 08:03:00.000000"}

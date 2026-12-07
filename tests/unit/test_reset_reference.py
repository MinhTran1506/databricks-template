"""src/jobs/reset_reference.py: the integration run's reset, limited to a reference catalog."""

from __future__ import annotations

import pytest

from recording_session import RecordingSession


@pytest.fixture(scope="module")
def job(job_module):
    return job_module("reset_reference")


@pytest.mark.parametrize("catalog", ["test_reference", "dev_reference"])
def test_reference_catalogs_are_accepted(job, catalog):
    assert job.check_catalog(catalog) == catalog


@pytest.mark.parametrize("catalog", ["test_sales", "prod_platform", "reference", "test_reference_x", "Test_Reference"])
def test_other_catalogs_are_refused(job, catalog):
    with pytest.raises(ValueError, match="only resets <env>_reference catalogs"):
        job.check_catalog(catalog)


@pytest.mark.parametrize(
    ("folder", "expected"),
    [
        ("/Volumes/test_reference/landing/files", "/Volumes/test_reference/landing/files"),
        (
            "/Volumes/test_reference/ops/reference_checkpoints/s05_merge/",
            "/Volumes/test_reference/ops/reference_checkpoints/s05_merge",
        ),
    ],
)
def test_folders_in_the_catalogs_volumes_are_accepted(job, folder, expected):
    assert job.check_folder("test_reference", folder) == expected


@pytest.mark.parametrize(
    "folder",
    [
        "/Volumes/test_sales/landing/files",  # another catalog
        "/Volumes/test_reference/../test_sales/landing/files",  # leaves the catalog after normalizing
        "/Volumes/test_reference/landing",  # a schema, not a volume
        "/Volumes/test_reference_x/landing/files",  # a catalog that only starts with the name
        "landing/files",  # relative: would resolve against the task's working folder
    ],
)
def test_folders_outside_the_catalogs_volumes_are_refused(job, folder):
    with pytest.raises(ValueError, match="volume folder of test_reference"):
        job.check_folder("test_reference", folder)


def test_tables_are_schema_dot_name(job):
    assert job.parse_tables(" silver.s05_customers_merged, ops.backfill_log ") == [
        ("silver", "s05_customers_merged"),
        ("ops", "backfill_log"),
    ]
    assert job.parse_tables("") == []


@pytest.mark.parametrize("text", ["s05_customers_merged", "test_reference.silver.s05_customers_merged", "silver."])
def test_tables_must_name_a_schema_and_a_table(job, text):
    with pytest.raises(ValueError, match=r"schema\.table"):
        job.parse_tables(text)


def test_empty_folder_removes_its_contents_and_keeps_the_folder(job, tmp_path):
    (tmp_path / "s01" / "order_lines_csv").mkdir(parents=True)
    (tmp_path / "s01" / "order_lines_csv" / "day1.csv").write_text("x", encoding="utf-8")
    (tmp_path / "README.txt").write_text("x", encoding="utf-8")
    assert job.empty_folder(str(tmp_path)) == 2
    assert tmp_path.is_dir() and not list(tmp_path.iterdir())


def test_a_missing_folder_has_nothing_to_remove(job, tmp_path):
    assert job.empty_folder(str(tmp_path / "never_written")) == 0


def test_reset_drops_the_tables_then_empties_the_folders(job):
    session, emptied = RecordingSession(object()), []
    job.reset(
        session,
        "test_reference",
        ["/Volumes/test_reference/landing/files"],
        [("silver", "s05_customers_merged"), ("ops", "backfill_log")],
        empty=lambda folder: emptied.append(folder) or 0,
    )
    assert session.statements == [
        "DROP TABLE IF EXISTS test_reference.silver.s05_customers_merged",
        "DROP TABLE IF EXISTS test_reference.ops.backfill_log",
    ]
    assert emptied == ["/Volumes/test_reference/landing/files"]


def test_reset_checks_every_argument_before_it_deletes_anything(job):
    session, emptied = RecordingSession(object()), []
    with pytest.raises(ValueError, match="volume folder"):
        job.reset(
            session,
            "test_reference",
            ["/Volumes/test_reference/landing/files", "/Volumes/test_sales/landing/files"],
            [("silver", "s05_customers_merged")],
            empty=emptied.append,
        )
    assert (session.statements, emptied) == ([], [])


def test_job_arguments(job):
    args = job.parse_args(
        [
            "--catalog=test_reference",
            "--folders=/Volumes/test_reference/landing/files,/Volumes/test_reference/ops/reference_checkpoints/s05_merge",
            "--tables=silver.s05_customers_merged",
        ]
    )
    assert args.catalog == "test_reference"
    assert args.folders == [
        "/Volumes/test_reference/landing/files",
        "/Volumes/test_reference/ops/reference_checkpoints/s05_merge",
    ]
    assert args.tables == [("silver", "s05_customers_merged")]

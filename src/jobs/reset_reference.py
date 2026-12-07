"""Reset job: empty what the reference jobs wrote, so an integration run starts from nothing.

The integration suite (tests/integration) checks exact row counts after seed batch 1 and batch 2,
so it needs a domain that holds no earlier run. Pipeline tables are emptied by a full refresh (the
`reference_reset` job runs one per pipeline after this task). What no pipeline owns is reset here:

- volume folders: the landing files of the seed job, and the checkpoint and schema state of the
  s05 MERGE job. The seed never rewrites a file that exists, and the MERGE job's checkpoint
  remembers every file it read: kept, either would make the next run skip the data it should load.
  The folder itself stays (Terraform owns the landing volume), only its contents go.
- job-written tables (`schema.table`): dropped, and created again by their job on its next run.

Deleting data is safe only in a domain made for it, so the job refuses any catalog other than
`<env>_reference` (synthetic sample data, deployed to dev and test only) and any folder outside
that catalog's volumes, and checks every argument before it deletes anything.
"""

from __future__ import annotations

import argparse
import os
import posixpath
import re
import shutil
from collections.abc import Callable
from typing import Any

from dataplatform.common.config import qualified
from dataplatform.common.logging import get_logger, log_event

_LOG = get_logger("reset_reference")
_REFERENCE_CATALOG = re.compile(r"[a-z][a-z0-9]*_reference")


def check_catalog(catalog: str) -> str:
    """`catalog` when it is a reference catalog (`dev_reference`, `test_reference`)."""
    if not _REFERENCE_CATALOG.fullmatch(catalog):
        raise ValueError(f"this job only resets <env>_reference catalogs, not {catalog!r}")
    return catalog


def check_folder(catalog: str, folder: str) -> str:
    """`folder` normalized, when it lies in a volume of `catalog` (/Volumes/<catalog>/<schema>/<volume>/...)."""
    normalized = posixpath.normpath(folder)
    parts = normalized.split("/")
    # ["", "Volumes", catalog, schema, volume, ...]: normpath has already removed any "..".
    if len(parts) < 5 or parts[:3] != ["", "Volumes", catalog]:
        raise ValueError(f"{folder!r} is not a volume folder of {catalog} (/Volumes/{catalog}/<schema>/<volume>/...)")
    return normalized


def parse_tables(text: str) -> list[tuple[str, str]]:
    """`schema.table,schema.table` as (schema, table) pairs; the catalog comes from --catalog."""
    tables = []
    for name in filter(None, (part.strip() for part in text.split(","))):
        parts = name.split(".")
        if len(parts) != 2 or not all(parts):
            raise ValueError(f"tables are given as schema.table, got {name!r}")
        tables.append((parts[0], parts[1]))
    return tables


def empty_folder(path: str) -> int:
    """Remove everything inside `path` (files and folders) and return how many entries went.

    Volumes are reached through their POSIX path (/Volumes/...), as the seed job writes them.
    """
    if not os.path.isdir(path):
        return 0
    entries = list(os.scandir(path))
    for entry in entries:
        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry.path)
        else:
            os.remove(entry.path)
    return len(entries)


def reset(
    spark: Any,
    catalog: str,
    folders: list[str],
    tables: list[tuple[str, str]],
    *,
    empty: Callable[[str], int] = empty_folder,
) -> None:
    """Drop `tables` and empty `folders`, after checking all of them against `catalog`."""
    check_catalog(catalog)
    checked = [check_folder(catalog, folder) for folder in folders]
    statements = [f"DROP TABLE IF EXISTS {qualified(catalog, schema, table)}" for schema, table in tables]
    for statement in statements:
        spark.sql(statement)
    for folder in checked:
        log_event(_LOG, "folder_emptied", folder=folder, entries=empty(folder))
    log_event(_LOG, "reset_done", catalog=catalog, tables=len(statements), folders=len(checked))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", required=True, help="the reference catalog, <env>_reference")
    parser.add_argument(
        "--folders",
        type=lambda text: [part.strip() for part in text.split(",") if part.strip()],
        default=[],
        help="comma-separated volume folders to empty (/Volumes/<catalog>/<schema>/<volume>/...)",
    )
    parser.add_argument(
        "--tables", type=parse_tables, default=[], help="comma-separated job-written tables to drop, as schema.table"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    from pyspark.sql import SparkSession

    reset(SparkSession.builder.getOrCreate(), args.catalog, args.folders, args.tables)


if __name__ == "__main__":
    main()

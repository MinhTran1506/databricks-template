"""Scenario 2c: incremental extract of one relational table over JDBC into bronze (watermark).

The last resort for relational sources, after Lakeflow Connect (managed CDC or query-based
ingestion) and Lakehouse Federation (s02_relational/README.md). Use it when neither has a
connector for the source, or when an ADF copy activity with a watermark is being replaced as is.

Each run reads the rows whose watermark column (a last-modified timestamp or a rowversion number)
is above the high mark of the previous run, appends them to the bronze table and then stores the
new high mark in `<ops>.jdbc_watermarks`: at-least-once, so the silver built on bronze must keep
the latest row per business key (AUTO CDC, as the template's jdbc pattern does).
The query runs on the source (pushdown); a partitioned read splits it over several connections.
Deletes are invisible to a watermark: use Lakeflow Connect (CDC / change tracking) when they matter.

Compute: a classic job cluster (design §3.1, the documented classic fallback). Serverless reaches
external databases only through Unity Catalog connections; a JDBC URL with credentials from the
secret scope needs classic compute in our network. The alternative is a Unity Catalog JDBC
connection (`CREATE CONNECTION ... TYPE JDBC`, generally available from Databricks Runtime 19):
the job then runs on serverless and no credential reaches the code (s02_relational/README.md).

Credentials: `user` and `password` from the secret scope; for Azure SQL with a service principal,
pass `--option=authentication=ActiveDirectoryServicePrincipal` and store the application ID and
secret under the same two keys. Never put credentials in the JDBC URL or in `--option`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
from collections.abc import Callable
from typing import Any

from pyspark.sql import DataFrame

from dataplatform.common.config import qualified
from dataplatform.common.logging import get_logger, log_event, looks_secret
from dataplatform.ingestion.jdbc.extract import DeltaWatermarkStore, JdbcSource, extract_increment

_LOG = get_logger("jdbc_incremental_extract")
WATERMARK_TABLE = "jdbc_watermarks"
_SECRET_OPTIONS = frozenset({"user", "password"})
# `;password=` (SQL Server), `?password=` / `&password=` (PostgreSQL, MySQL): job parameters are
# visible on the job page, so a URL carrying a password is refused rather than used.
_URL_CREDENTIAL = re.compile(r"(?:^|[;?&:])\s*(?:password|pwd)\s*=", re.IGNORECASE)
_PARTITION_ARGS = ("partition_column", "lower_bound", "upper_bound", "num_partitions")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--bronze-schema", required=True, help="schema of the bronze table")
    parser.add_argument("--ops-schema", required=True, help="schema of the watermark table")
    parser.add_argument("--target-table", required=True, help="bronze table name")
    parser.add_argument("--jdbc-url", required=True, help="JDBC URL without credentials")
    parser.add_argument("--source-table", required=True, help="schema.table on the source")
    parser.add_argument("--watermark-column", required=True)
    parser.add_argument("--kind", choices=("timestamp", "integer"), default="timestamp")
    parser.add_argument("--columns", default="", help="comma-separated source columns (default: all)")
    parser.add_argument("--overlap", type=int, default=0, help="re-read margin: minutes (timestamp) or units (integer)")
    parser.add_argument("--partition-column", help="numeric column for a parallel read")
    parser.add_argument("--lower-bound", type=int)
    parser.add_argument("--upper-bound", type=int)
    parser.add_argument("--num-partitions", type=int, help="connections to the source (keep it modest)")
    parser.add_argument("--option", action="append", default=[], help="non-secret JDBC option key=value")
    parser.add_argument("--source-system", default="erp", help="value of _source_system")
    parser.add_argument("--secret-scope", required=True)
    parser.add_argument("--user-secret", required=True, help="secret key holding the user name")
    parser.add_argument("--password-secret", required=True, help="secret key holding the password")
    parser.add_argument("--run-id", required=True, help="the job run ID, stored as _load_id")
    args = parser.parse_args(argv)
    if _URL_CREDENTIAL.search(args.jdbc_url):
        parser.error("--jdbc-url: credentials come from the secret scope only, never from the URL")
    args.error = parser.error
    return args


def _options(args: argparse.Namespace) -> dict[str, str]:
    options = {}
    for item in args.option:
        key, separator, value = item.partition("=")
        if not separator or not key:
            args.error(f"--option {item!r}: expected key=value")
        if key.lower() in _SECRET_OPTIONS or looks_secret(key):
            args.error(f"--option {key}: credentials come from the secret scope only")
        options[key] = value
    return options


def _partitioning(args: argparse.Namespace) -> tuple[str, int, int, int] | None:
    given = [getattr(args, name) is not None for name in _PARTITION_ARGS]
    if not any(given):
        return None
    if not all(given):
        args.error("a partitioned read needs --partition-column, --lower-bound, --upper-bound and --num-partitions")
    if args.num_partitions < 1 or args.upper_bound < args.lower_bound:
        args.error("need --num-partitions >= 1 and --upper-bound >= --lower-bound")
    return (args.partition_column, args.lower_bound, args.upper_bound, args.num_partitions)


def source_from_args(args: argparse.Namespace) -> JdbcSource:
    overlap = dt.timedelta(minutes=args.overlap) if args.kind == "timestamp" else args.overlap
    return JdbcSource(
        url=args.jdbc_url,
        table=args.source_table,
        watermark_column=args.watermark_column,
        kind=args.kind,
        columns=tuple(c.strip() for c in args.columns.split(",") if c.strip()),
        source_system=args.source_system,
        overlap=overlap or None,
        partitioning=_partitioning(args),
        options=_options(args),
        # The bronze table has one writer, this job: its name keys the high mark (a second product
        # extracting the same source table into its own bronze table keeps its own).
        watermark_key=target_of(args),
    )


def credentials(args: argparse.Namespace, get_secret: Callable[[str, str], str]) -> dict[str, str]:
    return {
        "user": get_secret(args.secret_scope, args.user_secret),
        "password": get_secret(args.secret_scope, args.password_secret),
    }


def target_of(args: argparse.Namespace) -> str:
    return qualified(args.catalog, args.bronze_schema, args.target_table)


def watermark_table_of(args: argparse.Namespace) -> str:
    return qualified(args.catalog, args.ops_schema, WATERMARK_TABLE)


def append_to(spark: Any, target: str) -> Callable[[DataFrame], None]:
    """Writer for one increment: create the bronze table on first use, then append.

    The empty CREATE ... AS SELECT gives the table the increment's columns and CLUSTER BY AUTO
    without reading the source (WHERE false). mergeSchema adds columns the source gained since:
    bronze keeps every source column.
    """

    def write(frame: DataFrame) -> None:
        frame.createOrReplaceTempView("_jdbc_increment")
        spark.sql(f"CREATE TABLE IF NOT EXISTS {target} CLUSTER BY AUTO AS SELECT * FROM _jdbc_increment WHERE false")
        frame.write.mode("append").option("mergeSchema", "true").saveAsTable(target)

    return write


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    from pyspark.sql import SparkSession

    from dataplatform.common.secrets import get_secret

    spark = SparkSession.builder.getOrCreate()
    source, target = source_from_args(args), target_of(args)
    window = extract_increment(
        spark,
        source,
        DeltaWatermarkStore(spark, watermark_table_of(args)),
        append_to(spark, target),
        credentials=credentials(args, get_secret),
        load_id=args.run_id,
    )
    log_event(_LOG, "extract_finished", source=source.key, target=target, window=window and vars(window))


if __name__ == "__main__":
    main()

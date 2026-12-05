"""Stub task used by the resource-library snippets (spark_python_task / for_each examples).

Real products put their task code in their own bundle's src/ folder or in the shared wheel.
Arguments are passed from job parameters, so the same file runs in every environment.
"""

import argparse

from pyspark.sql import SparkSession


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", default=None)
    parser.add_argument("--run-date", default=None)
    parser.add_argument("--region", default=None)
    args = parser.parse_args()

    spark = SparkSession.builder.getOrCreate()
    # Idempotent example: read-only check that the catalog is reachable.
    if args.catalog:
        spark.sql(f"USE CATALOG `{args.catalog}`")
    print(f"example task: catalog={args.catalog} run_date={args.run_date} region={args.region}")


if __name__ == "__main__":
    main()

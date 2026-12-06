"""`rest_api`: a PySpark Python Data Source for paginated JSON APIs, batch and streaming.

    spark.dataSource.register(RestDataSource)
    df = (spark.read.format("rest_api")
          .option("url", "https://api.example.com/v2")          # FILL_ME per source
          .option("path", "/outlets")
          .option("records_path", "data")
          .option("pagination", '{"type": "page_number", "page_size": 500}')
          .option("auth_token", dbutils.secrets.get("<scope>", "<key>"))
          .load())

Streaming (`spark.readStream.format("rest_api")`) reads incrementally: option `incremental_field`
names a record field that only grows (`updated_at` in ISO-8601 UTC, or a sequence number: then set
option `start`, e.g. "0") and `since_param` the query parameter the API filters on. The offset is the highest value seen, kept
in the stream checkpoint, so a restart resumes where it stopped. Records whose value equals the
offset are delivered again with the next batch: two records changed in the same second, one visible
to the API only after the previous fetch, would otherwise lose the second. The duplicates have the
same key and sequence, so a keyed silver (AUTO CDC) absorbs them. A batch starts only when a record
newer than the offset arrives; until then the stream stays where it is.

Without a schema each row is one column `record STRING` holding the raw JSON: bronze keeps the
payload as delivered and silver parses it (`from_json`, `parse_json` to VARIANT). With
`.schema("id STRING, updated_at TIMESTAMP, ...")` top-level fields are mapped by name.

Secrets: pass the token as option `auth_token`. Option keys containing `token` are redacted from
query plans and the Spark UI (`spark.redaction.regex`); never put a key in `url` or `params`.
Status: the Python Data Source API needs DBR 15.4 LTS+ or serverless. Its docs page carried no
release-status label when this was written (2026-12); confirm GA/Preview for your runtime,
especially for the streaming reader, before production use.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterator, Mapping
from typing import Any

from pyspark.sql.datasource import DataSource, DataSourceReader, InputPartition, SimpleDataSourceStreamReader
from pyspark.sql.types import DateType, StringType, StructType, TimestampType

from dataplatform.ingestion.rest.client import RestClient, bearer
from dataplatform.ingestion.rest.pagination import from_config

RAW_SCHEMA = "record STRING"


def _client(options: Mapping[str, str]) -> RestClient:
    if "url" not in options:
        raise ValueError("option 'url' (the API base URL) is required")
    headers = json.loads(options.get("headers", "{}"))
    if options.get("auth_token"):
        headers.update(
            bearer(
                options["auth_token"], options.get("auth_header", "Authorization"), options.get("auth_scheme", "Bearer")
            )
        )
    return RestClient(
        base_url=options["url"],
        headers=headers,
        timeout_seconds=float(options.get("timeout_seconds", 60)),
        max_retries=int(options.get("max_retries", 5)),
        requests_per_second=float(options.get("requests_per_second", 0)),
    )


def _fetch(options: Mapping[str, str], extra_params: Mapping[str, Any] | None = None) -> Iterator[dict[str, Any]]:
    params = {**json.loads(options.get("params", "{}")), **(extra_params or {})}
    paginator = from_config(json.loads(options["pagination"]) if options.get("pagination") else None)
    for page in paginator.pages(_client(options), options.get("path", ""), params, options.get("records_path")):
        yield from page


def _converter(schema: StructType | None):
    """Record (dict) -> tuple in schema order. Raw JSON when the schema is the default."""
    if schema is None or [f.name for f in schema.fields] == ["record"]:
        return lambda record: (json.dumps(record, separators=(",", ":"), sort_keys=True),)

    def value(record: Mapping[str, Any], name: str, data_type) -> Any:
        raw = record.get(name)
        if raw is None:
            return None
        if isinstance(data_type, StringType) and isinstance(raw, dict | list):
            return json.dumps(raw, separators=(",", ":"), sort_keys=True)
        if isinstance(data_type, TimestampType) and isinstance(raw, str):
            return dt.datetime.fromisoformat(raw)  # 3.11+: accepts a trailing Z
        if isinstance(data_type, DateType) and isinstance(raw, str):
            return dt.date.fromisoformat(raw[:10])
        return raw

    fields = [(f.name, f.dataType) for f in schema.fields]
    return lambda record: tuple(value(record, name, data_type) for name, data_type in fields)


def _order(value: Any) -> tuple[int, Any]:
    """Comparable key for incremental values: numbers numerically, everything else as text
    (ISO-8601 UTC timestamps of one format sort correctly as text)."""
    return (0, value) if isinstance(value, int | float) and not isinstance(value, bool) else (1, str(value))


class RestDataSource(DataSource):
    @classmethod
    def name(cls) -> str:
        return "rest_api"

    def schema(self) -> str:
        return RAW_SCHEMA

    def reader(self, schema: StructType) -> DataSourceReader:
        return RestBatchReader(self.options, schema)

    def simpleStreamReader(self, schema: StructType) -> SimpleDataSourceStreamReader:
        return RestStreamReader(self.options, schema)


class RestBatchReader(DataSourceReader):
    """One partition: pages of most APIs must be walked in order (next links, cursors)."""

    def __init__(self, options: Mapping[str, str], schema: StructType | None) -> None:
        self.options = dict(options)
        self.schema = schema

    def read(self, partition: InputPartition | None = None) -> Iterator[tuple]:
        convert = _converter(self.schema)
        for record in _fetch(self.options):
            yield convert(record)


class RestStreamReader(SimpleDataSourceStreamReader):
    """Micro-batches of records whose `incremental_field` is above the last offset."""

    def __init__(self, options: Mapping[str, str], schema: StructType | None) -> None:
        self.options = dict(options)
        self.schema = schema
        for required in ("incremental_field", "since_param"):
            if not self.options.get(required):
                raise ValueError(f"streaming reads need option {required!r}")
        self.field = self.options["incremental_field"]

    def initialOffset(self) -> dict:
        """Option `start`, default 1970-01-01. A number (`"0"`) starts a sequence-number field: a
        number never compares above a text offset, so a numeric field needs a numeric start."""
        start = self.options.get("start", "1970-01-01T00:00:00Z")
        try:
            number = json.loads(start)
        except ValueError:
            return {"since": start}
        return {"since": number if isinstance(number, int | float) and not isinstance(number, bool) else start}

    def _between(self, since: Any, until: Any | None) -> list[dict[str, Any]]:
        # APIs usually filter `>= since`. The boundary records stay: see the module docstring.
        records = []
        for record in _fetch(self.options, {self.options["since_param"]: since}):
            value = record.get(self.field)
            if value is None or _order(value) < _order(since):
                continue
            if until is not None and _order(value) > _order(until):
                continue
            records.append(record)
        return records

    def read(self, start: dict) -> tuple[Iterator[tuple], dict]:
        records = self._between(start["since"], None)
        end = max((r[self.field] for r in records), key=_order, default=start["since"])
        if _order(end) <= _order(start["since"]):
            return iter(()), start  # only records at the offset, already delivered: no new batch
        convert = _converter(self.schema)
        return (convert(r) for r in records), {"since": end}

    def readBetweenOffsets(self, start: dict, end: dict) -> Iterator[tuple]:
        """Replay of a batch after a failure: same window, so the same rows (if the API kept them)."""
        convert = _converter(self.schema)
        return (convert(r) for r in self._between(start["since"], end["since"]))

    def commit(self, end: dict) -> None:
        """Nothing to acknowledge: the API is read-only and the offset lives in the checkpoint."""

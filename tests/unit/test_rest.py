"""dataplatform.ingestion.rest against a local HTTP server: retries, pagination, the data source."""

from __future__ import annotations

import json
import threading
import urllib.parse
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest
from pyspark.sql.types import IntegerType, StringType, StructField, StructType, TimestampType

from dataplatform.ingestion.rest import pagination
from dataplatform.ingestion.rest.client import RestClient, RestError, bearer, redact
from dataplatform.ingestion.rest.datasource import RestDataSource

ITEMS = [{"id": i, "name": f"outlet {i}", "updated_at": f"2026-01-0{i}T00:00:00Z"} for i in range(1, 6)]


class Api(BaseHTTPRequestHandler):
    requests: ClassVar[list[tuple[str, dict, dict]]] = []
    flaky_calls = 0

    def log_message(self, *args):  # keep test output clean
        pass

    def _send(self, status: int, body=None, headers: dict | None = None) -> None:
        payload = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        Api.requests.append((url.path, q, dict(self.headers.items())))
        base = f"http://127.0.0.1:{self.server.server_port}"
        if url.path == "/pages":
            page, size = int(q["page"]), int(q["page_size"])
            return self._send(200, {"data": ITEMS[(page - 1) * size : page * size]})
        if url.path == "/offset":
            start, limit = int(q["offset"]), int(q["limit"])
            return self._send(200, {"items": ITEMS[start : start + limit]})
        if url.path == "/next":
            start = int(q.get("start", 0))
            nxt = f"{base}/next?start={start + 2}" if start + 2 < len(ITEMS) else None
            return self._send(200, {"value": ITEMS[start : start + 2], "@odata.nextLink": nxt})
        if url.path == "/link":
            start = int(q.get("start", 0))
            headers = {"Link": f'<{base}/link?start={start + 2}>; rel="next"'} if start + 2 < len(ITEMS) else {}
            return self._send(200, ITEMS[start : start + 2], headers)
        if url.path == "/cursor":
            start = int(q.get("cursor") or 0)
            nxt = str(start + 2) if start + 2 < len(ITEMS) else None
            return self._send(200, {"results": ITEMS[start : start + 2], "meta": {"next": nxt}})
        if url.path == "/flaky":
            Api.flaky_calls += 1
            if Api.flaky_calls == 1:
                return self._send(429, {"error": "slow down"}, {"Retry-After": "0"})
            if Api.flaky_calls == 2:
                return self._send(503, {"error": "busy"})
            return self._send(200, {"ok": True})
        if url.path == "/updates":
            since = q.get("since", "")
            return self._send(200, {"data": [i for i in ITEMS if i["updated_at"] >= since]})
        return self._send(404, {"error": "no such route"})


@pytest.fixture
def api() -> Iterator[str]:
    Api.requests, Api.flaky_calls = [], 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def _client(base: str, **kwargs) -> RestClient:
    return RestClient(base, sleep=lambda _s: None, **kwargs)


def _all(paginator, base: str, path: str, records_path: str | None) -> list[int]:
    return [r["id"] for page in paginator.pages(_client(base), path, {}, records_path) for r in page]


@pytest.mark.parametrize(
    ("paginator", "path", "records_path"),
    [
        (pagination.PageNumber(page_size=2), "/pages", "data"),
        (pagination.Offset(limit=2), "/offset", "items"),
        (pagination.NextLink(next_path="@odata.nextLink"), "/next", "value"),
        (pagination.NextLink(next_path=None), "/link", None),
        (pagination.Cursor(cursor_path="meta.next"), "/cursor", "results"),
    ],
    ids=["page_number", "offset", "odata_next_link", "link_header", "cursor"],
)
def test_pagination_strategies_read_every_record_once(api, paginator, path, records_path):
    assert _all(paginator, api, path, records_path) == [1, 2, 3, 4, 5]


def test_from_config():
    assert pagination.from_config({"type": "offset", "limit": 50}) == pagination.Offset(limit=50)
    assert pagination.from_config(None) == pagination.NoPagination()
    with pytest.raises(ValueError, match="unknown pagination"):
        pagination.from_config({"type": "scroll"})
    with pytest.raises(ValueError, match="invalid options"):
        pagination.from_config({"type": "offset", "page": 1})


def test_retries_429_and_5xx_then_succeeds(api):
    waits: list[float] = []
    client = RestClient(api, sleep=waits.append, backoff_seconds=0.5)
    assert client.get("/flaky").body == {"ok": True}
    assert len(waits) == 2
    assert waits[0] == 0.0  # Retry-After honoured
    assert 0.4 <= waits[1] <= 1.2  # exponential backoff with jitter


def test_errors_never_leak_query_or_credentials(api):
    client = _client(api, headers=bearer("s3cr3t"), max_retries=0)
    with pytest.raises(RestError) as caught:
        client.get("/missing", {"api_key": "s3cr3t"})
    assert caught.value.status == 404
    assert "s3cr3t" not in str(caught.value) and "api_key" not in str(caught.value)
    assert Api.requests[-1][2]["Authorization"] == "Bearer s3cr3t"
    assert redact("https://user:pw@host:8443/v1/x?key=1") == "https://host:8443/v1/x"


def test_unreachable_host_gives_up_after_retries():
    waits: list[float] = []
    client = RestClient("http://127.0.0.1:9", sleep=waits.append, max_retries=2, timeout_seconds=2)
    with pytest.raises(RestError, match="HTTP error"):
        client.get("/x")
    assert len(waits) == 2


def test_rate_limit_spaces_requests():
    now = [0.0]
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    client = RestClient("http://x", requests_per_second=2, sleep=sleep, clock=lambda: now[0])
    client._throttle()
    client._throttle()
    assert waits == [0.5]


def test_batch_reader_raw_json_and_typed(api):
    options = {
        "url": api,
        "path": "/pages",
        "records_path": "data",
        "pagination": '{"type":"page_number","page_size":2}',
    }
    raw = list(RestDataSource(options).reader(None).read(None))
    assert len(raw) == 5 and json.loads(raw[0][0])["name"] == "outlet 1"

    typed = StructType(
        [
            StructField("id", IntegerType()),
            StructField("updated_at", TimestampType()),
            StructField("missing", StringType()),
        ]
    )
    first = next(iter(RestDataSource(options).reader(typed).read(None)))
    assert first[0] == 1 and first[1].year == 2026 and first[2] is None


def test_stream_reader_offsets(api):
    options = {
        "url": api,
        "path": "/updates",
        "records_path": "data",
        "incremental_field": "updated_at",
        "since_param": "since",
    }
    reader = RestDataSource({**options, "start": "2026-01-02T00:00:00Z"}).simpleStreamReader(None)
    start = reader.initialOffset()
    rows, end = reader.read(start)
    # Records at the offset are delivered again (silver's AUTO CDC absorbs the duplicate): one that
    # became visible after the previous fetch, with the same timestamp, would otherwise be lost.
    assert [json.loads(r[0])["id"] for r in rows] == [2, 3, 4, 5]
    assert end == {"since": "2026-01-05T00:00:00Z"}
    rows, again = reader.read(end)
    assert list(rows) == [] and again == end  # only the boundary record: no new batch, same offset
    replay = [json.loads(r[0])["id"] for r in reader.readBetweenOffsets(start, {"since": "2026-01-04T00:00:00Z"})]
    assert replay == [2, 3, 4]


def test_stream_reader_keeps_a_late_record_with_the_offsets_timestamp(api):
    """Two records changed in the same second, the second visible to the API only after the first fetch."""
    options = {"url": api, "path": "/updates", "records_path": "data", "incremental_field": "updated_at"}
    reader = RestDataSource({**options, "since_param": "since"}).simpleStreamReader(None)
    _, end = reader.read(reader.initialOffset())
    assert end == {"since": "2026-01-05T00:00:00Z"}
    late = [
        {"id": 6, "name": "outlet 6", "updated_at": "2026-01-05T00:00:00Z"},  # same second as the offset
        {"id": 7, "name": "outlet 7", "updated_at": "2026-01-06T00:00:00Z"},
    ]
    ITEMS.extend(late)
    try:
        rows, after = reader.read(end)
        assert [json.loads(r[0])["id"] for r in rows] == [5, 6, 7]
        assert after == {"since": "2026-01-06T00:00:00Z"}
    finally:
        del ITEMS[-len(late) :]
    with pytest.raises(ValueError, match="incremental_field"):
        RestDataSource({"url": api}).simpleStreamReader(None)


def test_registered_data_source_reads_through_spark(spark, api):
    spark.dataSource.register(RestDataSource)
    df = (
        spark.read.format("rest_api")
        .option("url", api)
        .option("path", "/cursor")
        .option("records_path", "results")
        .option("pagination", json.dumps({"type": "cursor", "cursor_path": "meta.next"}))
        .schema("id INT, name STRING")
        .load()
    )
    assert sorted(r.id for r in df.collect()) == [1, 2, 3, 4, 5]


def test_stream_reader_numeric_field_starts_from_a_number(api):
    """A sequence-number field needs a numeric start: numbers never compare above a text offset."""
    options = {"url": api, "path": "/updates", "records_path": "data", "since_param": "since"}
    reader = RestDataSource({**options, "incremental_field": "id", "start": "0"}).simpleStreamReader(None)
    assert reader.initialOffset() == {"since": 0}
    rows, end = reader.read(reader.initialOffset())
    assert [json.loads(r[0])["id"] for r in rows] == [1, 2, 3, 4, 5] and end == {"since": 5}

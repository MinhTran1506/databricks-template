"""Minimal JSON-over-HTTP client with retries, Retry-After, rate limiting and secret-safe errors.

Standard library only (urllib): it runs inside Python Data Source readers on executors and inside
jobs without extra dependencies, and the behaviour that matters for ingestion (which statuses to
retry, how long to wait, what may appear in an error message) stays explicit and testable.
"""

from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})


class RestError(RuntimeError):
    """A request failed for good. The message holds the status and the URL without its query
    string: query parameters and headers often carry API keys, and errors end up in job logs."""

    def __init__(self, status: int | None, url: str, reason: str) -> None:
        self.status = status
        self.url = redact(url)
        super().__init__(f"HTTP {status if status is not None else 'error'} for {self.url}: {reason}")


def redact(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"  # drops user:password@ as well
    return urllib.parse.urlunsplit((parts.scheme, host, parts.path, "", ""))


@dataclass
class Response:
    status: int
    headers: Mapping[str, str]
    body: Any


@dataclass
class RestClient:
    base_url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    timeout_seconds: float = 60.0
    max_retries: int = 5
    backoff_seconds: float = 1.0
    max_backoff_seconds: float = 60.0
    # At most this many requests per second (0 = unlimited). Respect the API's published limits.
    requests_per_second: float = 0.0
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    _last_request: float | None = field(default=None, init=False, repr=False)

    def url_for(self, path_or_url: str, params: Mapping[str, Any] | None = None) -> str:
        url = (
            path_or_url
            if "://" in path_or_url
            else urllib.parse.urljoin(self.base_url.rstrip("/") + "/", path_or_url.lstrip("/"))
        )
        clean = {k: v for k, v in (params or {}).items() if v is not None}
        if not clean:
            return url
        separator = "&" if urllib.parse.urlsplit(url).query else "?"
        return url + separator + urllib.parse.urlencode(clean, doseq=True)

    def get(self, path_or_url: str, params: Mapping[str, Any] | None = None) -> Response:
        url = self.url_for(path_or_url, params)
        attempt = 0
        while True:
            self._throttle()
            request = urllib.request.Request(url, headers={"Accept": "application/json", **self.headers})
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as raw:
                    payload = raw.read()
                    body = json.loads(payload) if payload else None
                    return Response(raw.status, dict(raw.headers.items()), body)
            except urllib.error.HTTPError as error:
                status, retry_after = error.code, error.headers.get("Retry-After") if error.headers else None
                error.close()
                if status not in RETRY_STATUSES or attempt >= self.max_retries:
                    raise RestError(status, url, error.reason or "request failed") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                status, retry_after = None, None
                if attempt >= self.max_retries:
                    raise RestError(None, url, type(error).__name__) from None
            except json.JSONDecodeError:
                raise RestError(200, url, "response is not JSON") from None
            attempt += 1
            self.sleep(self._delay(attempt, retry_after))

    def _delay(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(float(retry_after), self.max_backoff_seconds)  # seconds form; HTTP-date is rare for APIs
            except ValueError:
                pass
        exponential = self.backoff_seconds * 2 ** (attempt - 1)
        return min(exponential, self.max_backoff_seconds) * random.uniform(0.8, 1.2)

    def _throttle(self) -> None:
        if self.requests_per_second <= 0:
            return
        interval = 1.0 / self.requests_per_second
        now = self.clock()
        if self._last_request is not None and now - self._last_request < interval:
            self.sleep(interval - (now - self._last_request))
            now = self.clock()
        self._last_request = now


def bearer(token: str, header: str = "Authorization", scheme: str = "Bearer") -> dict[str, str]:
    """Auth header for a token read from the secret scope. An empty scheme sends the raw key
    (APIs that expect `x-api-key: <key>`)."""
    return {header: f"{scheme} {token}".strip()}

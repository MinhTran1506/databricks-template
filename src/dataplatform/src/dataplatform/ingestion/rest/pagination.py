"""Pagination strategies: how to get from one page of an API to the next.

Each strategy turns (client, path, params) into an iterator of record lists. Pick the one the API
documents; `from_config` builds it from the `pagination:` block of a source definition.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from dataplatform.ingestion.rest.client import RestClient

Records = list[dict[str, Any]]
_LINK_NEXT = re.compile(r'<([^>]+)>\s*;\s*rel="?next"?')


def extract(document: Any, path: str | None) -> Any:
    """Value at a dotted path (`data.items`); None when absent. Empty path = the document."""
    if not path:
        return document
    for part in path.split("."):
        if not isinstance(document, Mapping):
            return None
        document = document.get(part)
    return document


def _records(document: Any, records_path: str | None) -> Records:
    found = extract(document, records_path)
    if found is None:
        return []
    if not isinstance(found, list):
        raise TypeError(f"records_path {records_path!r} does not point to a list")
    return found


@dataclass(frozen=True)
class NoPagination:
    def pages(
        self, client: RestClient, path: str, params: Mapping[str, Any], records_path: str | None
    ) -> Iterator[Records]:
        yield _records(client.get(path, params).body, records_path)


@dataclass(frozen=True)
class PageNumber:
    """`?page=1&page_size=100`, then 2, 3... until a short or empty page."""

    page_param: str = "page"
    size_param: str = "page_size"
    page_size: int = 100
    first_page: int = 1
    max_pages: int = 100_000  # safety stop for APIs that never return a short page

    def pages(
        self, client: RestClient, path: str, params: Mapping[str, Any], records_path: str | None
    ) -> Iterator[Records]:
        for page in range(self.first_page, self.first_page + self.max_pages):
            records = _records(
                client.get(path, {**params, self.page_param: page, self.size_param: self.page_size}).body, records_path
            )
            if records:
                yield records
            if len(records) < self.page_size:
                return


@dataclass(frozen=True)
class Offset:
    """`?offset=0&limit=100`, then offset 100, 200... until a short or empty page."""

    offset_param: str = "offset"
    limit_param: str = "limit"
    limit: int = 100
    max_pages: int = 100_000

    def pages(
        self, client: RestClient, path: str, params: Mapping[str, Any], records_path: str | None
    ) -> Iterator[Records]:
        for page in range(self.max_pages):
            records = _records(
                client.get(path, {**params, self.offset_param: page * self.limit, self.limit_param: self.limit}).body,
                records_path,
            )
            if records:
                yield records
            if len(records) < self.limit:
                return


@dataclass(frozen=True)
class NextLink:
    """The response names the next page's URL: in the body (`next_path`, e.g. `links.next` or
    OData `@odata.nextLink`) or, when next_path is empty, in an RFC 8288 `Link: <...>; rel="next"`
    header. The next URL already carries every parameter."""

    next_path: str | None = "next"
    max_pages: int = 100_000

    def pages(
        self, client: RestClient, path: str, params: Mapping[str, Any], records_path: str | None
    ) -> Iterator[Records]:
        url: str | None = client.url_for(path, params)
        for _ in range(self.max_pages):
            if not url:
                return
            response = client.get(url)
            records = _records(response.body, records_path)
            if records:
                yield records
            url = self._next(response.body, response.headers)

    def _next(self, body: Any, headers: Mapping[str, str]) -> str | None:
        if self.next_path:
            if self.next_path.startswith("@"):  # OData keys contain dots: look them up whole
                value = body.get(self.next_path) if isinstance(body, Mapping) else None
            else:
                value = extract(body, self.next_path)
            return value or None
        link = next((v for k, v in headers.items() if k.lower() == "link"), "")
        match = _LINK_NEXT.search(link)
        return match.group(1) if match else None


@dataclass(frozen=True)
class Cursor:
    """`?cursor=<token>`: each response returns the token for the next page (`cursor_path`)."""

    cursor_param: str = "cursor"
    cursor_path: str = "next_cursor"
    max_pages: int = 100_000

    def pages(
        self, client: RestClient, path: str, params: Mapping[str, Any], records_path: str | None
    ) -> Iterator[Records]:
        cursor = None
        for _ in range(self.max_pages):
            body = client.get(path, {**params, self.cursor_param: cursor}).body
            records = _records(body, records_path)
            if records:
                yield records
            cursor = extract(body, self.cursor_path)
            if not cursor:
                return


Paginator = NoPagination | PageNumber | Offset | NextLink | Cursor
_STRATEGIES: dict[str, type] = {
    "none": NoPagination,
    "page_number": PageNumber,
    "offset": Offset,
    "next_link": NextLink,
    "cursor": Cursor,
}


def from_config(config: Mapping[str, Any] | None) -> Paginator:
    """`{"type": "page_number", "page_size": 500}` -> PageNumber(page_size=500)."""
    config = dict(config or {"type": "none"})
    kind = config.pop("type", "none")
    if kind not in _STRATEGIES:
        raise ValueError(f"unknown pagination type {kind!r}; expected one of {sorted(_STRATEGIES)}")
    try:
        return _STRATEGIES[kind](**config)
    except TypeError as error:
        raise ValueError(f"invalid options for pagination {kind!r}: {error}") from None

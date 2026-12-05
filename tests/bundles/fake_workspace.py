"""In-process fake of the few Databricks workspace APIs that `databricks bundle validate` calls.

Why: validation needs a workspace (current user, warehouse lookups, the bundle's file path), but
CI for pull requests should not need network access to a private workspace, and template tests must
run on a laptop. Anything not listed here returns 404, so a new CLI call shows up as a test failure
instead of passing silently.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar
from urllib.parse import parse_qs, urlparse

CURRENT_USER = {
    "id": "1000000000000001",
    "userName": "dev.user@example.com",
    "displayName": "Dev User",
    "active": True,
    "emails": [{"value": "dev.user@example.com", "primary": True}],
    "groups": [],
}

# Warehouse names follow Terraform layer 30: <env>-etl (bundles look them up) and <env>-adhoc.
WAREHOUSES = [
    {"id": f"0000000000{i:06d}", "name": f"{env}-{kind}"}
    for i, (env, kind) in enumerate((e, k) for e in ("dev", "test", "prod") for k in ("etl", "adhoc"))
]

# Cluster policy names follow Terraform layer 30 tfvars (identical in every environment).
CLUSTER_POLICIES = [
    {"policy_id": f"POLICY{i:012d}", "name": n}
    for i, n in enumerate(["job-classic", "interactive-dedicated", "lakeflow-connect-gateway"])
]


class _Handler(BaseHTTPRequestHandler):
    requests: ClassVar[list[str]] = []

    def log_message(self, *_args) -> None:  # keep pytest output clean
        pass

    def _send(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _route(self) -> None:
        url = urlparse(self.path)
        _Handler.requests.append(f"{self.command} {url.path}")
        if url.path.endswith("/scim/v2/Me"):
            return self._send(200, CURRENT_USER)
        if url.path == "/api/2.0/sql/warehouses":
            return self._send(200, {"warehouses": WAREHOUSES})
        if url.path == "/api/2.0/policies/clusters/list":
            return self._send(200, {"policies": CLUSTER_POLICIES, "total_count": len(CLUSTER_POLICIES)})
        if url.path == "/api/2.0/workspace/get-status":
            path = parse_qs(url.query).get("path", ["/"])[0]
            return self._send(200, {"object_type": "DIRECTORY", "path": path, "object_id": 1})
        if url.path == "/api/2.0/workspace/mkdirs":
            return self._send(200, {})
        if self.command == "GET" and url.path.startswith("/api/2.0/permissions/directories/"):
            # validate compares top-level permissions with the bundle root folder's ACL.
            object_id = url.path.rsplit("/", 1)[-1]
            return self._send(200, {"object_id": f"/directories/{object_id}", "object_type": "directory"})
        return self._send(404, {"error_code": "NOT_FOUND", "message": f"fake workspace: {url.path} not implemented"})

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _route


def serve() -> tuple[str, Callable[[], None]]:
    """Start the fake on a free local port. Returns (base URL, stop function)."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def stop() -> None:
        server.shutdown()
        server.server_close()

    return f"http://127.0.0.1:{server.server_address[1]}", stop

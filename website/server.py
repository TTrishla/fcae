"""FCAE website (local): pages with Superset dashboards embedded.

The browser never sees a Superset password. It asks this server for a guest token; the server
logs in to Superset, finds the dashboard's embed id and asks Superset for a short-lived token
limited to that one dashboard (read-only role "FCAE Embedded").

Usage: make website   (or make up to start Cube, Superset and the website together)
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SUPERSET_API = os.environ.get("SUPERSET_URL", "http://127.0.0.1:8088")         # server -> Superset
SUPERSET_PUBLIC = os.environ.get("SUPERSET_PUBLIC_URL", "http://localhost:8088")  # browser -> Superset
HOST, PORT = "127.0.0.1", int(os.environ.get("WEBSITE_PORT", "3000"))
DASHBOARDS = {"data-foundation-summary"}  # slugs the website may embed

STATIC = {  # URL path -> (file, content type). Only these files are served.
    "/": (ROOT / "index.html", "text/html; charset=utf-8"),
    "/embedded-sdk.js": (ROOT / "node_modules/@superset-ui/embedded-sdk/bundle/index.js",
                         "text/javascript; charset=utf-8"),
}


class SupersetClient:
    """Logged-in session against the Superset API (JWT plus the CSRF token that POSTs need)."""

    def __init__(self, base: str = SUPERSET_API) -> None:
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        self.headers: dict[str, str] = {"Content-Type": "application/json", "Referer": base}
        login = self.call("/api/v1/security/login", {
            "username": os.environ["SUPERSET_ADMIN_USER"], "password": os.environ["SUPERSET_ADMIN_PASSWORD"],
            "provider": "db", "refresh": False})
        self.headers["Authorization"] = f"Bearer {login['access_token']}"
        self.headers["X-CSRFToken"] = self.call("/api/v1/security/csrf_token/")["result"]

    def call(self, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers=self.headers)
        with self.opener.open(req, timeout=30) as resp:
            return json.load(resp)


def guest_token(slug: str, client_factory: Any = SupersetClient) -> dict[str, str]:
    if slug not in DASHBOARDS:
        raise KeyError(slug)
    client = client_factory()
    embed_id = client.call(f"/api/v1/dashboard/{slug}/embedded")["result"]["uuid"]
    token = client.call("/api/v1/security/guest_token/", {
        "user": {"username": "fcae-website", "first_name": "FCAE", "last_name": "Website"},
        "resources": [{"type": "dashboard", "id": embed_id}], "rls": []})["token"]
    return {"token": token, "dashboardId": embed_id, "supersetUrl": SUPERSET_PUBLIC}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        url = urllib.parse.urlparse(self.path)
        if url.path == "/api/guest-token":
            slug = urllib.parse.parse_qs(url.query).get("dashboard", [""])[0]
            try:
                self.send(200, json.dumps(guest_token(slug)).encode(), "application/json")
            except KeyError:
                self.send(404, b'{"error": "unknown dashboard"}', "application/json")
            except OSError as exc:  # Superset down or refused
                self.send(502, json.dumps({"error": f"Superset not reachable: {exc}"}).encode(), "application/json")
            return
        if url.path in STATIC and STATIC[url.path][0].exists():
            path, kind = STATIC[url.path]
            self.send(200, path.read_bytes(), kind)
            return
        self.send(404, b"Not found", "text/plain")

    def send(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    print(f"FCAE website on http://localhost:{PORT} (Superset: {SUPERSET_PUBLIC})")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()

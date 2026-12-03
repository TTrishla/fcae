"""Website server: serves only its own files and hands out guest tokens for known dashboards only."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from website import server


class FakeSuperset:
    """Stands in for SupersetClient: records calls, returns an embed id and a token."""
    calls: list[tuple[str, dict | None]] = []

    def call(self, path: str, body: dict | None = None) -> dict:
        FakeSuperset.calls.append((path, body))
        if path.endswith("/embedded"):
            return {"result": {"uuid": "embed-123"}}
        return {"token": "guest-abc"}


def test_guest_token_is_limited_to_the_dashboard() -> None:
    FakeSuperset.calls = []
    result = server.guest_token("data-foundation-summary", client_factory=FakeSuperset)
    assert result == {"token": "guest-abc", "dashboardId": "embed-123", "supersetUrl": server.SUPERSET_PUBLIC}
    path, body = FakeSuperset.calls[-1]
    assert path == "/api/v1/security/guest_token/"
    assert body["resources"] == [{"type": "dashboard", "id": "embed-123"}]


def test_unknown_dashboard_is_refused() -> None:
    with pytest.raises(KeyError):
        server.guest_token("someone-elses-dashboard", client_factory=FakeSuperset)


def fake_guest_token(slug: str) -> dict[str, str]:
    if slug not in server.DASHBOARDS:
        raise KeyError(slug)
    return {"token": "t", "dashboardId": "d", "supersetUrl": "s"}


@pytest.fixture()
def site(monkeypatch):
    monkeypatch.setattr(server, "guest_token", fake_guest_token)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def get(url: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_pages_and_routes(site) -> None:
    status, body = get(site + "/")
    assert status == 200 and b"Data Foundation Summary" in body
    status, body = get(site + "/api/guest-token?dashboard=data-foundation-summary")
    assert status == 200 and json.loads(body)["token"] == "t"
    assert get(site + "/api/guest-token?dashboard=other")[0] == 404


def test_customer_atlas_page(site) -> None:
    status, body = get(site + "/customer-atlas")
    assert status == 200
    assert b"Customer Atlas: where customers are" in body and b'"customer-atlas-geography"' in body
    assert b'href="/customer-atlas" aria-current="page"' in body and b"{{" not in body
    status, body = get(site + "/api/guest-token?dashboard=customer-atlas-geography")
    assert status == 200


def test_only_listed_files_are_served(site) -> None:
    for path in ["/server.py", "/../README.md", "/package.json", "/node_modules/"]:
        assert get(site + path)[0] == 404, path

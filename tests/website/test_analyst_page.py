"""The Growth Analyst page: on the local site, off the public one, and careful about who can spend API money."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from website import server


@pytest.fixture()
def site():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def post(site: str, body: bytes, kind: str = "application/json") -> tuple[int, dict]:
    req = urllib.request.Request(site + "/api/analyst", data=body, headers={"Content-Type": kind})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_answers_and_refusals(site, monkeypatch) -> None:
    monkeypatch.setattr(server, "ask", lambda q: {"answer": q})
    assert post(site, b'{"question": "Where?"}') == (200, {"answer": "Where?"})
    assert post(site, b'{"question": "Where?"}', "text/plain")[0] == 415  # what another website could send
    for bad in (b"not json", b"[]", b'{"question": 5}', b'{"question": "' + b"x" * 10_001 + b'"}'):
        assert post(site, bad)[0] == 400


def test_one_question_at_a_time_and_errors_release_it(site, monkeypatch) -> None:
    def fail(_: str) -> dict:
        raise RuntimeError("private detail")
    monkeypatch.setattr(server, "ask", fail)
    with server.ANALYST_BUSY:
        assert post(site, b'{"question": "Where?"}')[0] == 429
    status, body = post(site, b'{"question": "Where?"}')
    assert status == 502 and "private detail" not in body["error"]
    assert not server.ANALYST_BUSY.locked()


def test_public_site_leaves_the_analyst_out() -> None:
    assert "/analyst" in server.render_page("/expansion/partners")
    assert "/analyst" not in server.render_page("/expansion/partners", static=True)

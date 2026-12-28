"""The hosted Growth Analyst: serves nothing but the analyst, limits what visitors can spend and keeps secrets in.
No model call is made: ask() is replaced."""
from __future__ import annotations

import http.client
import json
import re
import socket
import threading
import time
from pathlib import Path
from typing import Any, Iterator

import pytest

from ai.growth_analyst.agent import AnalystError
from website import hosted, server

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = "https://example.org/fcae/"
CONFIG = {"public_site": PUBLIC, "questions_per_visitor_per_hour": 2, "questions_per_day": 3, "questions_at_once": 1,
          "day_starts_utc_hour": 8, "trusted_proxies": 1}


class Site:
    def __init__(self, **changes: Any) -> None:
        self.now = 1_000_000.0
        self.httpd = hosted.make_server("127.0.0.1", 0, CONFIG | changes, clock=lambda: self.now)
        self.limits = self.httpd.RequestHandlerClass.limits
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def call(self, method: str, path: str, body: bytes | None = None, **headers: str) -> tuple[int, bytes, Any]:
        con = http.client.HTTPConnection(*self.httpd.server_address, timeout=10)
        con.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        reply = con.getresponse()
        return reply.status, reply.read(), reply.headers

    def ask(self, question: Any = "Where?", ip: str = "203.0.113.1") -> tuple[int, dict[str, Any]]:
        status, body, _ = self.call("POST", "/api/analyst", json.dumps({"question": question}).encode(),
                                    Content_Type="application/json", X_Forwarded_For=ip)
        return status, json.loads(body)


@pytest.fixture()
def site(monkeypatch) -> Iterator[Site]:
    monkeypatch.setattr(server, "ask", lambda q: {"answer": q})
    s = Site()
    yield s
    s.httpd.shutdown()
    s.httpd.server_close()


def test_only_the_analyst_is_served(site) -> None:
    for path in ("/", "/analyst", "/healthz"):
        status, body, _ = site.call("GET", path)
        head = site.call("HEAD", path)
        assert status == head[0] == 200 and head[1] == b"" and int(head[2]["Content-Length"]) == len(body) > 0
    others = [p for p in server.PAGES if p not in ("/", "/analyst")] + list(server.STATIC)
    for path in others + ["/api/guest-token?dashboard=expansion-goal", "/../config/ai.yaml", "/.env"]:
        status, body, _ = site.call("GET", path)
        assert status == 404 and json.loads(body)["error"], path
    for method, path in (("POST", "/api/check?sample=1"), ("POST", "/healthz"), ("PUT", "/api/analyst")):
        status, body, _ = site.call(method, path, b"{}")
        assert status in (404, 501) and json.loads(body)["error"], (method, path)


def test_a_broken_request_gets_a_readable_error(site) -> None:
    with socket.create_connection(site.httpd.server_address, timeout=5) as con:
        con.sendall(b"GET / HTTP/9.x\r\n\r\n")
        reply = b"".join(iter(lambda: con.recv(4096), b""))
    assert b" 400 " in reply and b"could not be read" in reply


def test_menu_links_go_to_the_public_site(site) -> None:
    text = site.call("GET", "/")[1].decode()
    links = re.findall(r'<a [^>]*href="([^"]*)"', text)
    assert f"{PUBLIC}approval" in links and "/analyst" in links
    assert [x for x in links if x.startswith("/")] == ["/analyst"]
    assert "{{" not in text


def test_answers_and_bad_requests(site) -> None:
    assert site.ask() == (200, {"answer": "Where?"})
    for question in (" ", "x" * 501, 5, None):
        assert site.ask(question)[0] == 400
    deep = b'{"question": ' + b"[" * 9000
    for body, kind in ((b"no", "application/json"), (deep, "application/json"), (b'{"question": "a"}', "text/plain")):
        status, reply, _ = site.call("POST", "/api/analyst", body, Content_Type=kind)
        assert status in (400, 415) and json.loads(reply)["error"]
    assert site.limits.today == 1  # only the real question counted


def test_a_long_answer_outlives_the_request_timeout(site, monkeypatch) -> None:
    monkeypatch.setattr(site.httpd.RequestHandlerClass, "timeout", 0.3)
    monkeypatch.setattr(server, "ask", lambda q: time.sleep(1) or {"answer": q})
    assert site.ask()[0] == 200


def test_visitor_and_daily_limits(site) -> None:
    assert [site.ask()[0] for _ in range(3)] == [200, 200, 429]
    assert "60 minutes" in site.ask()[1]["error"]
    assert site.ask(ip="1.2.3.4, 203.0.113.1")[0] == 429  # a made-up entry on the left does not help
    assert site.ask(ip="203.0.113.2")[0] == 200
    status, body = site.ask(ip="203.0.113.3")
    assert status == 429 and "today" in body["error"]
    site.now += hosted.DAY
    assert site.ask()[0] == 200 and list(site.limits.asked) == ["203.0.113.1"]  # old visitors are forgotten


def test_hour_window_slides() -> None:
    now = [0.0]
    limits = hosted.Limits(CONFIG | {"questions_at_once": 9, "questions_per_day": 99}, lambda: now[0])
    for minute, allowed in ((0, True), (30, True), (59, False), (60, True), (61, False), (90, True)):
        now[0] = minute * 60
        assert (limits.start("a") is None) == allowed, minute


def test_the_day_starts_when_the_quota_does() -> None:
    now = [100 * hosted.DAY + 7.9 * hosted.HOUR]
    limits = hosted.Limits(CONFIG | {"questions_at_once": 9, "questions_per_day": 1}, lambda: now[0])
    assert limits.start("a") is None and "08:00 UTC" in limits.start("b")
    now[0] += 0.2 * hosted.HOUR
    assert limits.start("b") is None


def test_questions_at_once_and_failures_release_the_place(site, monkeypatch) -> None:
    started, finish = threading.Event(), threading.Event()

    def slow(_: str) -> dict:
        started.set()
        finish.wait(10)
        raise RuntimeError("private detail")
    monkeypatch.setattr(server, "ask", slow)
    first: list = []
    worker = threading.Thread(target=lambda: first.append(site.ask()))
    worker.start()
    assert started.wait(5)
    status, body = site.ask(ip="203.0.113.2")
    assert status == 429 and "busy" in body["error"] and site.limits.today == 1
    assert site.call("GET", "/healthz")[0] == 200  # still answers while a question runs
    finish.set()
    worker.join()
    assert first[0][0] == 502 and "private" not in first[0][1]["error"] and site.limits.running == 0
    assert site.limits.today == 1  # a failed question may have cost money, so it still counts


def test_a_visitor_who_leaves_gives_the_place_back(site, monkeypatch) -> None:
    started, finish = threading.Event(), threading.Event()
    monkeypatch.setattr(server, "ask", lambda q: (started.set(), finish.wait(10), {"answer": q})[2])
    body = b'{"question": "Where?"}'
    with socket.create_connection(site.httpd.server_address, timeout=5) as con:
        con.sendall(b"POST /api/analyst HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                    b"Content-Length: %d\r\n\r\n" % len(body) + body)
        assert started.wait(5)
    assert site.limits.running == 1  # the question itself cannot be stopped
    finish.set()
    for _ in range(100):
        if not site.limits.running:
            break
        time.sleep(0.05)
    assert site.limits.running == 0 and site.ask(ip="203.0.113.2")[0] == 200


@pytest.mark.parametrize("peer, forwarded, proxies, expected", [
    ("10.0.0.1", "", 1, "10.0.0.1"),
    ("10.0.0.1", "9.9.9.9, 203.0.113.7", 1, "203.0.113.7"),
    ("10.0.0.1", "9.9.9.9, 203.0.113.7, 172.16.0.1", 2, "203.0.113.7"),
    ("10.0.0.1", "203.0.113.7", 2, "10.0.0.1"),           # did not come through the expected proxies
    ("10.0.0.1", "203.0.113.7", 0, "10.0.0.1"),           # no proxy: the header is never believed
    ("10.0.0.1", "<script>", 1, "10.0.0.1"),
    ("10.0.0.1", "2001:db8:1:2:aaaa::1", 1, "2001:db8:1:2::/64"),
    ("::ffff:10.0.0.1", "", 1, "10.0.0.1"),
])
def test_visitor(peer, forwarded, proxies, expected) -> None:
    assert hosted.visitor(peer, forwarded, proxies) == expected


class ApiError(Exception):
    """Stands in for the model SDK's errors, which carry the HTTP status as code or status_code."""

    def __init__(self, text: str, **status: int) -> None:
        super().__init__(text)
        self.__dict__.update(status)


def test_key_and_addresses_stay_out_of_replies_and_the_log(site, monkeypatch, capfd) -> None:
    key = "test-key-not-real"
    monkeypatch.setenv("GEMINI_API_KEY", key)
    texts = []
    for n, exc in enumerate((ApiError(key, code=403), ApiError(key, status_code=429), RuntimeError(key))):
        def fail(_: str, exc: Exception = exc) -> dict:
            raise exc
        monkeypatch.setattr(server, "ask", fail)
        status, body = site.ask(f"secret question {key}", ip=f"203.0.113.{n + 1}")
        assert status == 502
        texts.append(body["error"])
    log = "".join(capfd.readouterr())
    assert "quota" in texts[1] and texts[0] == texts[2] == "The analyst is not available right now. Try again later."
    assert "ApiError 403" in log and "ApiError 429" in log and "entries: 1" in log
    assert key not in log and "secret question" not in log and "203.0.113" not in log and "Traceback" not in log


def test_team_messages_are_passed_on(site, monkeypatch) -> None:
    def fail(_: str) -> dict:
        raise AnalystError("Try a more specific question.")
    monkeypatch.setattr(server, "ask", fail)
    assert site.ask() == (502, {"error": "Try a more specific question."})


def test_a_missing_or_broken_key_stops_the_start(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="not set"):
        hosted.main()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key\n")
    with pytest.raises(SystemExit) as stopped:
        hosted.main()
    assert "test-key" not in str(stopped.value)


def test_settings(monkeypatch) -> None:
    monkeypatch.setenv("TRUSTED_PROXIES", "3")
    cfg = hosted.load_hosting()
    assert cfg["trusted_proxies"] == 3 and cfg["public_site"] == "https://ttrishla.github.io/fcae/"
    assert cfg["questions_per_visitor_per_hour"] <= cfg["questions_per_day"]


def test_image_files() -> None:
    """Docker is not run here: check what can be read from the files."""
    docker, makefile = (ROOT / "Dockerfile").read_text(), (ROOT / "Makefile").read_text()
    steps = re.search(r"^foodhub: (.*)$", makefile, re.M).group(1).split()
    modules = [re.search(rf"^{s}:.*\n\t\$\(PY\) -m (\S+)", makefile, re.M).group(1) for s in steps]
    assert re.findall(r"python -m (\S+)", docker) == modules  # the image builds the figures as make foodhub does
    assert docker.index("USER 1000") < docker.index("CMD") and "@sha256:" in docker and "--require-hashes" in docker
    assert "GEMINI_API_KEY" not in "".join(x for x in docker.splitlines() if not x.startswith("#"))
    ignore = [x for x in (ROOT / ".dockerignore").read_text().splitlines() if x and not x.startswith("#")]
    allowed = {x[1:] for x in ignore if x.startswith("!")}
    assert ignore[0] == "*" and "**/.env*" in ignore
    assert allowed == {"requirements.lock", "ai", "config", "pipelines", "sql", "website", "data/__init__.py",
                       "data/synthetic"}
    lock = (ROOT / "requirements.lock").read_text()
    for pin in (ROOT / "requirements.txt").read_text().split():
        assert f"\n{pin} " in "\n" + lock, f"{pin}: run make lock"

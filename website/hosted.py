"""The hosted Growth Analyst: only the /analyst page, POST /api/analyst and /healthz, for a public web address.

Nothing else of website/server.py is reachable here (no Superset token, no file upload); menu links go to the public
static site. Every question uses up the free Gemini quota, so questions are limited per visitor, per day and at the
same time (config/ai.yaml, hosting). Counts are kept in memory and start again when the app restarts. The final guard
is a key from a project without billing: it cannot be charged. See docs/build/step-06-hosting.md.

Environment: GEMINI_API_KEY (required), HOST, PORT, TRUSTED_PROXIES.   Usage: python -m website.hosted
"""
from __future__ import annotations

import ipaddress
import json
import math
import os
import signal
import sys
import threading
import time
import urllib.parse
from collections import deque
from http.server import ThreadingHTTPServer
from typing import Any, Callable

import yaml

from ai.growth_analyst.agent import AnalystError
from ai.growth_analyst.data import AI_CONFIG, GrowthData, load_ai_config
from website import server

HOUR, DAY = 3600, 86400


def load_hosting() -> dict[str, Any]:
    cfg = yaml.safe_load(AI_CONFIG.read_text())["hosting"]
    if cfg["day_starts_utc_hour"] not in range(24):
        raise ValueError("config/ai.yaml: hosting.day_starts_utc_hour must be 0 to 23")
    cfg["trusted_proxies"] = int(os.environ.get("TRUSTED_PROXIES") or cfg["trusted_proxies"])
    for key in ("questions_per_visitor_per_hour", "questions_per_day", "questions_at_once"):
        if not isinstance(cfg[key], int) or cfg[key] < 1:
            raise ValueError(f"config/ai.yaml: hosting.{key} must be a whole number of 1 or more")
    if not (cfg["public_site"].startswith("https://") and cfg["public_site"].endswith("/")):
        raise ValueError("config/ai.yaml: hosting.public_site must start with https:// and end with /")
    return cfg


def visitor(peer: str, forwarded: str, proxies: int) -> str:
    """Who is asking: the address the outermost trusted proxy saw, counted from the right of X-Forwarded-For (a visitor
    can only add entries on the left). Without a usable entry, the connection's own address."""
    entries = [e.strip() for e in forwarded.split(",") if e.strip()]
    for text in ([entries[-proxies]] if 0 < proxies <= len(entries) else []) + [peer]:
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            continue
        if address.version == 6:
            if address.ipv4_mapped:
                return str(address.ipv4_mapped)
            return str(ipaddress.ip_network((address, 64), strict=False))  # one home or phone has a whole /64
        return str(address)
    return "unknown"


class Limits:
    """Questions per visitor per hour, per day and at once. A question counts when it starts, even if it fails."""

    def __init__(self, cfg: dict[str, Any], clock: Callable[[], float] = time.time) -> None:
        self.per_visitor, self.per_day = cfg["questions_per_visitor_per_hour"], cfg["questions_per_day"]
        self.at_once, self.clock = cfg["questions_at_once"], clock
        self.day_starts = cfg["day_starts_utc_hour"]
        self.lock = threading.Lock()
        self.asked: dict[str, deque[float]] = {}  # visitor -> start times in the last hour
        self.day, self.today, self.running = 0, 0, 0

    def start(self, who: str) -> str | None:
        """Count a question and let it start, or return why it cannot."""
        with self.lock:
            now = self.clock()
            day = int((now - self.day_starts * HOUR) // DAY)
            if day != self.day:
                self.day, self.today = day, 0
            for name, times in list(self.asked.items()):
                while times and times[0] <= now - HOUR:
                    times.popleft()
                if not times:
                    del self.asked[name]
            mine = self.asked.get(who, ())
            if len(mine) >= self.per_visitor:
                wait = max(1, math.ceil((mine[0] + HOUR - now) / 60))
                return (f"You have reached the limit of {self.per_visitor} questions an hour. "
                        f"Try again in {wait} minute{'s' if wait > 1 else ''}.")
            if self.today >= self.per_day:
                return ("The analyst has reached its limit of questions for today. "
                        f"Try again after {self.day_starts:02d}:00 UTC.")
            if self.running >= self.at_once:
                return "The analyst is busy with another question. Try again in a few minutes."
            self.asked.setdefault(who, deque()).append(now)
            self.today += 1
            self.running += 1
            return None

    def finish(self) -> None:
        with self.lock:
            self.running -= 1


class HostedHandler(server.Handler):
    limits: Limits  # set by make_server
    proxies: int
    page: bytes
    timeout = 30  # seconds a visitor may take to send a request
    server_version, sys_version = "FCAE", ""

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/analyst"):
            self.send(200, self.page, "text/html; charset=utf-8")
        elif path == "/healthz":
            self.send(200, b'{"status": "ok"}', "application/json")
        else:
            self.send_error(404)

    do_HEAD = do_GET  # noqa: N815 - send() leaves the body out

    def do_POST(self) -> None:  # noqa: N802
        if urllib.parse.urlparse(self.path).path == "/api/analyst":
            self.analyst()
        else:
            self.send_error(404)

    def admit(self, question: str) -> tuple[int, str] | None:
        forwarded = ",".join(self.headers.get_all("X-Forwarded-For") or [])
        entries = len([e for e in forwarded.split(",") if e.strip()])
        longest = load_ai_config()["max_question_chars"]
        if not question.strip():
            refused = 400, "Ask a question first."
        elif len(question.strip()) > longest:
            refused = 400, f"Keep the question under {longest} characters."
        else:
            why = self.limits.start(visitor(self.client_address[0], forwarded, self.proxies))
            refused = (429, why) if why else None
        # The number of entries tells the owner what to set TRUSTED_PROXIES to. No address is logged.
        self.log_message("question %s; %d of %d today; X-Forwarded-For entries: %d",
                         f"refused ({refused[0]})" if refused else "started", self.limits.today, self.limits.per_day,
                         entries)
        return refused

    def release(self) -> None:
        self.limits.finish()

    def problem(self, exc: Exception) -> str:
        """Visitors cannot fix a key or a bill, so they get a plain sentence; the log gets the kind of error only."""
        status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
        status = status if isinstance(status, int) else ""
        self.log_message("question failed: %s %s", type(exc).__name__, status)
        if isinstance(exc, AnalystError):
            return str(exc)
        if status == 429:
            return "The analyst has used its free quota for now. Try again in a few minutes, or tomorrow."
        return "The analyst is not available right now. Try again later."

    def send(self, status: int, body: bytes, kind: str) -> None:
        try:
            super().send(status, body, kind)
        except ConnectionError:  # the visitor left before the answer was ready
            self.close_connection = True

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        super().end_headers()

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Every error is JSON with a readable sentence, also those http.server raises itself."""
        text = "This page does not exist." if code == 404 else "The request could not be read."
        self.command = getattr(self, "command", None) or "GET"  # unset when the request line itself is broken
        self.path = getattr(self, "path", "")
        self.request_version = "HTTP/1.0"  # else http.server leaves out the status line
        self.close_connection = True
        self.send(code, json.dumps({"error": text}).encode(), "application/json")

    def log_request(self, code: Any = "-", size: Any = "-") -> None:
        if self.path != "/healthz":  # the host asks every few seconds
            super().log_request(code, size)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - no visitor address in the log
        line = (format % args).translate(self._control_char_table)
        print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), line, file=sys.stderr, flush=True)


def hosted_page(public_site: str) -> bytes:
    """The analyst page with every other link going to the public site."""
    text = server.render_page("/analyst", base=public_site)
    return text.replace(f'href="{public_site}analyst"', 'href="/analyst"').encode()


def make_server(host: str, port: int, cfg: dict[str, Any] | None = None,
                clock: Callable[[], float] = time.time) -> ThreadingHTTPServer:
    cfg = cfg or load_hosting()
    handler = type("Handler", (HostedHandler,), {"limits": Limits(cfg, clock), "proxies": cfg["trusted_proxies"],
                                                 "page": hosted_page(cfg["public_site"])})
    return ThreadingHTTPServer((host, port), handler)


def check_key() -> None:
    """Stop at the start, not at the first question. The message never contains the key."""
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise SystemExit("GEMINI_API_KEY is not set. Add it as a secret on the host.")
    if any(c.isspace() for c in key):
        raise SystemExit("GEMINI_API_KEY contains a space or line break. Paste it again.")


def main() -> None:
    check_key()
    GrowthData()  # fails here if the figures were not built
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8080"))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # hosts stop a container this way
    httpd = make_server(host, port)
    print(f"Growth Analyst on {host}:{port}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()

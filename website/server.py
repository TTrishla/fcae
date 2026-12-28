"""FCAE website (local): the page flow (home, check your data, Data Foundation, Customer Atlas, Industry
Analysis, Expansion Blueprint) with Superset dashboards embedded and an instant data check for uploaded files.

The browser never sees a Superset password. It asks this server for a guest token; the server
logs in to Superset, finds the dashboard's embed id and asks Superset for a short-lived token
limited to that one dashboard (read-only role "FCAE Embedded").

Usage: make website   (or make up to start Cube, Superset and the website together)
"""
from __future__ import annotations

import html
import json
import os
import re
import tempfile
import threading
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from ai.growth_analyst.agent import ask, explain
from ai.growth_analyst.data import load_ai_config
from pipelines.check.upload import check_file
from pipelines.approval import form
from pipelines.common.config import home_story_file, load_clients, load_settings, website_export_file
from website.story.home import PAGES as STORY_PAGES, STORY_BACK, render as render_story

ROOT = Path(__file__).resolve().parent
SUPERSET_API = os.environ.get("SUPERSET_URL", "http://127.0.0.1:8088")         # server -> Superset
SUPERSET_PUBLIC = os.environ.get("SUPERSET_PUBLIC_URL", "http://localhost:8088")  # browser -> Superset
HOST, PORT = "127.0.0.1", int(os.environ.get("WEBSITE_PORT", "3000"))
CLIENT = os.environ.get("WEBSITE_CLIENT", "demo_foodhub")  # the example client the reports show
DEMO = "Regional food hub (demo)"

# The website flow, in order. Every page uses layout.html. A page shows content (pages/<body>), a
# dashboard (slug), or both. "group" pages share one menu entry and show tabs.
PAGES: dict[str, dict[str, Any]] = {
    "/": {"nav": "Home", "title": "FCAE: Foundation, Customer Atlas, Expansion", "step": "Home",
          "subtitle": "Know your customers, find where to grow next, and put a dollar figure on it.",
          "body": "home.html", "story": "home"},  # the story (website/story/home.py) once make gold has run
    "/check": {"nav": "Check your data", "title": "Check your data", "step": "Step 1",
               "subtitle": "Upload your transactions and see in seconds whether they are ready for reports.",
               "body": "check.html", "script": "check.js.html"},
    "/data-foundation": {"nav": "Data Foundation", "title": "Data Foundation: what we did to the data",
                         "step": "Step 2 · Example: " + DEMO,
                         "subtitle": "Every fix is counted, so you can see exactly what changed between the file "
                                     "received and the clean data.",
                         "body": "foundation", "slug": "data-foundation-summary", "height": 1900},
    "/customer-atlas": {"nav": "Customer Atlas", "group": "atlas", "tab": "Summary",
                        "title": "Customer Atlas: who your customers are", "step": "Step 3 · " + DEMO,
                        "subtitle": "How many customers, repeat or one-time, current, new or previous, B2B or "
                                    "B2C, and how they buy.",
                        "slug": "customer-atlas-summary", "height": 1150},
    "/customer-atlas/where": {"group": "atlas", "tab": "Where customers are",
                              "title": "Customer Atlas: where your customers are", "step": "Step 3 · " + DEMO,
                              "subtitle": "Customers by zip code, city and state.",
                              "slug": "customer-atlas-geography", "height": 1050},
    "/customer-atlas/radius": {"group": "atlas", "tab": "Operating radius",
                               "title": "Customer Atlas: operating radius", "step": "Step 3 · " + DEMO,
                               "subtitle": "How far your customers are from you, how dense they are, and where "
                                           "the revenue comes from.",
                               "slug": "customer-atlas-radius", "height": 2000},
    "/customer-atlas/personas": {"group": "atlas", "tab": "Ideal customers",
                                 "title": "Customer Atlas: your ideal customers", "step": "Step 3 · " + DEMO,
                                 "subtitle": "Who your best customers are and how they buy, so you can find more "
                                             "like them.",
                                 "slug": "customer-atlas-personas", "height": 1500},
    "/customer-atlas/cross-selling": {"group": "atlas", "tab": "Sell more",
                                      "title": "Customer Atlas: sell more to the customers you have",
                                      "step": "Step 3 · " + DEMO,
                                      "subtitle": "What your customers buy together, and what to offer each of "
                                                  "them next.",
                                      "slug": "customer-atlas-cross-selling", "height": 2150},
    "/industry": {"nav": "Industry Analysis", "group": "industry", "tab": "Your competitors",
                  "title": "Industry Analysis: your competitors", "step": "Step 4 · " + DEMO,
                  "subtitle": "How many competitors are near you, how big they are, and whether they are growing.",
                  "slug": "industry-competitors", "height": 1550},
    "/industry/standard": {"group": "industry", "tab": "Industry standard",
                           "title": "Industry Analysis: industry standard", "step": "Step 4 · " + DEMO,
                           "subtitle": "What a business like yours makes, and your gap in dollars.",
                           "slug": "industry-standard", "height": 1650},
    "/industry/share": {"group": "industry", "tab": "Your share",
                        "title": "Industry Analysis: your share of the market", "step": "Step 4 · " + DEMO,
                        "subtitle": "The market in dollars, your sales against it, and what each share is worth.",
                        "slug": "industry-share", "height": 1400},
    "/industry/penetration": {"group": "industry", "tab": "Penetration and benchmark",
                              "title": "Industry Analysis: penetration and benchmark", "step": "Step 4 · " + DEMO,
                              "subtitle": "How much of your market you reach, graded against your own best zip "
                                          "codes, and what reaching each level is worth.",
                              "slug": "industry-penetration", "height": 2800},
    "/expansion": {"nav": "Expansion Blueprint", "group": "expansion", "tab": "Goal and cities",
                   "title": "Expansion Blueprint: your goal and the cities", "step": "Step 5 · " + DEMO,
                   "subtitle": "Which two cities could get you to your goal, from the same target market and "
                               "benchmark as your area today.",
                   "slug": "expansion-goal", "height": 1750},
    "/expansion/path": {"group": "expansion", "tab": "5-year path",
                        "title": "Expansion Blueprint: the 5-year path", "step": "Step 5 · " + DEMO,
                        "subtitle": "How much you cover, how deep you go, and the path to the goal year by year.",
                        "slug": "expansion-path", "height": 1950},
    "/expansion/partners": {"group": "expansion", "tab": "Partners",
                            "title": "Expansion Blueprint: partners", "step": "Step 5 · " + DEMO,
                            "subtitle": "Strategic partners who sell to the same customers, wholesalers you could "
                                        "buy, and where to look first.",
                            "slug": "expansion-partners", "height": 1500},
    "/approval": {"nav": "Approve your plan", "title": "Strategic approval form", "step": "Step 6 · " + DEMO,
                  "subtitle": "Five decisions. Your answers shape the final report.",
                  "body": "approval.html", "script": "approval.js.html"},
    # local: needs this server (and a model API key), so the public static site leaves it out
    "/analyst": {"nav": "Growth Analyst", "title": "Growth Analyst", "step": "Ask AI · " + DEMO,
                 "subtitle": "Ask how to grow. Get a ranked plan with dollar figures.",
                 "body": "analyst.html", "script": "analyst.js.html", "local": True},
}
# The rest of the story, one page per product (website/story/home.py); outside the menu and Back / Next.
for _key, _path, _title, *_ in STORY_PAGES[1:]:
    PAGES[_path] = {"title": _title, "step": "Home", "story": _key, "body": "home.html",
                    "subtitle": "Know your customers, find where to grow next, and put a dollar figure on it."}
DASHBOARDS = {page["slug"] for page in PAGES.values() if "slug" in page}  # slugs the website may embed
FLOW = [p for p, v in PAGES.items() if not str(p).startswith("/story/")]  # Back / Next follow this order
PUBLIC_PAGES = [p for p, v in PAGES.items() if not v.get("local")]  # the pages the static site has
ANALYST_BUSY = threading.Lock()  # one question at a time: each one uses up API quota

STATIC = {  # URL path -> (file, content type). Only these files are served.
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


def fill(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def link(path: str, label: str, current: bool) -> str:
    mark = ' aria-current="page"' if current else ""
    return f'<a href="{html.escape(path)}"{mark}>{html.escape(label)}</a>'


def home_story() -> dict[str, Any] | None:
    """The Home story's facts and map points (gold export home_story.json), or None before make gold."""
    settings = load_settings()
    client = next(c for c in load_clients(settings) if c["client_id"] == CLIENT)
    path = home_story_file(settings, client)
    return json.loads(path.read_text()) if path.exists() else None


def foundation_body() -> str:
    """The Data Foundation work summary, from the gold export (exports_dir/<database>/website)."""
    settings = load_settings()
    client = next(c for c in load_clients(settings) if c["client_id"] == CLIENT)
    path = website_export_file(settings, client)
    if not path.exists():
        return '<section class="card"><p class="muted">No Data Foundation summary yet: run <code>make gold</code>.</p></section>'
    data = json.loads(path.read_text())
    m, checks = data["metrics"], data["checks"]
    fixed = [c for c in checks if c["status"] != "pass"]
    kpis = [("Lines received", m["lines_received"], f"from {m['sources']} sources"),
            ("Clean lines", m["clean_lines"], "ready for reports"),
            ("Customers", m["customers"], "one key each"),
            ("Mapped customers", m["mapped_customers"],
             f"{round(100 * m['mapped_customers'] / max(m['customers'], 1))}% · "
             + ("at street level" if m["street_level_customers"] == m["mapped_customers"] else "at zip code centre"))]
    work = [("Data check", f"{m['lines_received']:,} lines read and {len(checks)} checks run; "
                           f"{m['lines_received'] - m['clean_lines']:,} line(s) removed. "
                           + (f"{len(fixed)} check(s) found something to fix (below)." if fixed else "Nothing to fix.")),
            ("Customer key", f"{m['customers']:,} customers, one key each, across {m['sources']} sources."),
            ("Location", f"{m['mapped_customers']:,} of {m['customers']:,} customers placed on the map"
                         + (f"; {m['customers'] - m['street_level_customers']:,} at their zip code centre"
                            if m["street_level_customers"] < m["mapped_customers"] else "") + "."),
            ("Categories", f"Products grouped into {m['categories']} categories.")]
    labels = {"pass": "Pass", "fixed": "Fixed", "warning": "Warning", "rejected": "Removed"}
    table = "".join(f'<tr><td>{html.escape(c["description"][:1].upper() + c["description"][1:])}</td><td><span class="badge {html.escape(c["status"])}">'
                    f'{labels.get(c["status"], html.escape(c["status"]))}</span></td><td class="num">{c["rows"]:,}</td></tr>'
                    for c in checks)
    return (
        '<div class="grid">' + "".join(f'<div class="kpi"><span>{t}</span><strong>{v:,}</strong><span>{html.escape(n)}</span></div>'
                                       for t, v, n in kpis) + '</div>'
        '<div><h2>What we did</h2><p class="muted">The four parts of Data Foundation.</p></div>'
        '<div class="grid">' + "".join(f'<article class="card"><h3>{t}</h3><p class="muted">{html.escape(d)}</p></article>'
                                       for t, d in work) + '</div>'
        '<section class="card"><h2>Every data check</h2>'
        '<table><thead><tr><th>Check</th><th>Result</th><th class="num">Lines</th></tr></thead>'
        f'<tbody>{table}</tbody></table></section>'
        '<div><h2>Business snapshot</h2><p class="muted">The clean data, ready for reports: revenue by year, '
        'month by month, products and buying pattern.</p></div>')


def approval_form() -> dict[str, Any] | None:
    """The plan the client approves (pipelines/approval.py), or None before make gold."""
    settings = load_settings()
    current = form(settings, next(c for c in load_clients(settings) if c["client_id"] == CLIENT))
    return current if current["worth"] else None


PRIVACY = {False: "The file is checked and then deleted: nothing is kept.",
           True: "The file is checked here, in your browser: it is never uploaded or kept."}


def book_call(text: str) -> str:
    """Fill every {{BOOK_CALL:<sentence>}} (a full-width section) and {{BOOK_CALL_CARD:<sentence>}} (a card
    in a row of cards) with "Book a call" (contact.booking_url in config/pipeline.yaml), or remove it while no
    booking page is set."""
    url = str(load_settings().contact.get("booking_url") or "").strip()

    def section(match: re.Match[str]) -> str:
        if not url.startswith("https://"):
            return ""
        template = "book_call_card.html" if match.group(1) else "book_call.html"
        return fill((ROOT / "pages" / template).read_text(),
                    {"BOOK_URL": html.escape(url), "BOOK_TEXT": html.escape(match.group(2))})
    return re.sub(r"\{\{BOOK_CALL(_CARD)?:([^}]*)\}\}", section, text).replace("{{CALL_BUTTON}}", call_button())


def call_button() -> str:
    """A "Book a call" button: the booking page (contact.booking_url), or while there is none an email to
    contact.email asking for a call; nothing if neither is set."""
    contact = load_settings().contact
    url, email = str(contact.get("booking_url") or "").strip(), str(contact.get("email") or "").strip()
    if url.startswith("https://"):
        return (f'<a class="btn" href="{html.escape(url)}" target="_blank" rel="noopener noreferrer">Book a call'
                '<span class="visually-hidden"> (opens in a new tab)</span></a>')
    if re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", email):
        return f'<a class="btn" href="mailto:{html.escape(email)}?subject=FCAE%3A%20book%20a%20call">Book a call</a>'
    return ""


def page_body(page: dict[str, Any], static: bool = False) -> str:
    body = page.get("body", "")
    if body == "foundation":
        text = foundation_body()
    elif body:
        text = (ROOT / "pages" / body).read_text()
    else:
        text = ""
    if "slug" in page:
        text += (ROOT / "pages" / ("report.html" if static else "dashboard.html")).read_text()
    text = book_call(text)
    if "{{APPROVAL}}" in text:   # "<" is escaped so that no value can end the script element it sits in
        return text.replace("{{APPROVAL}}", json.dumps(approval_form()).replace("<", "\\u003c"))
    cfg = load_settings().upload_check
    return fill(text, {"HEIGHT": str(int(page.get("height", 1200))), "MAX_MB": str(cfg["max_megabytes"]),
                       "REQUIRED": html.escape(", ".join(cfg["required_columns"])),
                       "OPTIONAL": html.escape(", ".join(cfg["optional_columns"])),
                       "SLUG": html.escape(page.get("slug", "")),
                       "MAX_QUESTION": str(load_ai_config()["max_question_chars"]), "PRIVACY": PRIVACY[static]})


def static_scripts(page: dict[str, Any], base: str) -> str:
    """Scripts for the public (static) site: charts drawn in the browser from data/<slug>.json, and the
    upload check run in the browser (DuckDB-WASM). See website/static_site.py."""
    libs = load_settings().static_site["libraries"]
    out = ""
    if "script" in page:
        if page["script"] == "check.js.html":
            out += f'<script>window.fcaeCheckReady = import("{base}assets/check.js").then((m) => m.check);</script>\n'
        out += page_body({"body": page["script"]}, static=True)
    if "slug" in page:
        out += (f'<script src="{libs["leaflet_js"]}"></script>\n<script src="{libs["echarts"]}"></script>\n'
                f'<script src="{base}assets/reports.js"></script>\n'
                f'<script>fcaeReport("{base}data/{page["slug"]}.json", "{libs["leaflet_css"]}");</script>\n')
    return out


def render_page(path: str, base: str = "/", static: bool = False) -> str:
    """Fill layout.html for one page: menu, group tabs, content and/or dashboard, Back / Next.
    static=True renders the public site's version (no Superset, no server API); base prefixes every link."""
    page = PAGES[path]
    if page.get("story"):
        story = home_story()
        if story is not None:
            contact = load_settings().contact
            text = render_story(story, str(contact.get("booking_url") or "").strip(), page["story"],
                                str(contact.get("email") or "").strip())
            return text.replace('href="/', f'href="{base}') if base != "/" else text
    group = page.get("group")
    nav = "\n      ".join(link(p, v["nav"], p == path or (group is not None and v.get("group") == group))
                           for p, v in PAGES.items() if "nav" in v and (p in PUBLIC_PAGES or not static))
    tabs = ""
    if group:
        group_name = next(v["nav"] for v in PAGES.values() if v.get("group") == group and "nav" in v)
        tabs = f'<nav class="tabs" aria-label="{html.escape(group_name)}">' + "".join(
            link(p, v["tab"], p == path) for p, v in PAGES.items() if v.get("group") == group) + "</nav>"
    if path not in FLOW:  # a story page before make gold: send the visitor Home
        path, page, group = "/", PAGES["/"], None
    flow = [p for p in FLOW if p in PUBLIC_PAGES or not static]
    i = flow.index(path)
    back = (f'<a href="{flow[i - 1]}">← {html.escape(PAGES[flow[i - 1]].get("tab") or PAGES[flow[i - 1]]["nav"])}</a>'
            if i > 0 else "")
    nxt = (f'<a class="next" href="{flow[i + 1]}">{html.escape(PAGES[flow[i + 1]].get("tab") or PAGES[flow[i + 1]]["nav"])} →</a>'
           if i < len(flow) - 1 else "")
    scripts = ""
    if static:
        scripts = static_scripts(page, base)
    else:
        if "script" in page:
            scripts += page_body({"body": page["script"]})
        if "slug" in page:
            scripts += fill((ROOT / "pages" / "embed.js.html").read_text(), {"SLUG": json.dumps(page["slug"])})
    text = fill((ROOT / "layout.html").read_text(), {
        "TITLE": html.escape(page["title"]), "SUBTITLE": html.escape(page["subtitle"]),
        "STEP": html.escape(page["step"]), "NAV": nav, "TABS": tabs, "BODY": page_body(page, static),
        "FLOW": f'<nav class="flow" aria-label="Pages">{back}{nxt}</nav>', "SCRIPTS": scripts,
        "STORY_NEXT": json.dumps(STORY_BACK)})
    return text.replace('href="/', f'href="{base}') if base != "/" else text


def run_check(body: bytes, sample: bool) -> dict[str, Any]:
    """Run the instant data check on an uploaded CSV (deleted afterwards) or on the client's sample file."""
    settings = load_settings()
    if sample:
        client = next(c for c in load_clients(settings) if c["client_id"] == CLIENT)
        path = website_export_file(settings, client).parent / "sample_upload.csv"
        if not path.exists():
            return {"status": "error", "message": "No sample file yet: run make gold."}
        return check_file(path, settings)
    if not body.strip():
        return {"status": "error", "message": "The file is empty."}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "upload.csv"
        path.write_bytes(body)
        return check_file(path, settings)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 (http.server naming)
        url = urllib.parse.urlparse(self.path)
        if url.path == "/api/analyst":
            self.analyst()
            return
        if url.path != "/api/check":
            self.send(404, b"Not found", "text/plain")
            return
        limit = int(load_settings().upload_check["max_megabytes"]) * 1024 * 1024
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > limit:
            self.send(413, json.dumps({"status": "too_large", "message": "The file is too large."}).encode(),
                      "application/json")
            return
        body = self.rfile.read(length)
        sample = urllib.parse.parse_qs(url.query).get("sample", [""])[0] == "1"
        try:
            result = run_check(body, sample)
        except Exception as exc:  # noqa: BLE001 - report any failure to the page, never a stack trace
            result = {"status": "error", "message": f"The check could not run ({type(exc).__name__})."}
        self.send(200, json.dumps(result).encode(), "application/json")

    def analyst(self) -> None:
        """Answer one question. JSON only: a browser then refuses to send it from another website."""
        def reply(status: int, body: dict[str, Any]) -> None:
            self.send(status, json.dumps(body).encode(), "application/json")
        if self.headers.get_content_type() != "application/json":
            return reply(415, {"error": "Send the question as JSON."})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= 10_000:
                raise ValueError
            question = json.loads(self.rfile.read(length))["question"]
            if not isinstance(question, str):
                raise ValueError
        except (ValueError, KeyError, TypeError, RecursionError):
            return reply(400, {"error": "The question could not be read."})
        refused = self.admit(question)
        if refused:
            return reply(refused[0], {"error": refused[1]})
        try:
            result = ask(question)
        except Exception as exc:  # noqa: BLE001 - a readable message, never a stack trace
            return reply(502, {"error": self.problem(exc)})
        finally:
            self.release()
        reply(200, result)

    # What the hosted version (website/hosted.py) does differently: who may ask, and what an error says.
    def admit(self, question: str) -> tuple[int, str] | None:
        """Start a question, or say why not (status, message). release() must follow a start."""
        if ANALYST_BUSY.acquire(blocking=False):
            return None
        return 429, "The analyst is answering another question. Try again in a minute."

    def release(self) -> None:
        ANALYST_BUSY.release()

    def problem(self, exc: Exception) -> str:
        return explain(exc)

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
        if url.path in PAGES:
            self.send(200, render_page(url.path).encode(), "text/html; charset=utf-8")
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
        if self.command != "HEAD":
            self.wfile.write(body)


def main() -> None:
    print(f"FCAE website on http://localhost:{PORT} (Superset: {SUPERSET_PUBLIC})")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()

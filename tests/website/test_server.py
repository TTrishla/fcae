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


def post(url: str, body: bytes) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "text/csv"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_every_page_renders(site) -> None:
    for path, page in server.PAGES.items():
        status, body = get(site + path)
        assert status == 200, path
        assert page["title"].encode() in body.replace(b"&#x27;", b"'") and b"{{" not in body, path
        if "slug" in page:
            assert json.dumps(page["slug"]).encode() in body


def test_menu_and_flow(site) -> None:
    _, body = get(site + "/customer-atlas/where")
    assert b'href="/customer-atlas" aria-current="page">Customer Atlas' in body  # the group's menu entry
    assert b'href="/customer-atlas/where" aria-current="page">Where customers are' in body  # its tab
    assert b'href="/customer-atlas">' in body and b'href="/customer-atlas/radius">' in body  # back / next
    _, home = get(site + "/")
    assert b'href="/check"' in home


def test_report_pages_offer_the_way_back_to_the_story(site) -> None:
    from website.story.home import CHARTS, PATHS, STORY_BACK
    for _, (back, links) in CHARTS.items():
        assert back in STORY_BACK and "/" + STORY_BACK[back][0].split("#")[0] in PATHS.values()
        for _, path in links:
            assert path in server.PAGES, path
            status, body = get(site + path + "?story=" + back)
            assert status == 200, path
            assert b'id="story-back"' in body and b'href="/" hidden' in body  # shown by the page script
            assert json.dumps(STORY_BACK).encode() in body


def test_industry_and_expansion_menus(site) -> None:
    from website.server import PAGES
    _, body = get(site + "/industry/penetration")
    assert b'href="/industry" aria-current="page">Industry Analysis' in body
    assert b'href="/industry/penetration" aria-current="page">Penetration and benchmark' in body
    assert b'aria-label="Industry Analysis"' in body
    _, body = get(site + "/expansion/path")
    assert b'href="/expansion" aria-current="page">Expansion Blueprint' in body
    slugs = {p["slug"] for p in PAGES.values() if "slug" in p}
    assert {"industry-competitors", "industry-standard", "industry-share", "industry-penetration",
            "expansion-goal", "expansion-path"} <= slugs


def test_every_dashboard_page_has_a_static_report() -> None:
    """Keep REPORTS in static_site.py in step with the dashboard pages."""
    from website.server import PAGES
    from website.static_site import REPORTS
    assert {p["slug"] for p in PAGES.values() if "slug" in p} == set(REPORTS)


def test_guest_tokens(site) -> None:
    status, body = get(site + "/api/guest-token?dashboard=customer-atlas-radius")
    assert status == 200 and json.loads(body)["token"] == "t"
    assert get(site + "/api/guest-token?dashboard=other")[0] == 404


def test_data_foundation_page_uses_the_gold_export(site, gold_run, settings, monkeypatch) -> None:
    monkeypatch.setattr(server, "load_settings", lambda: settings)  # the test warehouse, not data/exports
    _, body = get(site + "/data-foundation")
    assert b"Lines received" in body and b"Every data check" in body and b"run <code>make gold" not in body


def test_check_an_uploaded_file(site) -> None:
    good = (b"invoice_number,line_id,invoice_date,customer_id,zipcode,revenue,quantity\n"
            b"INV-1,1,2026-01-05,C-1,44113,120.00,10\n")
    status, result = post(site + "/api/check", good)
    assert status == 200 and result["status"] == "ready" and result["summary"]["lines"] == 1
    status, result = post(site + "/api/check", b"a,b\n1,2\n")
    assert result["status"] == "missing_columns"
    assert post(site + "/api/check", b"")[1]["status"] == "error"


def test_check_the_sample_file(site, gold_run, settings, monkeypatch) -> None:
    monkeypatch.setattr(server, "load_settings", lambda: settings)
    status, result = post(site + "/api/check?sample=1", b"")
    assert status == 200 and result["status"] == "ready" and result["summary"]["customers"] == 94


def test_upload_size_limit(site, monkeypatch) -> None:
    settings = server.load_settings()
    small = type(settings)(**{**settings.__dict__, "upload_check": {**settings.upload_check, "max_megabytes": 0}})
    monkeypatch.setattr(server, "load_settings", lambda: small)
    status, result = post(site + "/api/check", b"x" * 100)
    assert status == 413 and result["status"] == "too_large"


def test_only_listed_files_are_served(site) -> None:
    for path in ["/server.py", "/../README.md", "/package.json", "/node_modules/", "/layout.html",
                 "/pages/home.html"]:
        assert get(site + path)[0] == 404, path


@pytest.mark.parametrize("url, shown", [("https://cal.com/example/fcae", True), ("", False),
                                        ("javascript:alert(1)", False)])
def test_book_a_call_section_only_on_check(monkeypatch, url: str, shown: bool) -> None:
    import dataclasses
    settings = dataclasses.replace(server.load_settings(), contact={"booking_url": url})
    monkeypatch.setattr(server, "load_settings", lambda: settings)
    for path in server.PAGES:
        for static in ((False, True) if path in server.PUBLIC_PAGES else (False,)):
            page = server.render_page(path, base="/fcae/" if static else "/", static=static)
            assert "{{BOOK_CALL" not in page and "{{BOOK" not in page
            expected = shown and path == "/check"  # the section on Check your data (the story has its own button)
            assert ('id="book-call"' in page) is expected, (path, static)
            if expected:
                assert f'href="{url}" target="_blank" rel="noopener noreferrer"' in page


@pytest.mark.parametrize("contact, expected", [
    ({"booking_url": "https://cal.com/example/fcae", "email": "a@b.com"}, 'href="https://cal.com/example/fcae" target="_blank"'),
    ({"booking_url": "", "email": "thakurta@mail.uc.edu"}, 'href="mailto:thakurta@mail.uc.edu?subject=FCAE%3A%20book%20a%20call">Book a call</a>'),
    ({"booking_url": "", "email": ""}, None)])
def test_data_needs_work_offers_a_call_not_data_foundation(monkeypatch, contact: dict, expected: str | None) -> None:
    import dataclasses
    settings = dataclasses.replace(server.load_settings(), contact=contact)
    monkeypatch.setattr(server, "load_settings", lambda: settings)
    for static in (False, True):
        page = server.render_page("/check", base="/fcae/" if static else "/", static=static)
        work = page.split('id="work"', 1)[1].split("</article>", 1)[0]
        assert "Get Data Foundation" not in work and "{{" not in page
        if expected:
            assert expected in work
        else:
            assert "Book a call" not in work

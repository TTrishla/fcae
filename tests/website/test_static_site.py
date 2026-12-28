"""Public (static) website: every page is written, every report number comes from Cube and matches gold,
and the in-browser upload check runs the same SQL as the Python check.

The build test starts its own Cube on the test pipeline's gold (skipped without semantic/node_modules).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import duckdb
import pytest

from pipelines.check.upload import browser_plan, check_file, clean_name
from pipelines.common.config import gold_export_dir, website_export_file
from pipelines.reference.zip_centroids import zip_centroid_file
from tests.semantic.test_cube_model import G, SEMANTIC, free_port
from website import server, static_site


@pytest.fixture(scope="module")
def site(settings, foodhub, gold_run, tmp_path_factory):
    """Build the whole static site against a Cube server on the test gold."""
    if not (SEMANTIC / "node_modules" / ".bin" / "cubejs-server").exists():
        pytest.skip("Cube not installed: run make semantic-setup")
    secret, port = secrets.token_hex(32), free_port()
    env = {**os.environ, "CUBEJS_DB_TYPE": "duckdb", "CUBEJS_DEV_MODE": "false", "CUBEJS_API_SECRET": secret,
           "CUBEJS_SCHEMA_PATH": "model", "PORT": str(port), "CUBEJS_LOG_LEVEL": "error",
           "CUBEJS_CACHE_AND_QUEUE_DRIVER": "memory", "CUBEJS_TESSERACT_SQL_PLANNER": "true",
           "FCAE_GOLD_DIR": str(gold_export_dir(settings, foodhub))}
    env.pop("CUBEJS_PG_SQL_PORT", None)
    proc = subprocess.Popen([str(SEMANTIC / "node_modules" / ".bin" / "cubejs-server")], cwd=SEMANTIC, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/readyz", timeout=1)
                break
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.5)
        else:
            pytest.fail("Cube did not start")
        out = tmp_path_factory.mktemp("site") / "site"
        mp = pytest.MonkeyPatch()
        mp.setattr(server, "load_settings", lambda: settings)  # pages read the test gold export
        try:
            static_site.build(out, "/fcae/", static_site.Cube(f"http://127.0.0.1:{port}/cubejs-api/v1", secret),
                              settings)
        finally:
            mp.undo()
        yield out
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def report(site: Path, slug: str) -> dict:
    return json.loads((site / "data" / f"{slug}.json").read_text())


def test_every_page_and_file_is_written(site: Path) -> None:
    for path in server.PUBLIC_PAGES:
        assert static_site.page_file(site, path).exists(), path
    assert not static_site.page_file(site, "/analyst").exists()  # needs a server: local site only
    for name in ["404.html", ".nojekyll", "assets/reports.js", "assets/check.js", "data/check_plan.json",
                 "data/zips.txt", "data/sample_upload.csv", *(f"data/{s}.json" for s in static_site.REPORTS)]:
        assert (site / name).exists(), name
    assert "{{" not in (site / "assets" / "check.js").read_text()


def test_links_stay_under_the_site_address(site: Path) -> None:
    for path in server.PUBLIC_PAGES:
        page = static_site.page_file(site, path).read_text()
        hrefs = re.findall(r'href="(/[^"]*)"', page)
        assert hrefs and all(h.startswith("/fcae/") for h in hrefs), (path, hrefs)
        assert "embedded-sdk" not in page and "guest-token" not in page  # no Superset on the public site
        assert "{{" not in page


def test_every_report_has_its_filters_and_data(site: Path) -> None:
    for slug in static_site.REPORTS:
        rep = report(site, slug)
        charts = [c for row in rep["rows"] for c in row if c["type"] != "text"]
        assert charts and all("query" not in c for c in charts)
        for chart in charts:
            assert chart["key"] in rep["data"], (slug, chart["key"])
    where = report(site, "customer-atlas-geography")
    assert [f["id"] for f in where["filters"]] == ["year", "segment", "geography"]  # one client location: no filter
    geography = next(f for f in where["filters"] if f["id"] == "geography")
    assert [o[0] for o in geography["options"]] == ["Zip code", "City", "State"]
    assert len(where["data"]["top10"]) == 4 * 3 * 3  # year (All + 3) x segment (All + 2) x geography level


def test_report_numbers_match_gold(site: Path, db) -> None:
    summary = report(site, "customer-atlas-summary")["data"]
    customers = db(f"SELECT count(*) FROM {G}.vw_customer_new_vs_repeat")[0][0]
    assert summary["customers"]["segment=All"]["rows"][0]["customers"] == customers
    b2b = db(f"SELECT count(*) FROM {G}.vw_customer_new_vs_repeat WHERE segment_name = 'b2b'")[0][0]
    assert summary["customers"]["segment=b2b"]["rows"][0]["customers"] == b2b

    foundation = report(site, "data-foundation-summary")["data"]
    year3 = db(f"SELECT sum(revenue) FROM {G}.vw_customer_year_revenue WHERE analysis_year_label = 'Year 3'")[0][0]
    assert foundation["total_3"]["segment=All"]["rows"][0]["revenue"] == pytest.approx(float(year3), abs=0.01)

    radius = report(site, "customer-atlas-radius")["data"]
    reach = db(f"SELECT reach_miles FROM {G}.vw_operating_radius WHERE scope = 'All customers'")[0][0]
    assert radius["reach"][""]["rows"][0]["reach_miles"] == pytest.approx(float(reach))


def test_market_report_numbers_match_gold(site: Path, db) -> None:
    pen = report(site, "industry-penetration")
    assert [f["id"] for f in pen["filters"]] == ["segment_pick"]  # one segment at a time, B2B first
    assert pen["filters"][0]["default"] == "b2b"
    levels = pen["data"]["levels"]["segment_pick=b2b"]["rows"]
    expected = [r[0] for r in db(f"SELECT penetration_pct FROM {G}.vw_benchmark_level "
                                 f"WHERE segment_name = 'b2b' ORDER BY level_order DESC")]
    assert [r["penetration_pct"] for r in levels] == pytest.approx(expected)
    potential = pen["data"]["potential"]["segment_pick=b2c"]["rows"]
    expected = dict(db(f"SELECT level, sum(potential) FROM {G}.vw_potential_zip WHERE segment_name = 'b2c' GROUP BY 1"))
    assert {r["level"]: r["potential"] for r in potential} == pytest.approx(expected)

    path = report(site, "expansion-path")["data"]
    total = db(f"SELECT max(running_total) FROM {G}.vw_expansion_path")[0][0]
    assert path["total"][""]["rows"][0]["running_total"] == pytest.approx(total)
    competitors = report(site, "industry-competitors")["data"]
    latest = db(f"SELECT competitors_latest FROM {G}.vw_competitor_change")[0][0]
    assert competitors["now"][""]["rows"][0]["competitors_latest"] == latest


def browser_check(path: Path, settings) -> dict:
    """What assets/check.js does, step by step, in Python DuckDB: proves the plan gives check_file's answer."""
    plan = browser_plan(settings)
    con = duckdb.connect()
    con.execute("CREATE TABLE raw AS SELECT * FROM read_csv(?, all_varchar = true, header = true, sample_size = -1)",
                [str(path)])
    names = {clean_name(r[0]): r[0] for r in con.execute("DESCRIBE raw").fetchall()}
    columns = plan["required"] + plan["optional"]
    present = [c for c in columns if c in names]
    con.execute("CREATE TABLE up AS SELECT " + ", ".join(
        f'"{names[c]}" AS {c}' if c in names else f"CAST(NULL AS VARCHAR) AS {c}" for c in columns) + " FROM raw")
    con.execute("CREATE TABLE zips AS SELECT trim(GEOID) AS zipcode FROM read_csv(?, delim = '\t', header = true, "
                "all_varchar = true)", [str(zip_centroid_file(settings))])
    con.execute(plan["lines_sql"])
    checks = {c["check"]: con.execute(c["sql"]).fetchone()[0] for c in plan["checks"]
              if all(n in present for n in c["needs"])}
    summary = con.execute(plan["summary_sql"]).fetchone()
    return {"checks": checks, "summary": summary}


@pytest.mark.parametrize("drop", [[], ["customer_type", "address_1", "product_category", "city"]])
def test_browser_check_plan_matches_the_python_check(settings, foodhub, gold_run, tmp_path, drop) -> None:
    sample = website_export_file(settings, foodhub).parent / "sample_upload.csv"
    path = tmp_path / "upload.csv"
    con = duckdb.connect()
    con.execute("CREATE TABLE s AS SELECT * FROM read_csv(?, all_varchar = true, header = true)", [str(sample)])
    cols = [r[0] for r in con.execute("DESCRIBE s").fetchall() if clean_name(r[0]) not in drop]
    # one exact duplicate line added: something for the checks to find
    con.execute(f"COPY (SELECT {', '.join(cols)} FROM s UNION ALL (SELECT {', '.join(cols)} FROM s LIMIT 1)) "
                f"TO '{path}' (HEADER)")
    expected = check_file(path, settings)
    got = browser_check(path, settings)
    assert got["checks"] == {c["check"]: c["rows"] for c in expected["checks"]}
    assert got["summary"][0] == expected["summary"]["lines"]
    assert got["summary"][1] == expected["summary"]["customers"]
    assert float(got["summary"][4]) == pytest.approx(expected["summary"]["revenue"])
    assert expected["checks"] and any(c["rows"] for c in expected["checks"])  # the duplicate was found


def test_static_pages_use_the_browser_check_and_drawn_reports() -> None:
    check = server.render_page("/check", base="/fcae/", static=True)
    assert "fcaeCheckReady" in check and "/fcae/assets/check.js" in check and "never uploaded" in check
    atlas = server.render_page("/customer-atlas/where", base="/fcae/", static=True)
    assert 'fcaeReport("/fcae/data/customer-atlas-geography.json"' in atlas and 'id="report"' in atlas
    local = server.render_page("/customer-atlas/where")
    assert "embedded-sdk" in local and "fcaeReport" not in local  # the local website is unchanged

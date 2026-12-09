"""Semantic model (Cube): its measures must return the same numbers as gold.

Starts its own Cube server (production mode, random secret, its own port) on the
Parquet files written by the test pipeline. Skipped if semantic/node_modules is missing
(run `make semantic-setup`).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from pipelines.common.config import gold_export_dir

SEMANTIC = Path(__file__).resolve().parents[2] / "semantic"
G = "gold_fcae_foodhub"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def jwt(secret: str) -> str:
    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()
    head = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = b64(json.dumps({"exp": int(time.time()) + 3600}).encode())
    sig = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{b64(sig)}"


@pytest.fixture(scope="module")
def cube(settings, foodhub, gold_run):
    if not (SEMANTIC / "node_modules" / ".bin" / "cubejs-server").exists():
        pytest.skip("Cube not installed: run make semantic-setup")
    secret, port = secrets.token_hex(32), free_port()
    env = {**os.environ, "CUBEJS_DB_TYPE": "duckdb", "CUBEJS_DEV_MODE": "false", "CUBEJS_API_SECRET": secret,
           "CUBEJS_SCHEMA_PATH": "model", "PORT": str(port), "CUBEJS_LOG_LEVEL": "error",
           "CUBEJS_CACHE_AND_QUEUE_DRIVER": "memory",
           "FCAE_GOLD_DIR": str(gold_export_dir(settings, foodhub))}
    env.pop("CUBEJS_PG_SQL_PORT", None)
    proc = subprocess.Popen([str(SEMANTIC / "node_modules" / ".bin" / "cubejs-server")], cwd=SEMANTIC, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    base, token = f"http://127.0.0.1:{port}", jwt(secret)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"{base}/readyz", timeout=1)
                break
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.5)
        else:
            pytest.fail("Cube did not start")

        def load(query: dict) -> list[dict]:
            url = f"{base}/cubejs-api/v1/load?query=" + urllib.parse.quote(json.dumps(query))
            req = urllib.request.Request(url, headers={"Authorization": token})
            for _ in range(60):
                result = json.load(urllib.request.urlopen(req, timeout=30))
                if result.get("error") == "Continue wait":
                    time.sleep(0.5)
                    continue
                return [{k.split(".")[-1]: v for k, v in row.items()} for row in result["data"]]
            pytest.fail("Cube query timed out")
        yield load
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def arc_window(db) -> list[str]:
    start, end = db(f"SELECT CAST(window_start AS DATE), window_end FROM {G}.vw_current_region_arc_cd LIMIT 1")[0]
    return [str(start), str(end)]


def test_total_revenue_matches_fact(cube, db) -> None:
    rows = cube({"measures": ["sales.revenue", "sales.lines"]})
    revenue, lines = db(f"SELECT sum(amount), count(*) FROM {G}.fact_transaction")[0]
    assert float(rows[0]["revenue"]) == pytest.approx(float(revenue), abs=0.01)
    assert int(rows[0]["lines"]) == lines


def test_arc_cd_match_gold_view(cube, db) -> None:
    rows = cube({"measures": ["sales.revenue", "sales.buyers", "sales.all_buyers", "sales.arc", "sales.cd_pct",
                              "sales.arc_x_cd"],
                 "dimensions": ["sales.category"],
                 "timeDimensions": [{"dimension": "sales.date", "dateRange": arc_window(db)}]})
    got = {r["category"]: r for r in rows}
    expected = db(f"SELECT category, category_revenue, category_customers, total_customers, arc, cd, arc_x_cd "
                  f"FROM {G}.vw_current_region_arc_cd")
    assert set(got) == {e[0] for e in expected}
    for category, revenue, buyers, total, arc, cd, arc_x_cd in expected:
        r = got[category]
        assert float(r["revenue"]) == pytest.approx(float(revenue), abs=0.01)
        assert int(r["buyers"]) == buyers and int(r["all_buyers"]) == total
        assert float(r["arc"]) == pytest.approx(arc, abs=0.01)
        assert float(r["cd_pct"]) == pytest.approx(cd, abs=0.01)
        assert float(r["arc_x_cd"]) == pytest.approx(arc_x_cd, abs=0.01)


def test_all_buyers_ignores_category_filter(cube, db) -> None:
    """Like REMOVEFILTERS: a category filter must not shrink the CD denominator."""
    window = arc_window(db)
    total = int(cube({"measures": ["sales.buyers"],
                      "timeDimensions": [{"dimension": "sales.date", "dateRange": window}]})[0]["buyers"])
    filtered = cube({"measures": ["sales.all_buyers"], "dimensions": ["sales.category"],
                     "filters": [{"member": "sales.category", "operator": "equals", "values": ["Produce"]}],
                     "timeDimensions": [{"dimension": "sales.date", "dateRange": window}]})
    assert int(filtered[0]["all_buyers"]) == total


def test_all_buyers_respects_segment(cube, db) -> None:
    rows = cube({"measures": ["sales.all_buyers"], "dimensions": ["sales.segment_name", "sales.category"]})
    per_segment = {r["segment_name"]: int(r["all_buyers"]) for r in rows}
    expected = dict(db(f"""
        SELECT s.segment_name, count(DISTINCT f.customer_key) FROM {G}.fact_transaction f
        JOIN {G}.dim_customer c USING (customer_key) JOIN {G}.dim_customer_segment s USING (segment_key)
        WHERE f.amount > 0 GROUP BY 1"""))
    assert per_segment == expected


def test_atlas_cubes_match_views(cube, db) -> None:
    status = cube({"measures": ["customer_status.customers"], "dimensions": ["customer_status.customer_status"]})
    expected = dict(db(f"SELECT customer_status, count(*) FROM {G}.vw_customer_new_vs_repeat GROUP BY 1"))
    assert {r["customer_status"]: int(r["customers"]) for r in status} == expected
    patterns = cube({"measures": ["purchase_frequency.customer_years"],
                     "dimensions": ["purchase_frequency.purchase_pattern"]})
    expected = dict(db(f"SELECT purchase_pattern, count(*) FROM {G}.vw_customer_purchase_frequency GROUP BY 1"))
    assert {r["purchase_pattern"]: int(r["customer_years"]) for r in patterns} == expected


def test_geography_cube_matches_view(cube, db) -> None:
    rows = cube({"measures": ["customer_geography.customers", "customer_geography.b2b_customers",
                              "customer_geography.b2c_customers", "customer_geography.revenue"],
                 "dimensions": ["customer_geography.geography_name"],
                 "filters": [{"member": "customer_geography.geography_level", "operator": "equals",
                              "values": ["Zip code"]}]})
    expected = db(f"""SELECT geography_name, count(DISTINCT customer_id),
                             count(DISTINCT customer_id) FILTER (WHERE segment_name = 'b2b'),
                             count(DISTINCT customer_id) FILTER (WHERE segment_name = 'b2c'), sum(revenue)
                      FROM {G}.vw_customer_geography WHERE geography_level = 'Zip code' GROUP BY 1""")
    got = {r["geography_name"]: r for r in rows}
    assert set(got) == {e[0] for e in expected}
    for name, customers, b2b, b2c, revenue in expected:
        r = got[name]
        assert (int(r["customers"]), int(r["b2b_customers"]), int(r["b2c_customers"])) == (customers, b2b, b2c)
        assert float(r["revenue"]) == pytest.approx(float(revenue), abs=0.01)


def test_distance_band_measures(cube, db) -> None:
    rows = cube({"measures": ["distance_band.customers_in_band", "distance_band.customers_inside",
                              "distance_band.all_customers", "distance_band.coverage_pct",
                              "distance_band.band_share_pct", "distance_band.density"],
                 "dimensions": ["distance_band.band_order", "distance_band.band_label"],
                 "order": {"distance_band.band_order": "asc"}})
    buyers = db(f"SELECT count(DISTINCT customer_key) FROM {G}.fact_transaction WHERE amount > 0")[0][0]
    areas = dict(db(f"SELECT band_order, band_area_sq_mi FROM {G}.vw_distance_bands"))
    running = 0
    for r in rows:
        in_band, inside = int(r["customers_in_band"]), int(r["customers_inside"])
        running += in_band
        assert inside == running and int(r["all_customers"]) == buyers
        assert float(r["coverage_pct"]) == pytest.approx(100 * inside / buyers, abs=0.01)
        assert float(r["band_share_pct"]) == pytest.approx(100 * in_band / buyers, abs=0.01)
        area = areas[int(r["band_order"])]
        if area:
            assert float(r["density"]) == pytest.approx(in_band / area, abs=1e-6)
    assert float(rows[-1]["coverage_pct"]) == pytest.approx(100.0)


def test_distance_band_total_respects_segment(cube, db) -> None:
    rows = cube({"measures": ["distance_band.all_customers"],
                 "dimensions": ["distance_band.segment_name", "distance_band.band_order"]})
    expected = dict(db(f"""
        SELECT s.segment_name, count(DISTINCT f.customer_key) FROM {G}.fact_transaction f
        JOIN {G}.dim_customer c USING (customer_key) JOIN {G}.dim_customer_segment s USING (segment_key)
        WHERE f.amount > 0 GROUP BY 1"""))
    for r in rows:
        assert int(r["all_customers"]) == expected[r["segment_name"]]


def test_operating_radius_cube_matches_view(cube, db) -> None:
    rows = cube({"measures": ["operating_radius.half_miles", "operating_radius.reach_miles",
                              "operating_radius.customers"],
                 "dimensions": ["operating_radius.scope", "operating_radius.scope_value"]})
    expected = {(s, v): (h, r, n) for s, v, h, r, n in db(
        f"SELECT scope, scope_value, half_miles, reach_miles, customers FROM {G}.vw_operating_radius")}
    assert {(r["scope"], r["scope_value"]) for r in rows} == set(expected)
    for r in rows:
        h, reach, n = expected[(r["scope"], r["scope_value"])]
        assert float(r["half_miles"]) == pytest.approx(h) and float(r["reach_miles"]) == pytest.approx(reach)
        assert int(r["customers"]) == n


def test_revenue_in_band_sums_to_total(cube, db) -> None:
    rows = cube({"measures": ["distance_band.revenue_in_band"], "dimensions": ["distance_band.band_order"]})
    total = db(f"SELECT sum(revenue) FROM {G}.vw_customer_geography WHERE geography_level = 'Zip code'")[0][0]
    assert sum(float(r["revenue_in_band"]) for r in rows) == pytest.approx(float(total), abs=0.01)


def test_top_order_breaks_ties_by_revenue(cube) -> None:
    rows = cube({"measures": ["customer_geography.customers", "customer_geography.revenue",
                              "customer_geography.top_order"],
                 "dimensions": ["customer_geography.geography_name"],
                 "filters": [{"member": "customer_geography.geography_level", "operator": "equals",
                              "values": ["Zip code"]}],
                 "order": {"customer_geography.top_order": "desc"}, "limit": 10})
    keys = [(int(r["customers"]), float(r["revenue"])) for r in rows]
    assert keys == sorted(keys, reverse=True) and len(keys) == 10

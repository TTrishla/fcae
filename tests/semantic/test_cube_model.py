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
    """The sales view's segment is the segment of each sale (fact_transaction.segment_key)."""
    rows = cube({"measures": ["sales.all_buyers"], "dimensions": ["sales.segment_name", "sales.category"]})
    per_segment = {r["segment_name"]: int(r["all_buyers"]) for r in rows}
    expected = dict(db(f"""
        SELECT s.segment_name, count(DISTINCT f.customer_key) FROM {G}.fact_transaction f
        JOIN {G}.dim_customer_segment s ON s.segment_key = f.segment_key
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
        JOIN {G}.dim_customer c USING (customer_key) JOIN {G}.dim_customer_segment s ON s.segment_key = c.segment_key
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


# ---------- Industry Analysis and Expansion Blueprint (semantic/model/cubes/market.js)

def test_penetration_cubes_match_gold(cube, db) -> None:
    rows = cube({"measures": ["penetration_zip.customers", "penetration_zip.target_market",
                              "penetration_zip.penetration_pct", "penetration_zip.zip_codes"],
                 "dimensions": ["penetration_zip.segment_name", "penetration_zip.zip_group"]})
    expected = {(s, g): (c, m, n) for s, g, c, m, n in db(
        f"SELECT segment_name, zip_group, sum(customers), sum(target_market), count(*) "
        f"FROM {G}.vw_penetration_zip GROUP BY ALL")}
    assert {(r["segment_name"], r["zip_group"]) for r in rows} == set(expected)
    for r in rows:
        c, m, n = expected[(r["segment_name"], r["zip_group"])]
        assert (int(r["customers"]), int(r["target_market"]), int(r["zip_codes"])) == (c, m, n)
        if m:
            assert float(r["penetration_pct"]) == pytest.approx(100 * c / m)
    levels = cube({"measures": ["benchmark_level.penetration_pct"],
                   "dimensions": ["benchmark_level.segment_name", "benchmark_level.level"]})
    expected = {(s, l): p for s, l, p in db(f"SELECT segment_name, level, penetration_pct FROM {G}.vw_benchmark_level")}
    assert {(r["segment_name"], r["level"]): pytest.approx(float(r["penetration_pct"])) for r in levels} == expected
    bands = cube({"measures": ["penetration_band.penetration_pct", "penetration_band.average_benchmark_pct"],
                  "dimensions": ["penetration_band.segment_name", "penetration_band.band_label"]})
    expected = {(s, b): (p, a) for s, b, p, a in db(
        f"SELECT segment_name, band_label, penetration_pct, average_benchmark_pct FROM {G}.vw_penetration_band")}
    for r in bands:
        p, a = expected[(r["segment_name"], r["band_label"])]
        assert (float(r["penetration_pct"]), float(r["average_benchmark_pct"])) == pytest.approx((p, a))


def test_potential_and_competitor_cubes_match_gold(cube, db) -> None:
    rows = cube({"measures": ["potential_zip.potential"], "dimensions": ["potential_zip.level"]})
    expected = dict(db(f"SELECT level, sum(potential) FROM {G}.vw_potential_zip GROUP BY 1"))
    assert {r["level"]: pytest.approx(float(r["potential"])) for r in rows} == expected
    trend = cube({"measures": ["competitor_trend.competitors"], "dimensions": ["competitor_trend.year_label"]})
    assert {r["year_label"]: int(r["competitors"]) for r in trend} == dict(
        db(f"SELECT year_label, sum(competitors) FROM {G}.vw_competitor_trend GROUP BY 1"))
    types = cube({"measures": ["competitor_type.sales_per_business"], "dimensions": ["competitor_type.competitor_type"]})
    expected = dict(db(f"SELECT competitor_type, sales_per_business FROM {G}.vw_competitor_type"))
    assert {r["competitor_type"]: pytest.approx(float(r["sales_per_business"])) for r in types} == expected


def test_standard_share_and_expansion_cubes_match_gold(cube, db) -> None:
    gaps = cube({"measures": ["industry_standard.revenue", "industry_standard.gap_a_year"],
                 "dimensions": ["industry_standard.standard"]})
    expected = {s: (r, g) for s, r, g in db(f"SELECT standard, revenue, gap_a_year FROM {G}.vw_industry_standard")}
    assert {r["standard"]: (float(r["revenue"]), float(r["gap_a_year"])) for r in gaps} == {
        k: pytest.approx(v) for k, v in expected.items()}
    share = cube({"measures": ["market_share.share_pct"], "dimensions": ["market_share.market"]})
    expected = dict(db(f"SELECT market, share_pct FROM {G}.vw_market_share"))
    assert {r["market"]: pytest.approx(float(r["share_pct"])) for r in share} == expected
    cities = cube({"measures": ["expansion_city.five_year_revenue"], "dimensions": ["expansion_city.city"],
                   "filters": [{"member": "expansion_city.is_recommended", "operator": "equals", "values": ["true"]}]})
    expected = dict(db(f"SELECT city, five_year_revenue FROM {G}.vw_expansion_city WHERE is_recommended"))
    assert {r["city"]: pytest.approx(float(r["five_year_revenue"])) for r in cities} == expected
    path = cube({"measures": ["expansion_path.revenue", "expansion_path.running_total"],
                 "dimensions": ["expansion_path.plan_year"], "order": {"expansion_path.plan_year": "asc"}})
    expected = db(f"SELECT plan_year, sum(revenue), max(running_total) FROM {G}.vw_expansion_path GROUP BY 1 ORDER BY 1")
    assert [(int(r["plan_year"]), float(r["revenue"]), float(r["running_total"])) for r in path] == [
        (y, pytest.approx(v), pytest.approx(t)) for y, v, t in expected]


def test_product_and_segment_cubes_match_gold(cube, db) -> None:
    rows = cube({"measures": ["product_potential.potential"],
                 "dimensions": ["product_potential.segment_name", "product_potential.category", "product_potential.level"]})
    expected = {(s, c, l): p for s, c, l, p in db(
        f"SELECT segment_name, category, level, sum(potential) FROM {G}.vw_product_potential GROUP BY ALL")}
    assert {(r["segment_name"], r["category"], r["level"]): pytest.approx(float(r["potential"])) for r in rows} == expected
    arc = cube({"measures": ["arc_cd.arc", "arc_cd.cd_pct", "arc_cd.revenue_per_unit"],
                "dimensions": ["arc_cd.segment_name", "arc_cd.category"]})
    expected = {(seg, cat): (a, c, u) for seg, cat, a, c, u in db(
        f"SELECT segment_name, category, arc, cd_pct, revenue_per_unit FROM {G}.vw_arc_cd")}
    assert {(r["segment_name"], r["category"]): (pytest.approx(float(r["arc"])), pytest.approx(float(r["cd_pct"])),
            pytest.approx(float(r["revenue_per_unit"]))) for r in arc} == expected
    value = cube({"measures": ["arc_cd.revenue_per_unit"], "dimensions": ["arc_cd.segment_name"],
                  "filters": [{"member": "arc_cd.segment_name", "operator": "notEquals", "values": ["All segments"]}]})
    expected = dict(db(f"SELECT segment_name, revenue_per_customer FROM {G}.vw_revenue_per_customer"))
    assert {r["segment_name"]: pytest.approx(float(r["revenue_per_unit"])) for r in value} == expected
    coverage = cube({"measures": ["data_coverage.months_of_data"], "dimensions": ["data_coverage.data_flag"]})
    assert [(int(r["months_of_data"]), r["data_flag"]) for r in coverage] == db(
        f"SELECT months_of_data, data_flag FROM {G}.vw_data_coverage")
    radius = cube({"measures": ["operating_radius_setting.radius_miles"],
                   "dimensions": ["operating_radius_setting.location_name"]})
    assert [(r["location_name"], float(r["radius_miles"])) for r in radius] == db(
        f"SELECT location_name, radius_miles FROM {G}.vw_operating_radius_setting")
    year1 = cube({"measures": ["expansion_city_segment.year1_revenue"], "dimensions": ["expansion_city_segment.city"],
                  "filters": [{"member": "expansion_city_segment.level", "operator": "equals", "values": ["Remarkable"]},
                              {"member": "expansion_city_segment.miles", "operator": "equals", "values": ["30"]}]})
    # segment rows are at the full level; the city view ramps year 1 up from there
    expected = dict(db(f"SELECT city, full_level_revenue FROM {G}.vw_expansion_city WHERE level = 'Remarkable' AND miles = 30"))
    assert {r["city"]: pytest.approx(float(r["year1_revenue"])) for r in year1} == expected

"""Customer Atlas geography views: distances, distance bands, and customers by zip code, city and state."""
from __future__ import annotations

import json
import math

import pytest

G = "gold_fcae_foodhub"


def test_geography_views_exist(gold_run, db) -> None:
    from pipelines.gold.build import GEOGRAPHY_VIEWS
    names = {r[0] for r in db("SELECT table_name FROM information_schema.tables WHERE table_schema = ? "
                              "AND table_type = 'VIEW'", [G])}
    assert set(GEOGRAPHY_VIEWS) <= names


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(a))


def test_distance_is_straight_line_miles(gold_run, db) -> None:
    rows = db(f"SELECT latitude, longitude, client_latitude, client_longitude, distance_miles "
              f"FROM {G}.vw_customer_distance")
    assert rows
    for lat, lon, clat, clon, miles in rows:
        assert miles == pytest.approx(haversine(lat, lon, clat, clon), abs=0.01)


def test_every_buyer_has_a_distance(gold_run, db) -> None:
    buyers = db(f"SELECT count(DISTINCT customer_key) FROM {G}.fact_transaction WHERE amount > 0")[0][0]
    assert db(f"SELECT count(DISTINCT customer_key) FROM {G}.vw_customer_distance "
              f"WHERE distance_miles IS NOT NULL")[0][0] == buyers


def test_bands_follow_the_rule(gold_run, foodhub, db) -> None:
    target = foodhub["atlas"]["distance_bands"]["coverage_target"]
    edges = set(float(e) for e in foodhub["atlas"]["distance_bands"]["edges_miles"])
    for (loc,) in db(f"SELECT DISTINCT client_location_key FROM {G}.vw_distance_bands"):
        bands = db(f"SELECT band_order, min_miles, max_miles FROM {G}.vw_distance_bands "
                   f"WHERE client_location_key = ? ORDER BY band_order", [loc])
        closed = [b for b in bands if b[2] is not None]
        assert 3 <= len(closed) <= 5
        assert bands[-1][2] is None and bands[-1][1] == closed[-1][2]  # open band after the outer edge
        assert closed[0][1] == 0
        for prev, nxt in zip(closed, closed[1:]):
            assert nxt[1] == prev[2]  # bands touch, no gaps
        distances = [r[0] for r in db(f"SELECT distance_miles FROM {G}.vw_customer_distance "
                                      f"WHERE client_location_key = ?", [loc])]
        outer = closed[-1][2]
        share = sum(d <= outer for d in distances) / len(distances)
        if share >= target:  # the outer edge is the smallest candidate that reaches the target
            smaller = [e for e in edges if e < outer]
            assert all(sum(d <= e for d in distances) / len(distances) < target for e in smaller)
        else:
            assert outer == max(edges)


def test_ring_polygons_are_closed_rings(gold_run, db) -> None:
    rows = db(f"SELECT ring_polygon, min_miles, max_miles FROM {G}.vw_distance_bands")
    for polygon, min_miles, max_miles in rows:
        if max_miles is None:
            assert polygon is None
            continue
        rings = json.loads(polygon)
        assert len(rings) == (2 if min_miles > 0 else 1)  # outer edge, plus a hole for the inner edge
        for ring in rings:
            assert len(ring) == 73 and ring[0] == ring[-1]  # closed circle
            assert all(-180 <= lon <= 180 and -90 <= lat <= 90 for lon, lat in ring)


def test_band_rows_give_running_coverage(gold_run, db) -> None:
    rows = db(f"""SELECT band_order, count(DISTINCT customer_id) FILTER (WHERE in_band),
                         count(DISTINCT customer_id)
                  FROM {G}.vw_customer_distance_band GROUP BY band_order ORDER BY band_order""")
    running = 0
    for _, in_band, inside in rows:
        running += in_band
        assert inside == running
    buyers = db(f"SELECT count(DISTINCT customer_key) FROM {G}.fact_transaction WHERE amount > 0")[0][0]
    assert rows[-1][2] == buyers  # the open band holds everyone


def test_each_customer_is_in_exactly_one_band_per_year(gold_run, db) -> None:
    dupes = db(f"""SELECT customer_id, analysis_year, client_location FROM {G}.vw_customer_distance_band
                   WHERE in_band GROUP BY ALL HAVING count(*) <> 1""")
    assert dupes == []


def test_geography_levels_reconcile_to_the_fact(gold_run, db) -> None:
    fact_total = db(f"SELECT sum(amount) FROM {G}.fact_transaction")[0][0]
    buyers = db(f"SELECT count(DISTINCT customer_key) FROM {G}.fact_transaction WHERE amount > 0")[0][0]
    rows = db(f"SELECT geography_level, count(DISTINCT customer_id), sum(revenue) "
              f"FROM {G}.vw_customer_geography GROUP BY 1")
    assert {r[0] for r in rows} == {"Zip code", "City", "State"}
    for _, customers, revenue in rows:
        assert customers == buyers
        assert revenue == fact_total


def test_band_revenue_reconciles_to_buyer_revenue(gold_run, db) -> None:
    in_band = db(f"SELECT sum(revenue) FROM {G}.vw_customer_distance_band WHERE in_band")[0][0]
    by_geo = db(f"SELECT sum(revenue) FROM {G}.vw_customer_geography WHERE geography_level = 'Zip code'")[0][0]
    assert in_band == by_geo


def test_operating_radius_follows_distances(gold_run, db) -> None:
    rows = db(f"SELECT scope, scope_value, customers, half_miles, reach_miles, furthest_miles, "
              f"revenue_inside_half_pct FROM {G}.vw_operating_radius")
    scopes = {r[0] for r in rows}
    assert scopes == {"All customers", "Segment", "Year"}
    distances = sorted(r[0] for r in db(f"SELECT distance_miles FROM {G}.vw_customer_distance"))
    everyone = next(r for r in rows if r[0] == "All customers")
    assert everyone[2] == len(distances)
    assert everyone[5] == pytest.approx(max(distances), abs=0.05)
    for _, _, customers, half, reach, furthest, pct in rows:
        assert 0 < half <= reach <= furthest and 0 <= pct <= 100 and customers > 0
    segments = sum(r[2] for r in rows if r[0] == "Segment")
    assert segments == everyone[2]  # each customer has one segment


def test_foundation_summary_export(gold_run, settings, foodhub, db) -> None:
    from pipelines.common.config import website_export_file
    data = json.loads(website_export_file(settings, foodhub).read_text())
    m = data["metrics"]
    assert m["lines_received"] == db("SELECT count(*) FROM bronze_fcae_foodhub.transactions")[0][0]
    assert m["clean_lines"] == db(f"SELECT count(*) FROM {G}.fact_transaction")[0][0]
    assert m["customers"] == db(f"SELECT count(*) FROM {G}.dim_customer")[0][0]
    assert m["lines_received"] >= m["clean_lines"] and m["mapped_customers"] <= m["customers"]
    names = [c["check"] for c in data["checks"]]
    assert names and len(names) == len(set(names))  # one run only
    assert all(c["status"] in {"pass", "fixed", "warning", "rejected"} for c in data["checks"])

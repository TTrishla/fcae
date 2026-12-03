"""Build the "Customer Atlas: where customers are" dashboard in Superset from code.

Wireframe: https://claude.ai/artifact/RMjwLdbJZ4zZM3oCedFe8x
Every number comes from Cube (cubes customer_geography and distance_band, built on the gold geography
views): charts ask for Cube measures with MEASURE(...) and never aggregate on top. Maps use
OpenStreetMap tiles (no Mapbox key). Re-running replaces the dashboard and its charts.

Usage (Superset and Cube running): make superset-atlas
"""
from __future__ import annotations

import json
import math
from typing import Any

from build_dashboard import (BASE, WEBSITE_ORIGINS, Superset, dataset_ids, grid_positions, heading, markdown,
                             metric, native_filter, query_context, where)

TITLE = "Customer Atlas: where customers are"
SLUG = "customer-atlas-geography"
DATASETS = ["customer_geography", "distance_band"]
BASEMAP = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"  # allowed by Superset's default CSP
PIN_BLUE = {"r": 29, "g": 78, "b": 216, "a": 1}


def column(name: str, label: str) -> dict[str, Any]:
    """A column shown under a friendlier header."""
    return {"expressionType": "SQL", "sqlExpression": name, "label": label}


def map_params(viewport: dict[str, float]) -> dict[str, Any]:
    """Settings shared by both maps: OpenStreetMap streets, fitted to the data, flat."""
    return {"mapbox_style": BASEMAP, "autozoom": True, "viewport": viewport, "filter_nulls": True,
            "row_limit": 5000, "adhoc_filters": []}


def rings_viewport(api: Superset, ds_id: int, width_px: int = 380) -> dict[str, float]:
    """Centre the ring map on the client location(s) and zoom so the outer band fits with a margin.

    deck.gl's auto-fit cannot read polygons with holes, so the view is set from the data instead.
    """
    q = {"columns": ["client_latitude", "client_longitude"],
         "metrics": [metric("MEASURE(outer_miles)", "outer")], "filters": []}
    rows = api.post("/api/v1/chart/data", json.loads(query_context(
        {"params": {"viz_type": "table", "datasource": f"{ds_id}__table"}, "query": q}, ds_id)))["result"][0]["data"]
    lat = sum(r["client_latitude"] for r in rows) / len(rows)
    lon = sum(r["client_longitude"] for r in rows) / len(rows)
    radius = max(r["outer"] for r in rows)
    metres_per_px = 2.5 * radius * 1609.34 / width_px  # outer circle diameter plus 25% margin
    zoom = math.log2(78271.5 * math.cos(math.radians(lat)) / metres_per_px)  # 512-px web-mercator tiles
    return {"longitude": lon, "latitude": lat, "zoom": round(zoom, 2), "bearing": 0, "pitch": 0}


def chart_specs(ds: dict[str, int], ring_view: dict[str, float]) -> list[dict[str, Any]]:
    viewport = {**ring_view, "zoom": ring_view["zoom"] - 0.3}  # starting view for the pin map (auto-fits)
    customers = metric("MEASURE(customers)", "Customers")
    b2b = metric("MEASURE(b2b_customers)", "B2B")
    b2c = metric("MEASURE(b2c_customers)", "B2C")
    revenue = metric("MEASURE(revenue)", "Revenue")
    zip_level = [where("geography_level", "==", "Zip code")]
    specs: list[dict[str, Any]] = []

    # 1. One pin per zip code with customers; hover shows the zip's customers and revenue.
    specs.append({
        "key": "map", "title": "Customer map: one pin per zip code", "dataset": "customer_geography",
        "viz": "deck_scatter",
        "params": {**map_params(viewport),
                   "spatial": {"type": "latlong", "latCol": "latitude", "lonCol": "longitude"},
                   "adhoc_filters": zip_level,
                   "metrics": [customers, b2b, b2c, revenue],
                   "point_radius_fixed": {"type": "fix", "value": 400}, "point_unit": "radius_m",
                   "min_radius": 8, "max_radius": 8, "multiplier": 1, "color_picker": PIN_BLUE,
                   "tooltip_contents": [
                       {"item_type": "column", "column_name": "zip_code", "verbose_name": "Zip code"},
                       {"item_type": "column", "column_name": "city", "verbose_name": "City"},
                       {"item_type": "column", "column_name": "state", "verbose_name": "State"},
                       *({"item_type": "metric", "metric_name": m["label"], "label": m["label"],
                          "verbose_name": m["label"]} for m in (customers, b2b, b2c, revenue))]},
        "query": {"columns": ["longitude", "latitude", "zip_code", "city", "state"],
                  "metrics": [customers, b2b, b2c, revenue], "filters": zip_level},
    })

    # 2. Top 10 zip codes, cities or states (the Geography filter picks the level).
    specs.append({
        "key": "top10", "title": "Top 10 by customers", "dataset": "customer_geography", "viz": "table",
        "params": {"query_mode": "aggregate", "groupby": [column("geography_name", "Area")],
                   "metrics": [customers, b2b, b2c, revenue], "timeseries_limit_metric": customers,
                   "order_desc": True, "row_limit": 10, "adhoc_filters": [], "include_search": False,
                   "show_cell_bars": True, "color_pn": False, "allow_rearrange_columns": False,
                   "column_config": {"Customers": {"d3NumberFormat": ",.0f"},
                                     "B2B": {"d3NumberFormat": ",.0f", "showCellBars": False},
                                     "B2C": {"d3NumberFormat": ",.0f", "showCellBars": False},
                                     "Revenue": {"d3NumberFormat": "$,.0f", "showCellBars": False}}},
        "query": {"columns": [column("geography_name", "Area")], "metrics": [customers, b2b, b2c, revenue],
                  "filters": zip_level, "orderby": [[customers, False]]},
    })

    # 3. Distance bands as rings around each client location, shaded by customers per square mile.
    density = metric("MEASURE(density)", "Customers per sq mile")
    specs.append({
        "key": "rings", "title": "Customer density by distance band", "dataset": "distance_band",
        "viz": "deck_polygon",
        "params": {**map_params(ring_view), "autozoom": False, "line_column": "ring_polygon", "line_type": "json",
                   "metric": density, "point_radius_fixed": {"type": "fix", "value": 0},
                   "reverse_long_lat": False, "filled": True, "stroked": True, "extruded": False,
                   "line_width": 2, "line_width_unit": "pixels", "opacity": 70,
                   "stroke_color_picker": {"r": 255, "g": 255, "b": 255, "a": 1},
                   "color_scheme_type": "linear_palette", "linear_color_scheme": "fcae_blue_scale",
                   "legend_position": "tr", "legend_format": ".2f", "num_buckets": 5,
                   "tooltip_contents": [
                       {"item_type": "column", "column_name": "band_label", "verbose_name": "Band"},
                       {"item_type": "metric", "metric_name": "Customers per sq mile",
                        "label": "Customers per sq mile", "verbose_name": "Customers per sq mile"}]},
        "query": {"columns": ["ring_polygon", "band_label"], "metrics": [density],
                  "filters": [{"subject": "ring_polygon", "operator": "IS NOT NULL", "comparator": None}]},
    })

    # 4. The bands as a table: customers, share, running coverage, density.
    band_metrics = [metric("MEASURE(outer_miles)", "Outer edge (miles)"),
                    metric("MEASURE(customers_in_band)", "Customers"),
                    metric("MEASURE(band_share_pct)", "Share %"),
                    metric("MEASURE(coverage_pct)", "Coverage %"),
                    metric("MEASURE(density)", "Per sq mile")]
    specs.append({
        "key": "bands", "title": "Distance bands: customers and coverage", "dataset": "distance_band",
        "viz": "table",
        "params": {"query_mode": "aggregate", "groupby": [column("band_label", "Band")], "metrics": band_metrics,
                   "timeseries_limit_metric": band_metrics[0], "order_desc": False, "row_limit": 10,
                   "adhoc_filters": [], "include_search": False, "show_cell_bars": False,
                   "column_config": {"Outer edge (miles)": {"d3NumberFormat": ",.0f"},
                                     "Customers": {"d3NumberFormat": ",.0f"},
                                     "Share %": {"d3NumberFormat": ",.0f"},
                                     "Coverage %": {"d3NumberFormat": ",.0f"},
                                     "Per sq mile": {"d3NumberFormat": ",.2f"}},
                   "conditional_formatting": [{"colorScheme": "#1D4ED8", "column": "Coverage %",
                                               "operator": "≥", "targetValue": 85}]},
        "query": {"columns": [column("band_label", "Band")], "metrics": band_metrics, "filters": [],
                  "orderby": [[band_metrics[0], True]]},
    })
    for spec in specs:
        spec["params"].update({"viz_type": spec["viz"], "datasource": f"{ds[spec['dataset']]}__table"})
    return specs


def layout(charts: dict[str, int], titles: dict[str, str]) -> dict[str, Any]:
    def chart(key: str, width: int, height: int) -> dict[str, Any]:
        return {"type": "CHART", "meta": {"chartId": charts[key], "width": width, "height": height,
                                          "sliceName": titles[key]}}
    rows = [
        [markdown(heading("Customer map", "One pin per zip code with customers. Hover a pin for its customers "
                                          "and revenue. Scroll or use + and − to zoom; drag to move."), 7, 12),
         markdown(heading("Top 10 by customers", "Zip codes, cities or states: pick one with the Geography "
                                                 "filter. Fewer than 10 rows means fewer areas."), 5, 12)],
        [chart("map", 7, 84), chart("top10", 5, 84)],
        [markdown(heading("Customer density by distance from the client location",
                          "Darker ring = more customers per square mile. The bands are set so the last one "
                          "covers at least 85% of customers where the data allows."), 12, 10)],
        [chart("rings", 6, 90), chart("bands", 6, 90)],
    ]
    return grid_positions(rows, TITLE)


def single_select_filter(name: str, column: str, ds_id: int, default: str, excluded: list[int]) -> dict[str, Any]:
    """A one-value, always-set filter (the geography level), applied to the charts not excluded."""
    f = native_filter(name, column, ds_id)
    f["controlValues"].update({"multiSelect": False, "enableEmptyFilter": True})
    f["defaultDataMask"] = {"extraFormData": {"filters": [{"col": column, "op": "IN", "val": [default]}]},
                            "filterState": {"value": [default]}, "ownState": {}}
    f["scope"] = {"rootPath": ["ROOT_ID"], "excluded": excluded}
    return f


def build() -> str:
    api = Superset()
    ds = dataset_ids(api, DATASETS)
    for old in api.find("dashboard", "slug", SLUG):  # replace: remove the old dashboard and its charts
        for c in api.get(f"/api/v1/dashboard/{old['id']}/charts")["result"]:
            api.delete(f"/api/v1/chart/{c['id']}")
        api.delete(f"/api/v1/dashboard/{old['id']}")

    dash_id = api.post("/api/v1/dashboard/", {"dashboard_title": TITLE, "slug": SLUG, "published": True})["id"]
    charts, titles = {}, {}
    for spec in chart_specs(ds, rings_viewport(api, ds["distance_band"])):
        ds_id = ds[spec["dataset"]]
        charts[spec["key"]] = api.post("/api/v1/chart/", {
            "slice_name": spec["title"], "viz_type": spec["viz"], "datasource_id": ds_id,
            "datasource_type": "table", "params": json.dumps(spec["params"]),
            "query_context": query_context(spec, ds_id), "dashboards": [dash_id]})["id"]
        titles[spec["key"]] = spec["title"]

    geo = ds["customer_geography"]
    metadata = {"color_scheme": "fcae_blues", "refresh_frequency": 0, "cross_filters_enabled": False,
                "native_filter_configuration": [
                    native_filter("Year", "analysis_year_label", geo),
                    native_filter("Segment", "segment_name", geo),
                    native_filter("Client location", "client_location", geo),
                    single_select_filter("Geography", "geography_level", geo, "Zip code",
                                         excluded=[charts["map"]])]}
    positions = layout(charts, titles)
    api.put(f"/api/v1/dashboard/{dash_id}", {"position_json": json.dumps(positions),
                                             "json_metadata": json.dumps({**metadata, "positions": positions})})
    api.post(f"/api/v1/dashboard/{dash_id}/embedded", {"allowed_domains": WEBSITE_ORIGINS})

    failed = []
    for key, chart_id in charts.items():  # every chart must return rows from Cube
        r = api.s.get(f"{BASE}/api/v1/chart/{chart_id}/data/", timeout=120)
        rows = r.json().get("result", [{}])[0].get("rowcount", 0) if r.ok else 0
        print(f"  {key:6} {rows} rows")
        if not rows:
            failed.append(f"{key}: {r.status_code} {r.text[:300]}")
    if failed:
        raise SystemExit("Charts without data:\n  " + "\n  ".join(failed))
    return f"{BASE}/superset/dashboard/{SLUG}/"


if __name__ == "__main__":
    print(f"{TITLE}: {build()}")

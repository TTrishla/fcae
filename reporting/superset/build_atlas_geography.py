"""Build the "Customer Atlas: where customers are" dashboard in Superset from code.

Wireframe: https://claude.ai/artifact/RMjwLdbJZ4zZM3oCedFe8x
Map and top 10. The distance-band density moved to the operating radius dashboard
(build_atlas_radius.py). Every number comes from Cube (cubes customer_geography and distance_band, built on
the gold geography views): charts ask for Cube measures with MEASURE(...) and never aggregate on top. Maps use
OpenStreetMap tiles (no Mapbox key). Re-running replaces the dashboard and its charts.

Usage (Superset and Cube running): make superset-atlas
"""
from __future__ import annotations

import json
import math
from typing import Any

from build_dashboard import (Superset, dataset_ids, grid_positions, heading, markdown, metric, native_filter,
                             publish, query_context, where)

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
    top_order = metric("MEASURE(top_order)", "Order")  # most customers first; ties: higher revenue first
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

    # 2. Top 10 zip codes, cities or states (the Geography filter picks the level); ties go to higher revenue.
    specs.append({
        "key": "top10", "title": "Top 10 by customers", "dataset": "customer_geography", "viz": "table",
        "params": {"query_mode": "aggregate", "groupby": [column("geography_name", "Area")],
                   "metrics": [customers, b2b, b2c, revenue], "timeseries_limit_metric": top_order,
                   "order_desc": True, "row_limit": 10, "adhoc_filters": [], "include_search": False,
                   "show_cell_bars": True, "color_pn": False, "allow_rearrange_columns": False,
                   "column_config": {"Customers": {"d3NumberFormat": ",.0f"},
                                     "B2B": {"d3NumberFormat": ",.0f", "showCellBars": False},
                                     "B2C": {"d3NumberFormat": ",.0f", "showCellBars": False},
                                     "Revenue": {"d3NumberFormat": "$,.0f", "showCellBars": False}}},
        "query": {"columns": [column("geography_name", "Area")], "metrics": [customers, b2b, b2c, revenue],
                  "filters": zip_level, "orderby": [[top_order, False]]},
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
                                                 "filter. Ties go to the higher revenue."), 5, 12)],
        [chart("map", 7, 90), chart("top10", 5, 90)],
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
    geo = ds["customer_geography"]

    def filters(charts: dict[str, int]) -> list[dict[str, Any]]:
        return [native_filter("Year", "analysis_year_label", geo),
                native_filter("Segment", "segment_name", geo),
                native_filter("Client location", "client_location", geo),
                single_select_filter("Geography", "geography_level", geo, "Zip code", excluded=[charts["map"]])]
    return publish(api, TITLE, SLUG, chart_specs(ds, rings_viewport(api, ds["distance_band"])), layout, filters)


if __name__ == "__main__":
    print(f"{TITLE}: {build()}")

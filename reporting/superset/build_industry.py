"""Build the four "Industry Analysis" dashboards in Superset from code.

Wireframe: https://claude.ai/artifact/51VJzKsv8KyiFnu9z44qkN (pages 5a to 5d)
  industry-competitors   how many competitors, how big, are they growing, where they are
  industry-standard      what a business like the client makes, and the gap in dollars
  industry-share         the market in dollars and the client's share of it
  industry-penetration   penetration by zip code, benchmark levels, distance bands, potential
Every number comes from Cube (semantic/model/cubes/market.js on the gold market views). Charts are
vertical columns, never horizontal bars.

Usage (Superset and Cube running): make superset-industry   (or: python build_industry.py competitors)
"""
from __future__ import annotations

import json
import sys
from typing import Any, Callable

from build_atlas_geography import column, map_params, rings_viewport
from build_dashboard import (Superset, dataset_ids, grid_positions, heading, markdown, metric, native_filter,
                             publish, query_context, where)

BLUE = "#1D4ED8"
Spec = dict[str, Any]


# ---------- chart helpers (shared with build_expansion.py)

def kpi(key: str, title: str, dataset: str, measure: str, fmt: str, subheader: str,
        filters: list[dict[str, Any]] | None = None) -> Spec:
    m = metric(f"MEASURE({measure})", title)
    f = filters or []
    return {"key": key, "title": title, "dataset": dataset, "viz": "big_number_total",
            "params": {"metric": m, "adhoc_filters": f, "subheader": subheader, "y_axis_format": fmt,
                       "header_font_size": 0.3, "subheader_font_size": 0.15},
            "query": {"columns": [], "metrics": [m], "filters": f}}


def columns_chart(key: str, title: str, dataset: str, x: str, measures: list[tuple[str, str]], fmt: str,
                  order: str | None = None, ascending: bool = True, filters: list[dict[str, Any]] | None = None,
                  groupby: list[str] | None = None, stack: bool = False) -> Spec:
    """Vertical columns: x on the bottom, one or more measures; order = a measure that sets the x order."""
    metrics = [metric(f"MEASURE({m})", label) for m, label in measures]
    f = filters or []
    params: dict[str, Any] = {"x_axis": x, "metrics": metrics, "groupby": groupby or [], "adhoc_filters": f,
                              "orientation": "vertical", "row_limit": 100, "show_value": True,
                              "show_legend": bool(groupby) or len(metrics) > 1, "legendOrientation": "top",
                              "y_axis_format": fmt, "color_scheme": "fcae_blues", "x_axis_title": "",
                              "y_axis_title": "", "stack": "Stack" if stack else None, "rich_tooltip": True,
                              "xAxisLabelInterval": "0"}  # every label, never every other one
    query_metrics = list(metrics)
    orderby: list[Any] = []
    if order:
        o = metric(f"MEASURE({order})", "Order")
        params.update({"x_axis_sort": "Order", "x_axis_sort_asc": ascending, "timeseries_limit_metric": o})
        query_metrics.append(o)
        orderby = [[o, ascending]]
    return {"key": key, "title": title, "dataset": dataset, "viz": "echarts_timeseries_bar", "params": params,
            "query": {"columns": [x, *(groupby or [])], "metrics": query_metrics, "filters": f, "orderby": orderby}}


def line_chart(key: str, title: str, dataset: str, x: str, measures: list[tuple[str, str]], fmt: str,
               order: str, filters: list[dict[str, Any]] | None = None) -> Spec:
    metrics = [metric(f"MEASURE({m})", label) for m, label in measures]
    o = metric(f"MEASURE({order})", "Order")
    f = filters or []
    return {"key": key, "title": title, "dataset": dataset, "viz": "echarts_timeseries_line",
            "params": {"x_axis": x, "metrics": metrics, "groupby": [], "adhoc_filters": f, "row_limit": 100,
                       "x_axis_sort": "Order", "x_axis_sort_asc": True, "timeseries_limit_metric": o,
                       "y_axis_format": fmt, "show_legend": True, "legendOrientation": "top", "rich_tooltip": True,
                       "markerEnabled": True, "markerSize": 6, "color_scheme": "fcae_blues", "x_axis_title": "",
                       "y_axis_title": "", "show_value": True, "xAxisLabelInterval": "0"},
            "query": {"columns": [x], "metrics": [*metrics, o], "filters": f, "orderby": [[o, True]]}}


def table(key: str, title: str, dataset: str, cols: list[tuple[str, str]], measures: list[tuple[str, str, str]],
          order: str, descending: bool = False, filters: list[dict[str, Any]] | None = None,
          limit: int = 50, highlight: tuple[str, str, Any] | None = None) -> Spec:
    """A table: cols = (dimension, header); measures = (measure, header, d3 format); order = measure."""
    groupby = [column(c, h) for c, h in cols]
    metrics = [metric(f"MEASURE({m})", h) for m, h, _ in measures]
    o = metric(f"MEASURE({order})", "Order") if order not in {m for m, _, _ in measures} else \
        metrics[[m for m, _, _ in measures].index(order)]
    f = filters or []
    params: dict[str, Any] = {
        "query_mode": "aggregate", "groupby": groupby, "metrics": metrics, "timeseries_limit_metric": o,
        "order_desc": descending, "row_limit": limit, "adhoc_filters": f, "include_search": False,
        "show_cell_bars": False, "allow_rearrange_columns": False,
        "column_config": {h: {"d3NumberFormat": fmt} for _, h, fmt in measures}}
    if highlight:
        col, op, value = highlight
        params["conditional_formatting"] = [{"colorScheme": BLUE, "column": col, "operator": op,
                                             "targetValue": value}]
    return {"key": key, "title": title, "dataset": dataset, "viz": "table", "params": params,
            "query": {"columns": groupby, "metrics": metrics, "filters": f, "orderby": [[o, not descending]]}}


def tilted(spec: Spec, degrees: int = 30) -> Spec:
    """Tilt the x labels: Superset hides a label that would overlap its neighbour (e.g. "Remarkable")."""
    spec["params"]["xAxisLabelRotation"] = degrees
    return spec


def log_scale(spec: Spec) -> Spec:
    """A log value axis, for columns many times apart (a small business next to much bigger ones)."""
    spec["params"].update({"logAxis": True, "minorSplitLine": False})
    return spec


def finish(specs: list[Spec], ds: dict[str, int]) -> list[Spec]:
    for spec in specs:
        spec["params"].update({"viz_type": spec["viz"], "datasource": f"{ds[spec['dataset']]}__table"})
    return specs


def rows_layout(title: str, rows: list[list[Any]]) -> Callable[[dict[str, int], dict[str, str]], dict[str, Any]]:
    """rows: lists of ("chart", key, width, height) or ("text", html, width, height)."""
    def build(charts: dict[str, int], titles: dict[str, str]) -> dict[str, Any]:
        grid = []
        for row in rows:
            items = []
            for kind, ref, width, height in row:
                if kind == "chart":
                    items.append({"type": "CHART", "meta": {"chartId": charts[ref], "width": width,
                                                            "height": height, "sliceName": titles[ref]}})
                else:
                    items.append(markdown(ref, width, height))
            grid.append(items)
        return grid_positions(grid, title)
    return build


def text(title: str, note: str = "", width: int = 12, height: int = 9) -> tuple[str, str, int, int]:
    return ("text", heading(title, note), width, height)


def note(html: str, width: int = 12, height: int = 12) -> tuple[str, str, int, int]:
    return ("text", f'<div style="color:#374151;font-size:13px;line-height:1.5">{html}</div>', width, height)


def chart(key: str, width: int, height: int) -> tuple[str, str, int, int]:
    return ("chart", key, width, height)


# ---------- 5a. Your competitors

def competitors(api: Superset) -> str:
    title, slug = "Industry Analysis: your competitors", "industry-competitors"
    ds = dataset_ids(api, ["competitor_change", "competitor_trend", "competitor_zip", "competitor_type"])
    closest = [where("is_closest", "==", True)]
    view = area_view(api)
    competitors_metric = metric("MEASURE(competitors)", "Competitors")
    customers_metric = metric("MEASURE(customers)", "Your customers")
    specs = [
        kpi("now", "Competitors within your radius", "competitor_change", "competitors_latest", ",.0f",
            "grocery and food wholesalers, latest year"),
        kpi("since_first", "Change since the first year", "competitor_change", "change_since_first_pct", "+,.0f",
            "% change in competitors"),
        kpi("last_year", "Change in the last year", "competitor_change", "change_last_year_pct", "+,.0f",
            "% change in competitors"),
        kpi("average", "Average produce wholesaler", "competitor_type", "sales_per_business", "$,.0f",
            "sales a year, metro area", closest),
        columns_chart("trend", "Competitors by year", "competitor_trend", "year_label",
                      [("competitors", "Competitors")], ",.0f", order="year_min"),
        {"key": "heatmap", "title": "Where competitors are", "dataset": "competitor_zip", "viz": "deck_heatmap",
         "params": {**map_params(view), "autozoom": False,
                    "spatial": {"type": "latlong", "latCol": "latitude", "lonCol": "longitude"},
                    "size": competitors_metric, "metric": competitors_metric, "linear_color_scheme": "fcae_blue_scale",
                    "intensity": 1, "radius_pixels": 40, "aggregation": "SUM",
                    "tooltip_contents": [
                        {"item_type": "column", "column_name": "zip_code", "verbose_name": "Zip code"},
                        {"item_type": "column", "column_name": "city", "verbose_name": "City"},
                        *({"item_type": "metric", "metric_name": m["label"], "label": m["label"],
                           "verbose_name": m["label"]} for m in (competitors_metric, customers_metric))]},
         "query": {"columns": ["longitude", "latitude", "zip_code", "city"],
                   "metrics": [competitors_metric, customers_metric], "filters": []}},
        table("types", "Competitors in the metro area, by type", "competitor_type",
              [("competitor_type", "Official name (industry code)")],
              [("businesses", "Businesses", ",.0f"), ("sales", "Sales a year", "$,.0f"),
               ("sales_per_business", "Average per business", "$,.0f"), ("employees", "Employees", ",.0f")],
              order="figure_order_min"),
    ]
    rows = [
        [text("Your competitors: how many, how big, and are they growing",
              "Food and grocery wholesalers near you, from free US Census data")],
        [chart("now", 3, 24), chart("since_first", 3, 24), chart("last_year", 3, 24), chart("average", 3, 24)],
        [text("Are they growing?", "Grocery and food wholesalers inside your radius, by year (US Census ZIP Code "
                                   "Business Patterns, Grocery and Related Product Merchant Wholesalers)", 6, 12),
         text("Where they are", "Darker = more competitors in the zip code. Hover for your customers there", 6, 12)],
        [chart("trend", 6, 60), chart("heatmap", 6, 60)],
        [text("How big they are", "Competitors in the metro area by type, from the 2022 Economic Census. The "
                                  "fresh produce wholesalers are your closest competitors")],
        [chart("types", 12, 40)],
        [note("Fewer competitors means less competition for the same customers. Competitors are also the "
              "businesses you could buy to grow faster (see Expansion Blueprint).", 12, 8)],
    ]
    return publish(api, title, slug, finish(specs, ds), rows_layout(title, rows), lambda charts: [])


def area_view(api: Superset) -> dict[str, float]:
    """Map view around the client location: reuse the operating-radius ring view."""
    return rings_viewport(api, dataset_ids(api, ["distance_band"])["distance_band"])


# ---------- 5b. Industry standard

def standard(api: Superset) -> str:
    title, slug = "Industry Analysis: industry standard", "industry-standard"
    ds = dataset_ids(api, ["industry_standard"])
    you = [where("standard_order", "==", 0)]
    target = [where("is_target", "==", True)]
    small = [where("standard_order", "==", 21)]
    specs = [
        kpi("you", "Your revenue", "industry_standard", "revenue", "$,.0f", "last 12 months", you),
        kpi("median", "Median food hub", "industry_standard", "revenue", "$,.0f",
            "2025 National Food Hub Survey", target),
        kpi("gap", "Your gap to the median", "industry_standard", "gap_a_year", "$,.0f", "more a year", target),
        kpi("small", "Small produce wholesaler", "industry_standard", "revenue", "$,.0f",
            "fewer than 5 staff, in your state", small),
        log_scale(columns_chart("compare", "What a typical business like yours makes", "industry_standard",
                                "standard", [("revenue", "Revenue a year")], "$,.3s", order="standard_order_min",
                                filters=[where("standard_order", "!=", 12)])),
        table("gaps", "Your gap, in dollars", "industry_standard",
              [("standard", "Standard"), ("source", "Source")],
              [("revenue", "Revenue a year", "$,.0f"), ("gap_a_year", "Your gap a year", "$,.0f"),
               ("gap_over_years", "Gap over 5 years", "$,.0f")],
              order="standard_order_min",
              filters=[where("standard_order", ">", 10), where("standard_order", "<", 30)]),
    ]
    rows = [
        [text("Industry standard: what a business like yours makes",
              "Your revenue next to food hubs and wholesalers, and the gap in dollars")],
        [chart("you", 3, 24), chart("median", 3, 24), chart("gap", 3, 24), chart("small", 3, 24)],
        [text("What a typical business like yours makes",
              "Revenue a year. Each step up the scale is 10 times the one below, so your column stays visible "
              "next to businesses many times bigger. Read the dollar labels")],
        [chart("compare", 12, 60)],
        [text("Your gap, in dollars", "How much more you would make a year at each standard, and over 5 years")],
        [chart("gaps", 12, 36)],
        [note("Gap over 5 years = gap a year × 5, before growth. The median food hub is the fair target; "
              "wholesalers are much bigger businesses and show the ceiling. A food hub in operation 2 years or "
              "less makes under $400K, so its gap is an upper bound.", 12, 9)],
        [text("Industry penetration", "What share of the market food hubs usually reach")],
        [note("No free source counts how many customers food hubs have, so this page compares revenue instead. "
              "Industry penetration can be added later from paid industry data.", 12, 8)],
    ]
    return publish(api, title, slug, finish(specs, ds), rows_layout(title, rows), lambda charts: [])


# ---------- 5c. Your share

def share(api: Superset) -> str:
    title, slug = "Industry Analysis: your share", "industry-share"
    ds = dataset_ids(api, ["market_share", "share_scenario"])
    main_b2b = [where("segment_name", "==", "b2b"), where("is_main", "==", True)]
    specs = [
        kpi("market", "Fresh produce wholesale market", "market_share", "market_dollars", "$,.0f",
            "metro area, sales a year", main_b2b),
        kpi("sales", "Your business sales", "market_share", "your_revenue", "$,.0f", "B2B, last 12 months", main_b2b),
        kpi("share", "Your share: $1 in every", "market_share", "one_in", "$,.2s",
            "spent with fresh produce wholesalers is yours", main_b2b),
        kpi("tenth", "Each 0.1% of the market", "market_share", "value_per_tenth_pct", "$,.0f", "a year", main_b2b),
        columns_chart("scenarios", "What each share of the market is worth", "share_scenario", "scenario",
                      [("revenue", "Revenue a year")], "$,.0f", order="revenue"),
        table("b2b", "Business customers (B2B)", "market_share", [("market", "Market")],
              [("market_dollars", "Sales a year", "$,.0f"), ("share_pct", "Your share %", ",.4f")],
              order="market_order_min", filters=[where("segment_name", "==", "b2b")]),
        table("b2c", "Household customers (B2C)", "market_share", [("market", "Market")],
              [("market_dollars", "Spending a year", "$,.0f"), ("share_pct", "Your share %", ",.4f")],
              order="market_order_min", filters=[where("segment_name", "==", "b2c")]),
    ]
    rows = [
        [text("Your share: how much of the market you have",
              "The market in dollars, your sales against it, and what each share is worth")],
        [chart("market", 3, 24), chart("sales", 3, 24), chart("share", 3, 24), chart("tenth", 3, 24)],
        [text("What each share of the market is worth",
              "Business (B2B) revenue a year at each share of the fresh produce wholesale market")],
        [chart("scenarios", 12, 60)],
        [text("Business customers (B2B)", "Grocers, restaurants and schools buy fresh produce from wholesalers",
              6, 12),
         text("Household customers (B2C)", "Households earning $75K+ inside your radius: what they spend on "
                                           "food a year", 6, 12)],
        [chart("b2b", 6, 26), chart("b2c", 6, 26)],
        [note("Sources: 2022 Economic Census, wholesale trade (market = sales of all wholesalers in the area); "
              "BLS Consumer Expenditure Surveys 2023, Table 1203 (spending by income); Census American Community "
              "Survey 2023 (households by income).", 12, 8)],
    ]
    return publish(api, title, slug, finish(specs, ds), rows_layout(title, rows), lambda charts: [])


# ---------- 5d. Penetration and benchmark

LEVEL_BLUES = ["#DBEAFE", "#BFDBFE", "#93C5FD", "#60A5FA", "#3B82F6", "#1D4ED8", "#1E3A8A"]  # light = low level
LEVEL_GREYS = {"No target market": "#E5E7EB", "Excluded: no customers": "#CBD0D8",
               "Excluded: unusually high": "#6B7280"}


def level_colours(api: Superset, ds_id: int) -> dict[str, str]:
    """One fixed colour per benchmark level on the map, light (below the lowest level) to dark (the highest).
    The level names and order come from Cube (the client config), read when the dashboard is built."""
    q = {"columns": ["level"], "metrics": [metric("MEASURE(level_order_min)", "o")], "filters": []}
    rows = api.post("/api/v1/chart/data", json.loads(query_context(
        {"params": {"viz_type": "table", "datasource": f"{ds_id}__table"}, "query": q}, ds_id)))["result"][0]["data"]
    levels = [r["level"] for r in sorted(rows, key=lambda r: -r["o"])]  # order 1 = the highest level
    blues = LEVEL_BLUES[-len(levels) - 1:]
    return {**LEVEL_GREYS, f"Below {levels[0]}": blues[0], **dict(zip(levels, blues[1:]))}


def penetration(api: Superset) -> str:
    title, slug = "Industry Analysis: penetration and benchmark", "industry-penetration"
    ds = dataset_ids(api, ["penetration_zip", "benchmark_level", "penetration_band", "potential_zip"])
    view = area_view(api)
    customers = metric("MEASURE(customers)", "Customers")
    market = metric("MEASURE(target_market)", "Target market")
    pen = metric("MEASURE(penetration_pct)", "Penetration %")
    with_customers = [where("zip_penetration_pct", ">", 0)]
    top_level = [where("level_order", "==", 1)]
    specs = [
        kpi("b2b", "Businesses you reach: 1 in", "penetration_zip", "one_in", ",.2s",
            "target businesses is your customer", [where("segment_name", "==", "b2b")]),
        kpi("b2c", "Households you reach: 1 in", "penetration_zip", "one_in", ",.2s",
            "households earning $75K+ is your customer", [where("segment_name", "==", "b2c")]),
        kpi("zips", "Zip codes with customers", "penetration_zip", "zips_with_customers", ",.0f",
            "the rest are white space"),
        kpi("zips_all", "Zip codes in your radius", "penetration_zip", "zips_in_area", ",.0f", "with a zip code centre "
            "inside the radius"),
        {"key": "map", "title": "Penetration by zip code", "dataset": "penetration_zip", "viz": "deck_scatter",
         "params": {**map_params(view),
                    "spatial": {"type": "latlong", "latCol": "latitude", "lonCol": "longitude"},
                    "metrics": [customers, market, pen], "dimension": "level_reached",
                    "color_scheme": "fcae_blues", "point_radius_fixed": {"type": "fix", "value": 900},
                    "point_unit": "radius_m", "min_radius": 6, "max_radius": 14, "multiplier": 1,
                    "tooltip_contents": [
                        {"item_type": "column", "column_name": "zip_label", "verbose_name": "Zip code"},
                        {"item_type": "column", "column_name": "level_reached", "verbose_name": "Level"},
                        *({"item_type": "metric", "metric_name": m["label"], "label": m["label"],
                           "verbose_name": m["label"]} for m in (customers, market, pen))]},
         "query": {"columns": ["longitude", "latitude", "zip_label", "level_reached"],
                   "metrics": [customers, market, pen], "filters": []}},
        tilted(columns_chart("levels", "Benchmark levels", "benchmark_level", "level_label",
                             [("penetration_pct", "Penetration a zip code must reach %")], ",.3f",
                             order="level_order_min", ascending=False)),
        columns_chart("groups", "How the zip codes are used", "penetration_zip", "zip_group_label",
                      [("zip_codes", "Zip codes")], ",.0f", order="zip_group_order_min"),
        line_chart("bands", "Penetration by distance band", "penetration_band", "band_label",
                   [("penetration_pct", "Your penetration %"), ("average_benchmark_pct", "Average benchmark %")],
                   ",.3f", order="band_order_min"),
        table("strongest", "Your strongest zip codes", "penetration_zip",
              [("zip_label", "Zip code"), ("level_reached", "Level")],
              [("distance_miles_max", "Miles", ",.1f"), ("target_market", "Target market", ",.0f"),
               ("customers", "Customers", ",.0f"), ("penetration_pct", "Penetration %", ",.2f")],
              order="penetration_pct", descending=True, filters=with_customers, limit=10),
        columns_chart("potential", "Potential in your area", "potential_zip", "level",
                      [("potential", "Extra revenue a year")], "$,.0f", order="level_order_min"),
        table("potential_zips", "Where the potential is (at the highest level)", "potential_zip",
              [("zip_label", "Zip code")],
              [("distance_miles", "Miles", ",.1f"), ("customers", "Customers", ",.0f"),
               ("potential", "Potential a year", "$,.0f")],
              order="potential", descending=True, filters=top_level, limit=10),
    ]
    rows = [
        [text("Penetration: how much of your market you reach",
              "Customers who bought in the last 12 months as a share of the target market in each zip code, "
              "graded against your own best zip codes. Use the Segment filter to switch between businesses (B2B) "
              "and households (B2C)")],
        [chart("b2b", 3, 24), chart("b2c", 3, 24), chart("zips", 3, 24), chart("zips_all", 3, 24)],
        [text("Penetration by zip code", "Colour = the level each zip code reaches. Hover: customers, target "
                                         "market, penetration", 6, 12),
         text("Benchmark levels", "Your own best zip codes set the bar: the penetration a zip code must reach "
                                  "for each level", 6, 12)],
        [chart("map", 6, 70), chart("levels", 6, 70)],
        [text("How the zip codes are used", "Only zip codes with customers and a normal share set the benchmark",
              6, 12),
         text("Penetration by distance band", "Customers ÷ target market across every zip code in the band, "
                                              "against the average benchmark", 6, 12)],
        [chart("groups", 6, 55), chart("bands", 6, 55)],
        [note("Zip codes with no customers are left out of the benchmark only: they come back in Potential below, "
              "where they are often the biggest opportunities. A few zip codes with a share far above the rest are "
              "also left out, so they don't set a bar no one else could reach.", 12, 8)],
        [text("Your strongest zip codes", "Penetration and the level each zip code reaches")],
        [chart("strongest", 12, 40)],
        [text("Potential in your area", "Extra revenue a year if every zip code inside your radius reached each "
                                        "level, including zip codes with no customers yet")],
        [chart("potential", 7, 55), chart("potential_zips", 5, 55)],
        [note("Potential = level penetration × target market × revenue per customer − revenue already earned "
              "there (never below 0). Customers 0 = a zip code with no customers yet.", 12, 7)],
    ]

    def filters(charts: dict[str, int]) -> list[dict[str, Any]]:
        segment = native_filter("Segment", "segment_name", ds["penetration_zip"])
        segment["controlValues"].update({"multiSelect": False, "enableEmptyFilter": True})
        segment["defaultDataMask"] = {  # start on businesses (B2B): an explicit value, applied on first load
            "filterState": {"value": ["b2b"], "label": "b2b"},
            "extraFormData": {"filters": [{"col": "segment_name", "op": "IN", "val": ["b2b"]}]}, "ownState": {}}
        segment["scope"]["excluded"] = [charts[k] for k in ("b2b", "b2c", "zips", "zips_all")]
        return [segment]
    return publish(api, title, slug, finish(specs, ds), rows_layout(title, rows), filters,
                   {"label_colors": level_colours(api, ds["benchmark_level"])})


PAGES = {"competitors": competitors, "standard": standard, "share": share, "penetration": penetration}


if __name__ == "__main__":
    api = Superset()
    for name in sys.argv[1:] or list(PAGES):
        print(f"{name}: {PAGES[name](api)}")

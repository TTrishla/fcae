"""Build the public FCAE website as static files (GitHub Pages): no Superset, no Cube, no server at visit time.

Same pages and layout as the local website (website/server.py renders them with static=True). The report
pages show the same charts as the Superset dashboards, drawn in the browser (assets/reports.js) from
data/<slug>.json. Every number in those files comes from Cube's REST API: this script asks Cube for each
chart and each filter combination and only stores the answers (it never adds, divides or ranks anything).
"Check your data" runs the same checks as pipelines/check/upload.py in the visitor's browser (DuckDB-WASM,
assets/check.js), so the file never leaves their computer.

Usage (Cube running on the gold export: make semantic): make site   ->  site/  (preview: make site-preview)
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import itertools
import json
import os
import shutil
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from pipelines.check.upload import browser_plan
from pipelines.common.config import REPO_ROOT, Settings, load_clients, load_settings, website_export_file
from pipelines.reference.zip_centroids import zip_centroid_file
from website.server import CLIENT, PUBLIC_PAGES, render_page

ROOT = Path(__file__).resolve().parent
ALL = "All"
TOP_ROWS = 5  # long tables show this many rows and a "Show all" button

# Dashboard filters. "dim" is the column name every cube that supports the filter uses.
FILTERS: dict[str, dict[str, Any]] = {
    "year": {"label": "Year", "dim": "analysis_year_label", "all": True},
    "segment": {"label": "Segment", "dim": "segment_name", "all": True, "upper": True},
    "segment_pick": {"label": "Segment", "dim": "segment_name", "all": False, "upper": True, "default": "b2b"},
    "location": {"label": "Client location", "dim": "client_location", "all": True},
    "geography": {"label": "Geography", "dim": "geography_level", "all": False, "default": "Zip code",
                  "order": "geography_level_order"},
}


def text(heading: str, note: str = "", width: int = 12) -> dict[str, Any]:
    """A heading cell (a Markdown cell in the Superset dashboard)."""
    return {"type": "text", "title": heading, "note": note, "width": width}


def eq(member: str, value: Any) -> dict[str, Any]:
    return {"member": member, "operator": "equals", "values": [str(value)]}


def takeaway(slug: str) -> dict[str, Any]:
    """The one plain sentence at the top of a report page (vw_report_takeaway), for every filter choice."""
    cube = "report_takeaway"
    return {"key": "takeaway", "type": "takeaway", "title": "", "width": 12, "cube": cube, "filters": [],
            "value": "takeaway",
            "query": {"dimensions": [f"{cube}.takeaway"], "filters": [eq(f"{cube}.report_slug", slug)]}}


def report_definition(slug: str) -> dict[str, Any]:
    """A report with its takeaway sentence on top."""
    report = REPORTS[slug]()
    report["rows"].insert(0, [takeaway(slug)])
    return report


def kpi(key: str, cube: str, measure: str, subtitle: str, fmt: str, filters: list[str],
        where: list[dict[str, Any]] | None = None, title: str = "", width: int = 3, zero: bool = False) -> dict[str, Any]:
    """A headline number. zero=True: no rows means none (e.g. no repeat revenue in Year 1), shown as 0."""
    return {"key": key, "type": "kpi", "title": title, "subtitle": subtitle, "format": fmt, "width": width, "zero": zero,
            "cube": cube, "filters": filters, "value": measure,
            "query": {"measures": [f"{cube}.{measure}"], "filters": where or []}}


def table(key: str, title: str, cube: str, dim: tuple[str, str], columns: list[tuple[str, str, str]],
          filters: list[str], order: tuple[str, str], width: int, height: int,
          where: list[dict[str, Any]] | None = None, limit: int = 20, bars: tuple[str, ...] = ()) -> dict[str, Any]:
    """columns: (measure, header, format). order: (member, asc|desc)."""
    return {"key": key, "type": "table", "title": title, "width": width, "height": height, "cube": cube,
            "filters": filters,
            "columns": [{"key": dim[0], "label": dim[1]}] + [{"key": m, "label": h, "format": f, "bar": m in bars}
                                                             for m, h, f in columns],
            "query": {"dimensions": [f"{cube}.{dim[0]}"], "measures": [f"{cube}.{m}" for m, _, _ in columns],
                      "filters": where or [], "order": {f"{cube}.{order[0]}": order[1]}, "limit": limit},
            "top": TOP_ROWS if limit > TOP_ROWS else 0}


def pattern_pivot(width: int = 12) -> dict[str, Any]:
    """Customers by buying pattern (rows) and year (columns); the Total row is its own Cube query."""
    cube = "purchase_frequency"
    return {"key": "pattern", "type": "pivot", "title": "Customers by buying pattern and year", "width": width,
            "cube": cube, "filters": ["segment", "location"], "rows": "purchase_pattern", "rows_label": "Buying pattern",
            "row_order": ["Frequent", "Occasional", "Burst", "One-time"], "cols": "analysis_year_label",
            "value": "customer_years", "format": "int",
            "query": {"dimensions": [f"{cube}.purchase_pattern", f"{cube}.analysis_year_label"],
                      "measures": [f"{cube}.customer_years"]},
            "totals_query": {"dimensions": [f"{cube}.analysis_year_label"], "measures": [f"{cube}.customer_years"]}}


def foundation_report() -> dict[str, Any]:
    """Data Foundation Summary (reporting/superset/build_dashboard.py)."""
    rows: list[list[dict[str, Any]]] = []
    for kind, label, note in [("total", "Total revenue", ""),
                              ("repeat", "Repeat revenue", "Customers who bought in an earlier year"),
                              ("new", "New revenue", "Customers whose first purchase was that year")]:
        row = [text(label, note, 3)]
        for n in "123":
            where = [eq("customer_year.analysis_year_label", f"Year {n}")]
            if kind != "total":
                where.append(eq("customer_year.customer_type", kind.capitalize()))
            row.append(kpi(f"{kind}_{n}", "customer_year", "revenue", f"Year {n}", "cm", ["segment", "location"],
                           where, zero=True))
        rows.append(row)
    rows.append([text("How the business is doing, month by month",
                      "Net revenue per month; each year = 12 months ending on the latest date")])
    rows.append([{"key": "mom", "type": "line", "title": "Revenue by month, Year 1 to Year 3", "width": 12,
                  "height": 420, "cube": "sales", "filters": ["segment", "location"], "x": "month_in_year_date.month",
                  "series": "analysis_year_label", "value": "revenue", "format": "cm",
                  "query": {"measures": ["sales.revenue"], "dimensions": ["sales.analysis_year_label"],
                            "timeDimensions": [{"dimension": "sales.month_in_year_date", "granularity": "month"}]}}])
    rows.append([text("Which products make the most money, and which are most popular", "Last 12 months")])
    last_12 = [eq("sales.is_last_12_months", "true")]
    rows.append([{"key": key, "type": "vbar", "title": f"{label} · last 12 months", "width": 6,
                  "height": 380, "cube": "sales", "filters": ["segment", "location"], "x": "category",
                  "value": measure, "format": fmt,
                  "query": {"measures": [f"sales.{measure}"], "dimensions": ["sales.category"], "filters": last_12,
                            "order": {f"sales.{measure}": "desc"}}}
                 for key, measure, label, fmt in [("products_revenue", "revenue", "Revenue by category", "cm"),
                                                  ("products_popularity", "cd_pct",
                                                   "Share of customers who buy each category", "pct")]])
    rows.append([text("", "How customers buy year by year (frequent, occasional, burst or one-time) is on the "
                      "Customer Atlas summary.")])
    return {"filters": ["segment", "location"], "filter_cube": "sales", "rows": rows}


def summary_report() -> dict[str, Any]:
    """Customer Atlas: summary (reporting/superset/build_atlas_summary.py)."""
    seg = ["segment"]
    status_cols = [("customers", "Customers", "int"), ("revenue", "Revenue", "cm")]
    return {"filters": seg, "filter_cube": "customer_status", "rows": [
        [text("Your customers at a glance", "All three years. Repeat = bought on more than one date; "
                                            "one-time = a single purchase date")],
        [kpi("customers", "customer_status", "customers", "customers", "int", seg, title="Customers", width=4),
         kpi("repeat", "customer_status", "customers", "repeat customers", "int", seg,
             [eq("customer_status.purchase_type", "Repeat")], "Repeat customers", 4),
         kpi("one_time", "customer_status", "customers", "one-time customers", "int", seg,
             [eq("customer_status.purchase_type", "One-time")], "One-time customers", 4)],
        [text("Customer status", "Current = bought in the last 12 months and before; new = first purchase in the "
                                 "last 12 months; previous = no purchase in the last 12 months", 6),
         text("B2B and B2C", "Businesses and households", 6)],
        [table("status", "", "customer_status", ("customer_status", "Status"), status_cols, seg,
               ("revenue", "desc"), 6, 0, bars=("customers", "revenue")),
         {**table("segment", "", "customer_status", ("segment_name", "Segment"), status_cols, seg,
                  ("revenue", "desc"), 6, 0, bars=("customers", "revenue")), "upper": "segment_name"}],
        [text("Buying pattern, year by year", "Frequent, occasional, burst or one-time buyers in each year. "
                                              "Darker blue = more customers")],
        [{**pattern_pivot(), "filters": seg}],
    ]}


def geography_report() -> dict[str, Any]:
    """Customer Atlas: where customers are (reporting/superset/build_atlas_geography.py)."""
    cube = "customer_geography"
    zip_level = [eq(f"{cube}.geography_level", "Zip code")]
    measures = [("customers", "Customers", "int"), ("b2b_customers", "B2B", "int"),
                ("b2c_customers", "B2C", "int"), ("revenue", "Revenue", "cm")]
    return {"filters": ["year", "segment", "location", "geography"], "filter_cube": cube, "rows": [
        [text("Customer map", "One pin per zip code with customers. Hover or tap a pin for its customers and "
                              "revenue. Scroll or use + and − to zoom; drag to move.", 7),
         text("Where most of your customers are", "Zip codes, cities or states: pick one with the Geography "
                                                 "filter. Ties go to the higher revenue.", 5)],
        [{"key": "map", "type": "pins", "title": "", "width": 7, "height": 640, "cube": cube,
          "filters": ["year", "segment", "location"], "measures": measures,
          "query": {"dimensions": [f"{cube}.{d}" for d in ("longitude", "latitude", "zip_code", "city", "state")],
                    "measures": [f"{cube}.{m}" for m, _, _ in measures], "filters": zip_level}},
         table("top10", "", cube, ("geography_name", "Area"), measures, ["year", "segment", "location", "geography"],
               ("top_order", "desc"), 5, 640, limit=10, bars=("customers",))],
    ]}


def radius_report() -> dict[str, Any]:
    """Customer Atlas: operating radius (reporting/superset/build_atlas_radius.py)."""
    loc = ["location"]
    everyone = [eq("operating_radius.scope", "All customers")]

    def reach(key: str, scope: str) -> dict[str, Any]:
        return table(key, "", "operating_radius", ("scope_value", scope),
                     [("customers", "Customers", "int"), ("half_miles", "Half within (mi)", "d1"),
                      ("reach_miles", "85% within (mi)", "d1"), ("average_miles", "Average (mi)", "d1"),
                      ("revenue_inside_half_pct", "Revenue inside half radius", "pct")],
                     loc, ("scope_order_max", "asc"), 6, 0, [eq("operating_radius.scope", scope)])
    band = "distance_band"
    return {"filters": loc, "filter_cube": "operating_radius", "rows": [
        [text("How far your customers are", "Straight-line miles from the client location to each customer's "
                                            "zip code, all three years")],
        [kpi("half", "operating_radius", "half_miles", "miles", "d1", loc, everyone, "Half of customers within"),
         kpi("reach", "operating_radius", "reach_miles", "miles", "d1", loc, everyone, "85% of customers within"),
         kpi("revenue_half", "operating_radius", "revenue_inside_half_pct", "of revenue", "pct", loc, everyone,
             "Revenue from inside the half-customer radius"),
         kpi("furthest", "operating_radius", "furthest_miles", "miles", "d1", loc, everyone, "Furthest customer")],
        [text("Customer density by distance band", "Darker ring = more customers in each 100 square miles. The "
                                                   "last band covers at least 85% of customers where the data allows.")],
        [{"key": "rings", "type": "rings", "title": "", "width": 6, "height": 560, "cube": band, "filters": loc,
          "value": "density_100", "format": "d1", "value_label": "Customers per 100 sq miles",
          "query": {"dimensions": [f"{band}.ring_polygon", f"{band}.band_label"], "measures": [f"{band}.density_100"],
                    "filters": [{"member": f"{band}.ring_polygon", "operator": "set"}],
                    "order": {f"{band}.outer_miles_or_last": "asc"}}},
         table("bands", "", band, ("band_label", "Band"),
               [("outer_miles", "Outer edge (miles)", "int"), ("customers_in_band", "Customers", "int"),
                ("band_share_pct", "Share", "pct"), ("coverage_pct", "Coverage", "pct"),
                ("density_100", "Per 100 sq miles", "d1")], loc, ("outer_miles_or_last", "asc"), 6, 560,
               limit=10)],
        [text("Revenue by distance band", "The bands are different widths, so each is shown per 100 square miles: "
                                          "a fair way to compare near and far", 6),
         text("Revenue in each band", "Net revenue from the customers in each band, all three years", 6)],
        [{"key": "band_revenue", "type": "vbar", "title": "", "width": 6, "height": 380, "cube": band,
          "filters": loc, "x": "band_label", "value": "revenue_100", "format": "cm",
          "query": {"dimensions": [f"{band}.band_label"], "measures": [f"{band}.revenue_100"],
                    "filters": [{"member": f"{band}.ring_polygon", "operator": "set"}],
                    "order": {f"{band}.outer_miles_or_last": "asc"}}},
         table("band_revenue_table", "", band, ("band_label", "Band"),
               [("revenue_in_band", "Revenue", "cm"), ("band_area", "Area (sq miles)", "int")], loc,
               ("outer_miles_or_last", "asc"), 6, 380, limit=10)],
        [text("Reach by segment and by year", "Distance within which half and 85% of the customers are")],
        [reach("segments", "Segment"), reach("years", "Year")],
    ]}


def note(html_text: str, width: int = 12) -> dict[str, Any]:
    """A plain explanatory line under a chart (a Markdown cell in the Superset dashboard)."""
    return {"type": "text", "title": "", "note": html_text, "width": width}


def vbar(key: str, cube: str, x: str, value: str, fmt: str, order: tuple[str, str], width: int = 12,
         height: int = 380, filters: list[str] | None = None, where: list[dict[str, Any]] | None = None,
         title: str = "") -> dict[str, Any]:
    """Vertical columns in query order (order: (member, asc|desc))."""
    return {"key": key, "type": "vbar", "title": title, "width": width, "height": height, "cube": cube,
            "filters": filters or [], "x": x, "value": value, "format": fmt,
            "query": {"dimensions": [f"{cube}.{x}"], "measures": [f"{cube}.{value}"], "filters": where or [],
                      "order": {f"{cube}.{order[0]}": order[1]}}}


def market_client() -> dict[str, Any]:
    settings = load_settings()
    return next(c for c in load_clients(settings) if c["client_id"] == CLIENT)


def competitors_report() -> dict[str, Any]:
    """Industry Analysis: your competitors (reporting/superset/build_industry.py, competitors)."""
    closest = [eq("competitor_type.is_closest", "true")]
    zip_cube = "competitor_zip"
    return {"filters": [], "filter_cube": "competitor_change", "rows": [
        [text("Your competitors: how many, how big, and are they growing",
              "Food and grocery wholesalers near you, from free US Census data")],
        [kpi("now", "competitor_change", "competitors_latest", "grocery and food wholesalers, latest year", "int", [],
             title="Competitors within your radius"),
         kpi("since_first", "competitor_change", "change_since_first_pct", "change in competitors", "spct", [],
             title="Change since the first year"),
         kpi("last_year", "competitor_change", "change_last_year_pct", "change in competitors", "spct", [],
             title="Change in the last year"),
         kpi("average", "competitor_type", "sales_per_business", "sales a year, metro area", "cm", [], closest,
             "Average produce wholesaler")],
        [text("Are they growing?", "Grocery and food wholesalers inside your radius, by year (US Census ZIP Code "
                                   "Business Patterns). Years without Census figures are left as gaps", 6),
         text("Where they are", "Darker = more competitors in the zip code. Hover for your customers there", 6)],
        [{**vbar("trend", "competitor_trend", "year_label", "competitors", "int", ("year_min", "asc"), 6, 520),
          "x_years": True},
         {"key": "heatmap", "type": "pins", "title": "", "width": 6, "height": 520, "cube": zip_cube, "filters": [],
          "shade": "competitors", "measures": [("competitors", "Competitors", "int"),
                                               ("customers", "Your customers", "int")],
          "query": {"dimensions": [f"{zip_cube}.{d}" for d in ("longitude", "latitude", "zip_code", "city", "state")],
                    "measures": [f"{zip_cube}.competitors", f"{zip_cube}.customers"]}}],
        [text("How big they are", "Competitors in the metro area by type, from the 2022 Economic Census. The fresh "
                                  "produce wholesalers are your closest competitors")],
        [table("types", "", "competitor_type", ("competitor_type", "Official name (industry code)"),
               [("businesses", "Businesses", "int"), ("sales", "Sales a year", "cm"),
                ("sales_per_business", "Average per business", "cm"), ("employees", "Employees", "int")],
               [], ("figure_order_min", "asc"), 12, 0)],
        [note("Fewer competitors means less competition for the same customers. Competitors are also the businesses "
              "you could buy to grow faster (see Expansion Blueprint).")],
    ]}


def standard_report() -> dict[str, Any]:
    """Industry Analysis: industry standard (reporting/superset/build_industry.py, standard)."""
    cube = "industry_standard"
    order = f"{cube}.standard_order"
    return {"filters": [], "filter_cube": cube, "rows": [
        [text("Industry standard: what a business like yours makes",
              "Your revenue next to food hubs and wholesalers, and the gap in dollars")],
        [kpi("you", cube, "revenue", "last 12 months", "cm", [], [eq(order, 0)], "Your revenue"),
         kpi("median", cube, "revenue", "2025 National Food Hub Survey", "cm", [],
             [eq(f"{cube}.is_target", "true")], "Median food hub"),
         kpi("gap", cube, "gap_a_year", "more a year", "cm", [], [eq(f"{cube}.is_target", "true")],
             "Your gap to the median"),
         kpi("small", cube, "revenue", "fewer than 5 staff, in your state", "cm", [], [eq(order, 21)],
             "Small produce wholesaler")],
        [text("What a typical business like yours makes", "Revenue a year")],
        [{**vbar("compare", cube, "standard", "revenue", "cm", ("standard_order_min", "asc"),
                 where=[{"member": order, "operator": "notEquals", "values": ["12"]}]),
          "log": True, "scale_note": "Each step up the scale is 10 times the one below, so your column stays "
                                     "visible next to businesses many times bigger. Read the dollar labels."}],
        [text("Your gap, in dollars", "How much more you would make a year at each standard, and over 5 years")],
        [table("gaps", "", cube, ("standard", "Standard"),
               [("revenue", "Revenue a year", "cm"), ("gap_a_year", "Your gap a year", "cm"),
                ("gap_over_years", "Gap over 5 years", "cm")], [], ("standard_order_min", "asc"), 12, 0,
               [{"member": order, "operator": "gt", "values": ["10"]},
                {"member": order, "operator": "lt", "values": ["30"]}])],
        [note("Gap over 5 years = gap a year × 5, before growth. The median food hub is the fair target; wholesalers "
              "are much bigger businesses and show the ceiling. A food hub in operation 2 years or less makes under "
              "$400K, so its gap is an upper bound. Sources: 2025 National Food Hub Survey (MSU); Census Statistics "
              "of US Businesses 2022; 2022 Economic Census.")],
        [text("Industry penetration", "What share of the market food hubs usually reach")],
        [note("No free source counts how many customers food hubs have, so this page compares revenue instead. "
              "Industry penetration can be added later from paid industry data.")],
    ]}


def share_report() -> dict[str, Any]:
    """Industry Analysis: your share (reporting/superset/build_industry.py, share)."""
    cube = "market_share"
    main = [eq(f"{cube}.segment_name", "b2b"), eq(f"{cube}.is_main", "true")]

    def markets(key: str, segment: str, header: str) -> dict[str, Any]:
        return table(key, "", cube, ("market", "Market"),
                     [("market_dollars", header, "cm"), ("share_pct", "Your share", "p4")], [],
                     ("market_order_min", "asc"), 6, 0, [eq(f"{cube}.segment_name", segment)])
    return {"filters": [], "filter_cube": cube, "rows": [
        [text("Your share: how much of the market you have",
              "The market in dollars, your sales against it, and what each share is worth")],
        [kpi("market", cube, "market_dollars", "metro area, sales a year", "cm", [], main,
             "Fresh produce wholesale market"),
         kpi("sales", cube, "your_revenue", "B2B, last 12 months", "cm", [], main, "Your business sales"),
         kpi("share", cube, "one_in", "spent with fresh produce wholesalers is yours", "dollar_in", [], main,
             "Your share"),
         kpi("tenth", cube, "value_per_tenth_pct", "a year", "cm", [], main, "Each 0.1% of the market")],
        [text("What each share of the market is worth",
              "Business (B2B) revenue a year at each share of the fresh produce wholesale market")],
        [vbar("scenarios", "share_scenario", "scenario", "revenue", "cm", ("revenue", "asc"))],
        [text("Business customers (B2B)", "Grocers, restaurants and schools buy fresh produce from wholesalers", 6),
         text("Household customers (B2C)", "Households earning $75K+ inside your radius: what they spend on food "
                                           "a year", 6)],
        [markets("b2b", "b2b", "Sales a year"), markets("b2c", "b2c", "Spending a year")],
        [note("Sources: 2022 Economic Census, wholesale trade (market = sales of all wholesalers in the area); BLS "
              "Consumer Expenditure Surveys 2023, Table 1203 (spending by income); Census American Community Survey "
              "2023 (households by income).")],
    ]}


def level_colours(client: dict[str, Any]) -> dict[str, str]:
    """Map colours for the level a zip code reaches: highest level darkest; excluded groups in greys."""
    shades = ["#1E3A8A", "#1D4ED8", "#3B82F6", "#60A5FA", "#93C5FD", "#BFDBFE"]
    levels = [l["level"] for l in client["market"]["benchmark"]["levels"]]
    out = {lvl: shades[min(i, len(shades) - 1)] for i, lvl in enumerate(levels)}
    out[f"Below {levels[-1]}"] = "#DBEAFE"
    out.update({"Excluded: unusually high": "#5B6270", "Excluded: no customers": "#FFFFFF",
                "No target market": "#C9CED6"})
    return out


def penetration_report() -> dict[str, Any]:
    """Industry Analysis: penetration and benchmark (reporting/superset/build_industry.py, penetration)."""
    seg = ["segment_pick"]
    pz = "penetration_zip"
    pen_measures = [("customers", "Customers", "int"), ("target_market", "Target market", "int"),
                    ("penetration_pct", "Penetration", "p3")]
    return {"filters": seg, "filter_cube": pz, "rows": [
        [text("Penetration: how much of your market you reach",
              "Customers who bought in the last 12 months as a share of the target market in each zip code, graded "
              "against your own best zip codes. Use the Segment filter to switch between businesses (B2B) and "
              "households (B2C)")],
        [kpi("b2b", pz, "one_in", "target businesses is your customer", "onein", [],
             [eq(f"{pz}.segment_name", "b2b")], "Businesses you reach"),
         kpi("b2c", pz, "one_in", "households earning $75K+ is your customer", "onein", [],
             [eq(f"{pz}.segment_name", "b2c")], "Households you reach"),
         kpi("zips", pz, "zips_with_customers", "the rest are white space", "int", [], title="Zip codes with customers"),
         kpi("zips_all", pz, "zips_in_area", "with a zip code centre inside the radius", "int", [],
             title="Zip codes in your radius")],
        [text("Penetration by zip code", "Colour = the level each zip code reaches. Hover: customers, target "
                                         "market, penetration", 6),
         text("Benchmark levels", "Your own best zip codes set the bar: the penetration a zip code must reach for "
                                  "each level", 6)],
        [{"key": "map", "type": "pins", "title": "", "width": 6, "height": 520, "cube": pz, "filters": seg,
          "label": "zip_label", "colour_by": "level_reached", "colours": level_colours(market_client()),
          "measures": pen_measures,
          "query": {"dimensions": [f"{pz}.{d}" for d in ("longitude", "latitude", "zip_label", "level_reached")],
                    "measures": [f"{pz}.{m}" for m, _, _ in pen_measures]}},
         vbar("levels", "benchmark_level", "level_label", "penetration_pct", "p3", ("level_order_min", "desc"), 6,
              520, seg)],
        [text("How the zip codes are used", "Only zip codes with customers and a normal share set the benchmark", 6),
         text("Penetration by distance band", "Customers ÷ target market across every zip code in the band, against "
                                              "the average benchmark (dashed)", 6)],
        [vbar("groups", pz, "zip_group_label", "zip_codes", "int", ("zip_group_order_min", "asc"), 6, 400, seg),
         {"key": "bands", "type": "lines", "title": "", "width": 6, "height": 400, "cube": "penetration_band",
          "filters": seg, "x": "band_label", "format": "p3",
          "values": [("penetration_pct", "Your penetration"), ("average_benchmark_pct", "Average benchmark")],
          "query": {"dimensions": ["penetration_band.band_label"],
                    "measures": ["penetration_band.penetration_pct", "penetration_band.average_benchmark_pct"],
                    "order": {"penetration_band.band_order_min": "asc"}}}],
        [note("Zip codes with no customers are left out of the benchmark only: they come back in Potential below, "
              "where they are often the biggest opportunities. A few zip codes with a share far above the rest are "
              "also left out, so they don't set a bar no one else could reach.")],
        [text("Your strongest zip codes", "Penetration and the level each zip code reaches")],
        [text_table("strongest", pz, [("zip_label", "Zip code"), ("level_reached", "Level")], "penetration_pct",
                    [{"member": f"{pz}.zip_penetration_pct", "operator": "gt", "values": ["0"]}], 12,
                    [("distance_miles_max", "Miles", "d1"), ("target_market", "Target market", "int"),
                     ("customers", "Customers", "int"), ("penetration_pct", "Penetration", "p2")],
                    desc=True, limit=10, filters=seg)],
        [text("Potential in your area", "Extra revenue a year if every zip code inside your radius reached each "
                                        "level, including zip codes with no customers yet")],
        [vbar("potential", "potential_zip", "level", "potential", "cm", ("level_order_min", "asc"), 6, 420, seg),
         table("potential_zips", "Where the potential is (at the highest level)", "potential_zip",
               ("zip_label", "Zip code"),
               [("distance_miles", "Miles", "d1"), ("customers", "Customers", "int"),
                ("potential", "Potential a year", "cm")], seg, ("potential", "desc"), 6, 420,
               [eq("potential_zip.level_order", 1)], 10, ("potential",))],
        [note("Potential = level penetration × target market × revenue per customer − revenue already earned there "
              "(never below 0).")],
    ]}


def goal_report() -> dict[str, Any]:
    """Expansion Blueprint: goal and cities (reporting/superset/build_expansion.py, goal)."""
    ec = "expansion_city"
    comparison = [eq(f"{ec}.is_comparison", "true")]
    return {"filters": [], "filter_cube": ec, "rows": [
        [text("Your goal: revenue over the next 5 years",
              "Which two cities could get you there, from the same target market and benchmark as your area today")],
        [kpi("goal", "expansion_path", "goal_revenue", "revenue over the next 5 years", "cm", [], title="Your goal",
             width=4),
         kpi("today", "industry_standard", "revenue", "revenue, last 12 months", "cm", [],
             [eq("industry_standard.standard_order", 0)], "Today", 4),
         kpi("recommended", "expansion_path", "running_total", "5-year total from the chosen cities", "cm", [],
             title="Recommended setup", width=4)],
        [text("Which cities could get you there",
              "5-year revenue each city could bring at the comparison level and coverage (set in your plan)")],
        [vbar("cities", ec, "city", "five_year_revenue", "mm", ("five_year_revenue", "desc"),
              where=[*comparison, eq(f"{ec}.is_today", "false")])],
        [text("The cities compared", "Same target market as today: grocery stores, restaurants and private schools "
                                     "(B2B); households earning $75K+ (B2C). Your area today is shown for comparison")],
        [table("compare", "", ec, ("city", "City"),
               [("businesses", "Businesses", "int"), ("households", "Households $75K+", "int"),
                ("growth_pct", "Industry growth a year", "sp1"), ("year1_revenue", "Year 1", "cm"),
                ("five_year_revenue", "5-year total", "cm")], [], ("five_year_revenue", "desc"), 12, 0,
               comparison)],
        [note("Industry growth = change in the number of target businesses from 2022 to 2023 (US Census ZIP Code "
              "Business Patterns). A new city starts at the share of the full level you reach in your own area "
              "today, and rises in equal steps to the full level by year 5. Full level = level penetration × target "
              "market × revenue per customer, growing each year with the industry.")],
        [text("Why these two cities", "The biggest markets within a day's drive of your warehouse")],
        [note("Size: the two biggest target markets in the comparison. Growth: both are growing. Each needs its own "
              "warehouse. Together they bring in the most of any two cities compared. The 5-year path page shows how "
              "much of your goal they cover.")],
    ]}


def path_report() -> dict[str, Any]:
    """Expansion Blueprint: 5-year path (reporting/superset/build_expansion.py, path)."""
    client = market_client()
    exp, ec, ep = client["expansion"], "expansion_city", "expansion_path"
    cities = [c["city"] for c in exp["cities"] if c.get("chosen")]
    levels = [l["level"] for l in client["market"]["benchmark"]["levels"]]
    recommended = [eq(f"{ec}.is_recommended", "true")]

    def heat(i: int, city: str) -> dict[str, Any]:
        return {"key": f"city_{i}", "type": "pivot", "title": city, "width": 12 // len(cities), "cube": ec,
                "filters": [], "rows": "coverage", "rows_label": "Coverage",
                "row_order": [f"{int(m)} miles" for m in exp["coverage_miles"]], "cols": "level",
                "col_order": levels, "value": "five_year_revenue", "format": "mm",
                "query": {"dimensions": [f"{ec}.coverage", f"{ec}.level"], "measures": [f"{ec}.five_year_revenue"],
                          "filters": [eq(f"{ec}.city", city)]}}
    return {"filters": [], "filter_cube": ec, "rows": [
        [text("The path to the goal: how much you cover and how deep you go",
              "The chosen cities together, year by year, and what it takes")],
        [kpi("total", ep, "running_total", "from the chosen cities", "cm", [], title="5-year total", width=3),
         kpi("coverage", ec, "miles_min", "miles around each city centre", "int", [], recommended, "Coverage", 3),
         kpi("start", ec, "ramp_start_pct", "of the full level in year 1, rising to 100% by year 5", "pct", [],
             recommended, "Gradual start", 3),
         kpi("reached", ep, "goal_reached_year", "year of the plan (– = not within 5 years)", "int", [],
             title="Goal reached", width=3)],
        [note("Read with care. Each city starts where you are in your own area today and reaches the full level by "
              "year 5. A slower start than that pushes the goal further out.")],
        [text("How much you cover and how deep you go",
              "5-year revenue from each city for each coverage and benchmark level. Darker = more")],
        [heat(i, c) for i, c in enumerate(cities)],
        [note("Wider coverage means more customers to reach; a higher level means a bigger share of them. The "
              "recommended coverage and level are set in your plan.")],
        [text("Year by year", "Revenue from each city every year, and the running total against the goal (dashed)")],
        [{"key": "years", "type": "stack", "title": "", "width": 6, "height": 420, "cube": ep, "filters": [],
          "x": "year_label", "series": "city", "value": "revenue", "format": "mm",
          "query": {"dimensions": [f"{ep}.year_label", f"{ep}.city"], "measures": [f"{ep}.revenue"],
                    "order": {f"{ep}.plan_year_min": "asc"}}},
         {"key": "running", "type": "lines", "title": "", "width": 6, "height": 420, "cube": ep, "filters": [],
          "x": "year_label", "format": "mm", "values": [("running_total", "Running total"), ("goal_revenue", "Goal")],
          "query": {"dimensions": [f"{ep}.year_label"], "measures": [f"{ep}.running_total", f"{ep}.goal_revenue"],
                    "order": {f"{ep}.plan_year_min": "asc"}}}],
        [text("What it takes", "Customers each city needs at the recommended level and coverage")],
        [table("takes", "", ec, ("city", "City"),
               [("b2b_customers_needed", "Businesses needed", "int"), ("businesses", "Businesses in reach", "int"),
                ("b2c_customers_needed", "Households needed", "int"), ("households", "Households in reach", "int"),
                ("year1_revenue", "Year 1 (gradual start)", "cm"),
                ("full_level_revenue", "A year at the full level", "cm"), ("five_year_revenue", "5-year total", "cm")],
               [], ("city_order_min", "asc"), 12, 0, [*recommended, eq(f"{ec}.chosen", "true")])],
        [text("Action items", "How to get there faster")],
        [note("Open a warehouse in each city. Buy a wholesaler (acquisition partner) in each city to start with "
              "customers. Team up with caterers, bakeries and cold-chain trucking (strategic partners). Start with "
              "the best zip codes in each city. You approve the cities, coverage, benchmark level and growth source "
              "before the work starts.")],
    ]}


def text_table(key: str, cube: str, dims: list[tuple[str, str]], order: str, where: list[dict[str, Any]],
               width: int = 12, measures: list[tuple[str, str, str]] | None = None, desc: bool = False,
               limit: int = 50, filters: list[str] | None = None) -> dict[str, Any]:
    """A table with several text columns (and optional measures), ordered by a measure (shown only if listed)."""
    shown = measures or []
    return {"key": key, "type": "table", "title": "", "width": width, "height": 0, "cube": cube,
            "filters": filters or [],
            "columns": [{"key": d, "label": h} for d, h in dims]
                       + [{"key": m, "label": h, "format": f, "bar": False} for m, h, f in shown],
            "query": {"dimensions": [f"{cube}.{d}" for d, _ in dims],
                      "measures": list(dict.fromkeys([f"{cube}.{m}" for m, _, _ in shown] + [f"{cube}.{order}"])),
                      "filters": where, "order": {f"{cube}.{order}": "desc" if desc else "asc"}, "limit": limit},
            "top": TOP_ROWS if limit > TOP_ROWS else 0}


def profile(key: str, segment: str, width: int, intro: bool = False) -> dict[str, Any]:
    """The persona in words (vw_persona_story): headings and sentences, in section order."""
    ps = "persona_story"
    return {"key": key, "type": "profile", "title": "", "width": width, "cube": ps, "filters": [], "intro": intro,
            "query": {"dimensions": [f"{ps}.{d}" for d in ("persona_name", "heading", "body")],
                      "measures": [f"{ps}.section_order_min"], "filters": [eq(f"{ps}.segment_name", segment)],
                      "order": {f"{ps}.section_order_min": "asc"}}}


def personas_report() -> dict[str, Any]:
    """Customer Atlas: your ideal customers (reporting/superset/build_growth.py, personas)."""
    return {"filters": [], "filter_cube": "persona", "rows": [
        [text("Meet your ideal customers",
              "Who your best customers are, how they buy, and how to find more like them, in plain words")],
        [profile("intro", "All", 12, intro=True)],
        [profile("b2b", "b2b", 6), profile("b2c", "b2c", 6)],
        [text("What an ideal customer is worth", "Revenue a year per customer, last 12 months", 6),
         text("How to use this", "", 6)],
        [{"key": "spend", "type": "bars", "title": "", "width": 6, "height": 420, "cube": "persona", "filters": [],
          "x": "segment_name", "upper": "segment_name", "format": "cm",
          "values": [("ideal_revenue_per_customer_12m", "Ideal customer"),
                     ("revenue_per_customer_12m", "Average customer")],
          "query": {"dimensions": ["persona.segment_name"],
                    "measures": ["persona.ideal_revenue_per_customer_12m", "persona.revenue_per_customer_12m"],
                    "order": {"persona.segment_name": "asc"}}},
         note("Aim your marketing at people like these: the same kind of business, or households in zip codes like "
              "theirs, within the same distance. Lead with what they buy most, before their busiest month. The rule "
              "for an ideal customer is set in your plan, and you can change it.", 6)],
    ]}


def cross_selling_report() -> dict[str, Any]:
    """Customer Atlas: sell more (reporting/superset/build_growth.py, cross_selling)."""
    cs, cc = "cross_selling", "cross_selling_customer"
    everyone = [eq(f"{cs}.segment_name", "All")]
    gaps = vbar("gaps", cs, "pair_label", "customers_a_not_b", "int", ("customers_a_not_b", "desc"), where=everyone)
    gaps["query"]["limit"] = 10
    return {"filters": [], "filter_cube": cs, "rows": [
        [text("Sell more to the customers you have",
              "Products your customers often buy together, and who buys one but not yet the other (last 3 years)")],
        [kpi("customers", cc, "customers", "buy one product, not yet another", "int", [],
             title="Customers to offer something new", width=4),
         kpi("current", cc, "customers", "of them bought in the last 12 months (first-time buyers included)", "int",
             [], [eq(f"{cc}.last_12_months", "Bought in the last 12 months")], "Buying now", 4),
         kpi("previous", cc, "customers", "of them have not bought in the last 12 months: win them back", "int", [],
             [eq(f"{cc}.last_12_months", "No purchase in 12 months")], "Not buying now", 4)],
        [text("The 10 biggest gaps", "Customers who buy the first product but not the second. The longer the "
                                     "column, the more customers to offer it to")],
        [gaps],
        [text("Bought together", "Of the customers who buy the first product, the share who also buy the second")],
        [text_table("pairs", cs, [("product_a", "They buy"), ("product_b", "Offer them")], "customers_a_not_b",
                    everyone, 12, [("customers_a", "Buy the first", "int"), ("customers_both", "Buy both", "int"),
                                   ("attach_rate_pct", "Also buy the second", "pct"),
                                   ("customers_a_not_b", "Buy the first, not the second", "int")], desc=True)],
        [text("What to offer each customer", "The product most often bought with what they already buy. Previous "
                                             "customers are a reason to call them back")],
        [text_table("offers", cc, [("customer_name", "Customer"), ("segment_name", "Segment"),
                                   ("customer_type", "Type"), ("last_12_months", "Last 12 months"),
                                   ("product_to_offer", "Offer"),
                                   ("because_they_buy", "Because they buy")], "attach_rate_pct", [], 12,
                    [("attach_rate_pct", "Bought together by", "pct")], desc=True, limit=25)],
        [note("The 25 strongest offers. Your full list has an offer for every customer who is missing a product.")],
    ]}


def partners_report() -> dict[str, Any]:
    """Expansion Blueprint: partners (reporting/superset/build_growth.py, partners)."""
    pz = "partner_zip"

    def kind(k: str) -> list[dict[str, Any]]:
        return [eq(f"{pz}.partner_kind", k)]
    top = [("potential_at_top_level", "Untapped revenue a year", "cm"), ("customers", "Your customers there", "int"),
           ("businesses", "Candidates", "int")]
    return {"filters": [], "filter_cube": pz, "rows": [
        [text("Partners: grow faster with other businesses",
              "Strategic partners sell to the same customers; acquisition partners are wholesalers you could buy")],
        [kpi("strategic", pz, "businesses", "same customers, products you don't sell", "int", [],
             kind("Strategic partner"), "Strategic partner candidates", 4),
         kpi("acquisition", pz, "businesses", "wholesalers you could buy", "int", [], kind("Acquisition partner"),
             "Acquisition partner candidates", 4),
         kpi("zips", pz, "zip_codes", "inside your radius", "int", [], title="Zip codes with candidates", width=4)],
        [text("Who they are", "Businesses of each type inside your radius (US Census ZIP Code Business Patterns, "
                              "latest year)", 6),
         text("Where they are", "Darker = more candidates. Hover a zip code for its untapped revenue", 6)],
        [text_table("types", "partner_type", [("partner_kind", "Kind"), ("official_name", "Official name (industry code)")],
                    "businesses", [], 6, [("businesses", "Candidates", "int"),
                                          ("businesses_in_top_10_zips", "In your 10 priority zip codes", "int")],
                    desc=True),
         {"key": "map", "type": "pins", "title": "", "width": 6, "height": 520, "cube": pz, "filters": [],
          "shade": "businesses", "measures": [("businesses", "Candidates", "int"),
                                              ("potential_at_top_level", "Untapped revenue a year", "cm")],
          "query": {"dimensions": [f"{pz}.{d}" for d in ("longitude", "latitude", "zip_code", "city", "state")],
                    "measures": [f"{pz}.businesses", f"{pz}.potential_at_top_level"]}}],
        [text("Where to look first", "Zip codes with the most untapped revenue at your top benchmark level come "
                                     "first: a partner there brings you customers you don't reach yet")],
        [text_table(f"top_{k}", pz, [("zip_label", "Zip code"), ("types", f"{label} (candidates)")],
                    "priority_rank_min", kind(name), 6, top, limit=10)
         for k, name, label in (("strategic", "Strategic partner", "Strategic partners"),
                                ("acquisition", "Acquisition partner", "Acquisition partners"))],
        [note("The Census counts businesses by type and zip code but does not name them. Names and contacts come "
              "next, from public business listings, for the zip codes you choose.")],
    ]}


REPORTS: dict[str, Callable[[], dict[str, Any]]] = {
    "data-foundation-summary": foundation_report,
    "customer-atlas-summary": summary_report,
    "customer-atlas-geography": geography_report,
    "customer-atlas-radius": radius_report,
    "customer-atlas-personas": personas_report,
    "customer-atlas-cross-selling": cross_selling_report,
    "industry-competitors": competitors_report,
    "industry-standard": standard_report,
    "industry-share": share_report,
    "industry-penetration": penetration_report,
    "expansion-goal": goal_report,
    "expansion-path": path_report,
    "expansion-partners": partners_report,
}


class Cube:
    """Cube REST API client. The token is a short-lived JWT signed with the API secret (HS256)."""

    def __init__(self, url: str, secret: str) -> None:
        self.url, self.secret = url.rstrip("/"), secret

    def token(self) -> str:
        def b64(raw: bytes) -> bytes:
            return base64.urlsafe_b64encode(raw).rstrip(b"=")
        head = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
        body = b64(json.dumps({"exp": int(time.time()) + 600}).encode())
        sig = b64(hmac.new(self.secret.encode(), head + b"." + body, hashlib.sha256).digest())
        return (head + b"." + body + b"." + sig).decode()

    def load(self, query: dict[str, Any]) -> list[dict[str, Any]]:
        req = urllib.request.Request(f"{self.url}/load", data=json.dumps({"query": query}).encode(),
                                     headers={"Authorization": self.token(), "Content-Type": "application/json"})
        for _ in range(120):
            with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 - Cube URL from config
                answer = json.load(resp)
            if answer.get("error") == "Continue wait":
                time.sleep(1)
                continue
            if "error" in answer:
                raise RuntimeError(f"Cube: {answer['error']} for {json.dumps(query)}")
            return answer["data"]
        raise TimeoutError(f"Cube did not answer: {json.dumps(query)}")


def cube_secret() -> str:
    if os.environ.get("CUBEJS_API_SECRET"):
        return os.environ["CUBEJS_API_SECRET"]
    env = REPO_ROOT / "semantic" / ".env"
    for line in env.read_text().splitlines() if env.exists() else []:
        if line.startswith("CUBEJS_API_SECRET="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("No Cube API secret: set CUBEJS_API_SECRET or run make semantic-setup")


def tidy(rows: list[dict[str, Any]], query: dict[str, Any]) -> list[dict[str, Any]]:
    """Drop the cube prefix from column names; measures become numbers (Cube sends them as text)."""
    measures = {m.split(".", 1)[1] for m in query.get("measures", [])}
    out = []
    for row in rows:
        clean = {}
        for name, value in row.items():
            short = name.split(".", 1)[1]
            clean[short] = float(value) if short in measures and value is not None else value
        out.append(clean)
    return out


def with_filters(query: dict[str, Any], cube: str, combo: dict[str, str]) -> dict[str, Any]:
    extra = [eq(f"{cube}.{FILTERS[f]['dim']}", v) for f, v in combo.items() if v != ALL]
    return {**query, "filters": list(query.get("filters", [])) + extra}


def filter_values(cube: Cube, report: dict[str, Any]) -> list[dict[str, Any]]:
    """The values of each dashboard filter, read from Cube. A filter with one value only (one client
    location, say) is left out: it would change nothing."""
    out = []
    for fid in report["filters"]:
        f, member = FILTERS[fid], f"{report['filter_cube']}.{FILTERS[fid]['dim']}"
        query: dict[str, Any] = {"dimensions": [member], "order": {member: "asc"}}
        if "order" in f:
            query = {"dimensions": [member, f"{report['filter_cube']}.{f['order']}"],
                     "order": {f"{report['filter_cube']}.{f['order']}": "asc"}}
        values = [r[member] for r in cube.load(query) if r[member] is not None]
        if len(values) < 2:
            continue
        options = ([[ALL, ALL]] if f["all"] else []) + [[v, v.upper() if f.get("upper") else v] for v in values]
        out.append({"id": fid, "label": f["label"], "options": options,
                    "default": f.get("default", ALL)})
    return out


def report_data(cube: Cube, report: dict[str, Any]) -> dict[str, Any]:
    """Every chart's rows for every combination of the filters it listens to (key: 'segment=b2b|...')."""
    filters = filter_values(cube, report)
    shown = [f["id"] for f in filters]
    charts = [c for row in report["rows"] for c in row if c["type"] != "text"]
    data: dict[str, dict[str, Any]] = {}
    for chart in charts:
        chart["filters"] = [f for f in shown if f in chart["filters"]]
        choices = [[o[0] for o in next(x for x in filters if x["id"] == f)["options"]] for f in chart["filters"]]
        data[chart["key"]] = {}
        for values in itertools.product(*choices):
            combo = dict(zip(chart["filters"], values))
            entry = {"rows": tidy(cube.load(with_filters(chart["query"], chart["cube"], combo)), chart["query"])}
            if "totals_query" in chart:
                entry["totals"] = tidy(cube.load(with_filters(chart["totals_query"], chart["cube"], combo)),
                                       chart["totals_query"])
            data[chart["key"]]["|".join(f"{f}={v}" for f, v in combo.items())] = entry
            if not entry["rows"]:
                raise SystemExit(f"Chart {chart['key']} has no rows for {combo or 'no filter'}")
    for chart in charts:  # the browser needs the chart settings, not the queries
        chart.pop("query", None)
        chart.pop("totals_query", None)
    return {"filters": filters, "rows": report["rows"], "data": data}


def write(path: Path, content: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())


def page_file(out: Path, page_path: str) -> Path:
    return out / page_path.strip("/") / "index.html"


def build(out: Path, base: str, cube: Cube, settings: Settings | None = None) -> list[Path]:
    settings = settings or load_settings()
    if not base.startswith("/") or not base.endswith("/"):
        raise SystemExit(f"base must start and end with '/': {base!r}")
    if out.exists():
        shutil.rmtree(out)
    written = []
    for path in PUBLIC_PAGES:
        written.append(page_file(out, path))
        write(written[-1], render_page(path, base=base, static=True))
    for slug in REPORTS:
        written.append(out / "data" / f"{slug}.json")
        write(written[-1], json.dumps(report_data(cube, report_definition(slug)), separators=(",", ":")))
        print(f"  {slug}: data written")
    libs = settings.static_site["libraries"]
    write(out / "assets" / "check.js", (ROOT / "static" / "check.js").read_text().replace("{{DUCKDB_WASM}}",
                                                                                          libs["duckdb_wasm"]))
    shutil.copy(ROOT / "static" / "reports.js", out / "assets" / "reports.js")
    write(out / "data" / "check_plan.json", json.dumps(browser_plan(settings)))
    zips = (line.split("\t", 1)[0].strip() for line in zip_centroid_file(settings).read_text().splitlines()[1:])
    write(out / "data" / "zips.txt", "zipcode\n" + "\n".join(z for z in zips if z) + "\n")
    client = next(c for c in load_clients(settings) if c["client_id"] == CLIENT)
    shutil.copy(website_export_file(settings, client).parent / "sample_upload.csv", out / "data" / "sample_upload.csv")
    write(out / "404.html", render_page("/", base=base, static=True))  # unknown address: show Home
    write(out / ".nojekyll", "")  # serve the files as they are (no Jekyll on GitHub Pages)
    return written


def main() -> None:
    cfg = load_settings().static_site
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=REPO_ROOT / cfg["out_dir"])
    parser.add_argument("--base", default=cfg["base"], help="address prefix, e.g. /fcae/ (/ for a local preview)")
    args = parser.parse_args()
    files = build(args.out, args.base, Cube(cfg["cube_url"], cube_secret()))
    print(f"Static website: {len(files)} pages and data files in {args.out} (base {args.base})")


if __name__ == "__main__":
    main()

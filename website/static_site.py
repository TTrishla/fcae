"""Build the public FCAE website as static files (GitHub Pages): no Superset, no Cube, no server at visit time.

Same pages and layout as the local website (website/server.py renders them with static=True). The four
report pages show the same charts as the Superset dashboards, drawn in the browser (assets/reports.js) from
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
from website.server import CLIENT, PAGES, render_page

ROOT = Path(__file__).resolve().parent
ALL = "All"

# Dashboard filters. "dim" is the column name every cube that supports the filter uses.
FILTERS: dict[str, dict[str, Any]] = {
    "year": {"label": "Year", "dim": "analysis_year_label", "all": True},
    "segment": {"label": "Segment", "dim": "segment_name", "all": True, "upper": True},
    "location": {"label": "Client location", "dim": "client_location", "all": True},
    "geography": {"label": "Geography", "dim": "geography_level", "all": False, "default": "Zip code",
                  "order": "geography_level_order"},
}


def text(heading: str, note: str = "", width: int = 12) -> dict[str, Any]:
    """A heading cell (a Markdown cell in the Superset dashboard)."""
    return {"type": "text", "title": heading, "note": note, "width": width}


def eq(member: str, value: Any) -> dict[str, Any]:
    return {"member": member, "operator": "equals", "values": [str(value)]}


def kpi(key: str, cube: str, measure: str, subtitle: str, fmt: str, filters: list[str],
        where: list[dict[str, Any]] | None = None, title: str = "", width: int = 3) -> dict[str, Any]:
    return {"key": key, "type": "kpi", "title": title, "subtitle": subtitle, "format": fmt, "width": width,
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
                      "filters": where or [], "order": {f"{cube}.{order[0]}": order[1]}, "limit": limit}}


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
            row.append(kpi(f"{kind}_{n}", "customer_year", "revenue", f"Year {n}", "money", ["segment", "location"],
                           where))
        rows.append(row)
    rows.append([text("How the business is doing, month by month",
                      "Net revenue per month; each year = 12 months ending on the latest date")])
    rows.append([{"key": "mom", "type": "line", "title": "Revenue by month, Year 1 to Year 3", "width": 12,
                  "height": 420, "cube": "sales", "filters": ["segment", "location"], "x": "month_in_year_date.month",
                  "series": "analysis_year_label", "value": "revenue", "format": "money",
                  "query": {"measures": ["sales.revenue"], "dimensions": ["sales.analysis_year_label"],
                            "timeDimensions": [{"dimension": "sales.month_in_year_date", "granularity": "month"}]}}])
    rows.append([text("Which products make the most money, and which are most popular", "Last 12 months")])
    last_12 = [eq("sales.is_last_12_months", "true")]
    rows.append([{"key": key, "type": "hbar", "title": f"{label} by category · last 12 months", "width": 6,
                  "height": 360, "cube": "sales", "filters": ["segment", "location"], "x": "category",
                  "value": measure, "format": fmt,
                  "query": {"measures": [f"sales.{measure}"], "dimensions": ["sales.category"], "filters": last_12}}
                 for key, measure, label, fmt in [("products_revenue", "revenue", "Revenue", "money"),
                                                  ("products_popularity", "cd_pct", "Customers buying (CD %)", "pct")]])
    rows.append([text("Buying pattern, year by year", "Darker blue = more customers")])
    rows.append([pattern_pivot()])
    return {"filters": ["segment", "location"], "filter_cube": "sales", "rows": rows}


def summary_report() -> dict[str, Any]:
    """Customer Atlas: summary (reporting/superset/build_atlas_summary.py)."""
    seg = ["segment"]
    status_cols = [("customers", "Customers", "int"), ("revenue", "Revenue", "money")]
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
                ("b2c_customers", "B2C", "int"), ("revenue", "Revenue", "money")]
    return {"filters": ["year", "segment", "location", "geography"], "filter_cube": cube, "rows": [
        [text("Customer map", "One pin per zip code with customers. Hover or tap a pin for its customers and "
                              "revenue. Scroll or use + and − to zoom; drag to move.", 7),
         text("Top 10 by customers", "Zip codes, cities or states: pick one with the Geography filter. Ties go "
                                     "to the higher revenue.", 5)],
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
        [text("Customer density by distance band", "Darker ring = more customers per square mile. The last band "
                                                   "covers at least 85% of customers where the data allows.")],
        [{"key": "rings", "type": "rings", "title": "", "width": 6, "height": 560, "cube": band, "filters": loc,
          "value": "density", "format": "d2", "value_label": "Customers per sq mile",
          "query": {"dimensions": [f"{band}.ring_polygon", f"{band}.band_label"], "measures": [f"{band}.density"],
                    "filters": [{"member": f"{band}.ring_polygon", "operator": "set"}],
                    "order": {f"{band}.outer_miles_or_last": "asc"}}},
         table("bands", "", band, ("band_label", "Band"),
               [("outer_miles", "Outer edge (miles)", "int"), ("customers_in_band", "Customers", "int"),
                ("band_share_pct", "Share", "pct"), ("coverage_pct", "Coverage", "pct"),
                ("density", "Per sq mile", "d2")], loc, ("outer_miles_or_last", "asc"), 6, 560, limit=10)],
        [text("Revenue by distance band", "Net revenue from the customers in each band")],
        [{"key": "band_revenue", "type": "vbar", "title": "", "width": 12, "height": 380, "cube": band,
          "filters": loc, "x": "band_label", "value": "revenue_in_band", "format": "money",
          "query": {"dimensions": [f"{band}.band_label"], "measures": [f"{band}.revenue_in_band"],
                    "order": {f"{band}.outer_miles_or_last": "asc"}}}],
        [text("Reach by segment and by year", "Distance within which half and 85% of the customers are")],
        [reach("segments", "Segment"), reach("years", "Year")],
    ]}


REPORTS: dict[str, Callable[[], dict[str, Any]]] = {
    "data-foundation-summary": foundation_report,
    "customer-atlas-summary": summary_report,
    "customer-atlas-geography": geography_report,
    "customer-atlas-radius": radius_report,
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
    for path in PAGES:
        written.append(page_file(out, path))
        write(written[-1], render_page(path, base=base, static=True))
    for slug, report in REPORTS.items():
        written.append(out / "data" / f"{slug}.json")
        write(written[-1], json.dumps(report_data(cube, report()), separators=(",", ":")))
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

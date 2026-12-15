"""Build the "Data Foundation Summary" dashboard in Superset from code (the wireframe, made real).

Every number comes from Cube (database "FCAE Cube", registered by `make superset-cube`):
charts ask for Cube measures with MEASURE(...) and never aggregate on top.
Re-running replaces the dashboard and its charts, so this file is the source of truth.

Usage (Superset and Cube running): make superset-dashboard
"""
from __future__ import annotations

import html
import json
import os
import uuid
from typing import Any

import requests

BASE = os.environ.get("SUPERSET_URL", "http://127.0.0.1:8088")
DATABASE = "FCAE Cube"
TITLE = "Data Foundation Summary"
SLUG = "data-foundation-summary"
DATASETS = ["sales", "customer_year", "purchase_frequency"]
WEBSITE_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]  # pages allowed to embed it

RED = "#991B1B"  # headers
YEAR_COLOURS = {"Year 1": "#A9CBF5", "Year 2": "#0EA5E9", "Year 3": "#1D4ED8"}
LABEL_COLOURS = {**YEAR_COLOURS, "Revenue": "#1D4ED8", "Share of customers who buy it": "#60A5FA"}
# Every dashboard: big numbers at one readable size. Superset sizes them by the space left under the title,
# so a title on two lines made them tiny.
DASHBOARD_CSS = """
.big_number_total .header-line { font-size: 40px !important; line-height: 1.15 !important; }
.big_number_total .subheader-line { font-size: 14px !important; line-height: 1.3 !important; }
"""


def metric(sql: str, label: str) -> dict[str, Any]:
    """A Cube measure as a Superset custom-SQL metric (Cube computes it; Superset only displays it)."""
    return {"expressionType": "SQL", "sqlExpression": sql, "label": label, "optionName": f"metric_{uuid.uuid4().hex[:8]}"}


def label_column(col: str, label: str) -> dict[str, Any]:
    """A column shown under a plain name (Superset otherwise shows e.g. analysis_year_label)."""
    return {"label": label, "sqlExpression": col, "expressionType": "SQL"}


def where(col: str, op: str, value: Any) -> dict[str, Any]:
    return {"expressionType": "SIMPLE", "clause": "WHERE", "subject": col, "operator": op, "comparator": value,
            "filterOptionName": f"filter_{uuid.uuid4().hex[:8]}"}


class Superset:
    def __init__(self) -> None:
        self.s = requests.Session()
        token = self._post("/api/v1/security/login", {
            "username": os.environ["SUPERSET_ADMIN_USER"], "password": os.environ["SUPERSET_ADMIN_PASSWORD"],
            "provider": "db", "refresh": False})["access_token"]
        self.s.headers["Authorization"] = f"Bearer {token}"
        self.s.headers["X-CSRFToken"] = self.get("/api/v1/security/csrf_token/")["result"]
        self.s.headers["Referer"] = BASE

    def _post(self, path: str, body: dict) -> dict:
        r = self.s.post(BASE + path, json=body, timeout=60)
        if not r.ok:
            raise RuntimeError(f"POST {path}: {r.status_code} {r.text[:500]}")
        return r.json()

    def get(self, path: str, **params: Any) -> dict:
        r = self.s.get(BASE + path, params=params, timeout=60)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, body: dict) -> dict:
        return self._post(path, body)

    def put(self, path: str, body: dict) -> dict:
        r = self.s.put(BASE + path, json=body, timeout=60)
        if not r.ok:
            raise RuntimeError(f"PUT {path}: {r.status_code} {r.text[:500]}")
        return r.json()

    def delete(self, path: str) -> None:
        self.s.delete(BASE + path, timeout=60).raise_for_status()

    def find(self, resource: str, col: str, value: str) -> list[dict]:
        q = json.dumps({"filters": [{"col": col, "opr": "eq", "value": value}], "page_size": 100})
        return self.get(f"/api/v1/{resource}/", q=q)["result"]


def dataset_ids(api: Superset, tables: list[str] = DATASETS) -> dict[str, int]:
    db = api.find("database", "database_name", DATABASE)
    if not db:
        raise SystemExit(f'Superset has no database "{DATABASE}": run make superset-cube')
    db_id, ids = db[0]["id"], {}
    for table in tables:
        found = [d for d in api.find("dataset", "table_name", table) if d["database"]["id"] == db_id]
        ids[table] = found[0]["id"] if found else api.post(
            "/api/v1/dataset/", {"database": db_id, "schema": "public", "table_name": table})["id"]
        api.put(f"/api/v1/dataset/{ids[table]}/refresh", {})  # pick up new columns from Cube
    return ids


def chart_specs(ds: dict[str, int]) -> list[dict[str, Any]]:
    """Each chart: key, title, dataset, viz type, form data, and the query used to check it returns data."""
    specs: list[dict[str, Any]] = []
    revenue = metric("MEASURE(revenue)", "Revenue")
    revenue_or_zero = metric("COALESCE(MEASURE(revenue), 0)", "Revenue")  # e.g. no repeat revenue in Year 1: $0
    for kind, label in [("total", "Total revenue"), ("repeat", "Repeat revenue"), ("new", "New revenue")]:
        for year in YEAR_COLOURS:
            filters = [where("analysis_year_label", "==", year)]
            if kind != "total":
                filters.append(where("customer_type", "==", kind.capitalize()))
            specs.append({"key": f"{kind}_{year[-1]}", "title": f"{label} · {year}", "dataset": "customer_year",
                          "viz": "big_number_total",
                          "params": {"metric": revenue_or_zero, "adhoc_filters": filters, "subheader": year,
                                     "y_axis_format": "$,.0f", "header_font_size": 0.3, "subheader_font_size": 0.15},
                          "query": {"columns": [], "metrics": [revenue_or_zero], "filters": filters}})
    x_axis = {"label": "month_in_year_date", "sqlExpression": "month_in_year_date", "expressionType": "SQL",
              "columnType": "BASE_AXIS", "timeGrain": "P1M"}
    specs.append({"key": "mom", "title": "Revenue by month, Year 1 to Year 3", "dataset": "sales",
                  "viz": "echarts_timeseries_line",
                  "params": {"x_axis": "month_in_year_date", "time_grain_sqla": "P1M", "metrics": [revenue],
                             "groupby": ["analysis_year_label"], "adhoc_filters": [], "row_limit": 10000,
                             "x_axis_time_format": "%b", "y_axis_format": "$,.0f", "show_legend": True,
                             "legendOrientation": "top", "rich_tooltip": True, "markerEnabled": True,
                             "markerSize": 5, "color_scheme": "fcae_blues", "x_axis_title": "",
                             "truncateXAxis": True},
                  "query": {"columns": [x_axis, "analysis_year_label"], "metrics": [revenue], "filters": [],
                            "orderby": [[revenue, False]]}})
    last_12 = [where("is_last_12_months", "==", True)]
    for key, sql, label in [("products_revenue", "MEASURE(revenue)", "Revenue"),
                            ("products_popularity", "MEASURE(cd_pct)", "Share of customers who buy it")]:
        m = metric(sql, label)
        specs.append({"key": key, "title": f"{label} by category · last 12 months", "dataset": "sales",
                      "viz": "echarts_timeseries_bar",
                      "params": {"x_axis": "category", "metrics": [m], "groupby": [], "adhoc_filters": last_12,
                                 "orientation": "vertical", "x_axis_sort": label, "x_axis_sort_asc": False,
                                 "xAxisLabelRotation": 30,  # otherwise Superset hides labels that would touch
                                 "row_limit": 100, "show_value": True, "show_legend": False,
                                 "y_axis_format": "$,.0f" if key.endswith("revenue") else ",.0f",
                                 "color_scheme": "fcae_blues"},
                      "query": {"columns": ["category"], "metrics": [m], "filters": last_12}})
    customers = metric("MEASURE(customer_years)", "Customers")
    specs.append({"key": "pattern", "title": "Customers by buying pattern and year", "dataset": "purchase_frequency",
                  "viz": "pivot_table_v2",
                  "params": {"groupbyRows": [label_column("purchase_pattern", "Buying pattern")],
                             "groupbyColumns": [label_column("analysis_year_label", "Year")],
                             "metrics": [customers], "metricsLayout": "COLUMNS", "aggregateFunction": "Sum",
                             "colTotals": True, "rowTotals": False, "valueFormat": ",.0f", "adhoc_filters": [],
                             "row_limit": 1000,
                             "conditional_formatting": [{"colorScheme": "#1D4ED8", "column": "Customers",
                                                         "operator": "None"}]},
                  "query": {"columns": ["purchase_pattern", "analysis_year_label"], "metrics": [customers],
                            "filters": []}})
    for spec in specs:
        spec["params"].update({"viz_type": spec["viz"], "datasource": f"{ds[spec['dataset']]}__table"})
    return specs


def query_context(spec: dict[str, Any], ds_id: int) -> str:
    q = spec["query"]
    filters = [{"col": f["subject"], "op": f["operator"], "val": f["comparator"]} for f in q["filters"]]
    return json.dumps({
        "datasource": {"id": ds_id, "type": "table"}, "force": False, "result_format": "json", "result_type": "full",
        "form_data": spec["params"],
        "queries": [{"columns": q["columns"], "metrics": q["metrics"], "filters": filters,
                     "orderby": q.get("orderby", []), "row_limit": q.get("row_limit", 10000), "time_range": "No filter",
                     "extras": {"having": "", "where": ""}}]})


def markdown(text: str, width: int, height: int) -> dict[str, Any]:
    return {"type": "MARKDOWN", "meta": {"code": text, "width": width, "height": height}}


def heading(text: str, note: str = "") -> str:
    sub = f'<p style="margin:2px 0 0;color:#5B6270;font-size:13px">{note}</p>' if note else ""
    return f'<h3 style="margin:0;color:{RED};font-weight:600">{text}</h3>{sub}'


def layout(charts: dict[str, int], titles: dict[str, str]) -> dict[str, Any]:
    """Rows of the dashboard grid (12 columns wide), top to bottom, as in the wireframe."""
    def chart(key: str, width: int, height: int) -> dict[str, Any]:
        return {"type": "CHART", "meta": {"chartId": charts[key], "width": width, "height": height,
                                          "sliceName": titles[key]}}
    rows: list[list[dict[str, Any]]] = []
    for kind, label, note in [("total", "Total revenue", ""),
                              ("repeat", "Repeat revenue", "Customers who bought in an earlier year"),
                              ("new", "New revenue", "Customers whose first purchase was that year")]:
        rows.append([markdown(heading(label, note), 3, 21)] + [chart(f"{kind}_{n}", 3, 21) for n in "123"])
    rows.append([markdown(heading("How the business is doing, month by month",
                                  "Net revenue per month; each year = 12 months ending on the latest date"), 12, 9)])
    rows.append([chart("mom", 12, 60)])
    rows.append([markdown(heading("Which products make the most money, and which are most popular",
                                  "Last 12 months"), 12, 9)])
    rows.append([chart("products_revenue", 6, 50), chart("products_popularity", 6, 50)])
    rows.append([markdown(heading("Buying pattern, year by year", "Darker blue = more customers"), 12, 9)])
    rows.append([chart("pattern", 12, 45)])
    return grid_positions(rows, TITLE)


def grid_positions(rows: list[list[dict[str, Any]]], title: str) -> dict[str, Any]:
    """Dashboard position JSON from rows of grid items (CHART or MARKDOWN), top to bottom."""
    pos: dict[str, Any] = {"DASHBOARD_VERSION_KEY": "v2",
                           "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
                           "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
                           "HEADER_ID": {"type": "HEADER", "id": "HEADER_ID", "meta": {"text": title}}}
    for r, row in enumerate(rows, 1):
        row_id = f"ROW-{r}"
        pos["GRID_ID"]["children"].append(row_id)
        pos[row_id] = {"type": "ROW", "id": row_id, "children": [], "parents": ["ROOT_ID", "GRID_ID"],
                       "meta": {"background": "BACKGROUND_TRANSPARENT"}}
        for c, item in enumerate(row, 1):
            item_id = f"{item['type']}-{r}-{c}"
            pos[row_id]["children"].append(item_id)
            pos[item_id] = {**item, "id": item_id, "children": [], "parents": ["ROOT_ID", "GRID_ID", row_id]}
    return pos


def takeaway_html(api: Superset, slug: str) -> str:
    """The page's takeaway sentence (vw_report_takeaway through Cube), as a Markdown cell. Read when the
    dashboard is built, so rebuild the dashboards after the gold build. Empty if the page has none."""
    ds_id = dataset_ids(api, ["report_takeaway"])["report_takeaway"]
    q = {"columns": ["report_slug", "takeaway"], "metrics": [metric("MEASURE(reports)", "n")],
         "filters": [where("report_slug", "==", slug)]}
    rows = api.post("/api/v1/chart/data", json.loads(query_context(
        {"params": {"viz_type": "table", "datasource": f"{ds_id}__table"}, "query": q}, ds_id)))["result"][0]["data"]
    if not rows:
        return ""
    return (f'<div style="padding:10px 14px;border-left:4px solid {RED};background:#F7F8FA">'
            f'<p style="font-size:18px;line-height:1.5;margin:0;color:#16181D">{html.escape(rows[0]["takeaway"])}</p>'
            '</div>')


def with_takeaway(positions: dict[str, Any], text: str) -> dict[str, Any]:
    """Put the takeaway sentence in a full-width row above everything else on the dashboard."""
    if not text:
        return positions
    row_id, item_id = "ROW-takeaway", "MARKDOWN-takeaway"
    positions[row_id] = {"type": "ROW", "id": row_id, "children": [item_id], "parents": ["ROOT_ID", "GRID_ID"],
                         "meta": {"background": "BACKGROUND_TRANSPARENT"}}
    positions[item_id] = {**markdown(text, 12, 10), "id": item_id, "children": [],
                          "parents": ["ROOT_ID", "GRID_ID", row_id]}
    positions["GRID_ID"]["children"].insert(0, row_id)
    return positions


def native_filter(name: str, column: str, ds_id: int) -> dict[str, Any]:
    """A dashboard filter. Every dataset has a column of this name, so it narrows every chart."""
    return {"id": f"NATIVE_FILTER-{column}", "name": name, "filterType": "filter_select", "type": "NATIVE_FILTER",
            "targets": [{"datasetId": ds_id, "column": {"name": column}}],
            "controlValues": {"multiSelect": True, "enableEmptyFilter": False, "defaultToFirstItem": False,
                              "inverseSelection": False, "searchAllOptions": False},
            "defaultDataMask": {"extraFormData": {}, "filterState": {}, "ownState": {}},
            "cascadeParentIds": [], "scope": {"rootPath": ["ROOT_ID"], "excluded": []}, "description": ""}


def build() -> str:
    api = Superset()
    ds = dataset_ids(api)
    for old in api.find("dashboard", "slug", SLUG):  # replace: remove the old dashboard and its charts
        for c in api.get(f"/api/v1/dashboard/{old['id']}/charts")["result"]:
            api.delete(f"/api/v1/chart/{c['id']}")
        api.delete(f"/api/v1/dashboard/{old['id']}")

    metadata = {"color_scheme": "fcae_blues", "label_colors": LABEL_COLOURS, "refresh_frequency": 0,
                "native_filter_configuration": [native_filter("Segment", "segment_name", ds["sales"]),
                                                native_filter("Client location", "client_location", ds["sales"])],
                "cross_filters_enabled": False}
    dash_id = api.post("/api/v1/dashboard/", {"dashboard_title": TITLE, "slug": SLUG, "published": True,
                                              "json_metadata": json.dumps(metadata)})["id"]
    charts, titles = {}, {}
    for spec in chart_specs(ds):
        ds_id = ds[spec["dataset"]]
        charts[spec["key"]] = api.post("/api/v1/chart/", {
            "slice_name": spec["title"], "viz_type": spec["viz"], "datasource_id": ds_id,
            "datasource_type": "table", "params": json.dumps(spec["params"]),
            "query_context": query_context(spec, ds_id), "dashboards": [dash_id]})["id"]
        titles[spec["key"]] = spec["title"]
    # Superset links the charts listed in "positions" to the dashboard
    positions = with_takeaway(layout(charts, titles), takeaway_html(api, SLUG))
    api.put(f"/api/v1/dashboard/{dash_id}", {"position_json": json.dumps(positions), "css": DASHBOARD_CSS,
                                             "json_metadata": json.dumps({**metadata, "positions": positions})})

    api.post(f"/api/v1/dashboard/{dash_id}/embedded", {"allowed_domains": WEBSITE_ORIGINS})  # for the website

    failed = []
    for key, chart_id in charts.items():  # every chart must return rows from Cube
        r = api.s.get(f"{BASE}/api/v1/chart/{chart_id}/data/", timeout=120)
        rows = r.json().get("result", [{}])[0].get("rowcount", 0) if r.ok else 0
        if not rows:
            failed.append(f"{key}: {r.status_code} {r.text[:300]}")
    if failed:
        raise SystemExit("Charts without data:\n  " + "\n  ".join(failed))
    return f"{BASE}/superset/dashboard/{SLUG}/"


if __name__ == "__main__":
    print(f"{TITLE}: {build()}")


def publish(api: Superset, title: str, slug: str, specs: list[dict[str, Any]],
            layout_fn: Any, filters_fn: Any, metadata: dict[str, Any] | None = None) -> str:
    """Replace a dashboard: create its charts, lay them out, add filters, allow the website to embed it,
    then check every chart returns rows from Cube. layout_fn(charts, titles) -> positions;
    filters_fn(charts) -> native filter list."""
    for old in api.find("dashboard", "slug", slug):
        for c in api.get(f"/api/v1/dashboard/{old['id']}/charts")["result"]:
            api.delete(f"/api/v1/chart/{c['id']}")
        api.delete(f"/api/v1/dashboard/{old['id']}")
    dash_id = api.post("/api/v1/dashboard/", {"dashboard_title": title, "slug": slug, "published": True})["id"]
    charts, titles = {}, {}
    for spec in specs:
        ds_id = int(spec["params"]["datasource"].split("__")[0])
        charts[spec["key"]] = api.post("/api/v1/chart/", {
            "slice_name": spec["title"], "viz_type": spec["viz"], "datasource_id": ds_id,
            "datasource_type": "table", "params": json.dumps(spec["params"]),
            "query_context": query_context(spec, ds_id), "dashboards": [dash_id]})["id"]
        titles[spec["key"]] = spec["title"]
    meta = {"color_scheme": "fcae_blues", "refresh_frequency": 0, "cross_filters_enabled": False,
            "native_filter_configuration": filters_fn(charts), **(metadata or {})}
    positions = with_takeaway(layout_fn(charts, titles), takeaway_html(api, slug))
    api.put(f"/api/v1/dashboard/{dash_id}", {"position_json": json.dumps(positions), "css": DASHBOARD_CSS,
                                             "json_metadata": json.dumps({**meta, "positions": positions})})
    api.post(f"/api/v1/dashboard/{dash_id}/embedded", {"allowed_domains": WEBSITE_ORIGINS})
    failed = []
    for key, chart_id in charts.items():
        r = api.s.get(f"{BASE}/api/v1/chart/{chart_id}/data/", timeout=120)
        rows = r.json().get("result", [{}])[0].get("rowcount", 0) if r.ok else 0
        print(f"  {key:16} {rows} rows")
        if not rows:
            failed.append(f"{key}: {r.status_code} {r.text[:300]}")
    if failed:
        raise SystemExit("Charts without data:\n  " + "\n  ".join(failed))
    return f"{BASE}/superset/dashboard/{slug}/"

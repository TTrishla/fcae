"""Check every dashboard filter in Superset: each value of each filter, on every chart it reaches.

For every dashboard, every filter (Segment, Client location, ...) and every value it offers, each chart's
saved query runs again through Superset with that value applied, as when a visitor picks it. A chart that
answers with an error is a problem; a chart with no rows for a value is listed, since it shows "No results".

Usage (Superset and Cube running): make superset-check
"""
from __future__ import annotations

import json
import sys
from typing import Any

from build_dashboard import BASE, Superset


def dashboards(api: Superset) -> list[dict[str, Any]]:
    q = json.dumps({"page_size": 100, "columns": ["id", "dashboard_title", "slug"]})
    return api.get("/api/v1/dashboard/", q=q)["result"]


def filter_values(api: Superset, f: dict[str, Any]) -> list[Any]:
    target = f["targets"][0]
    r = api.get(f"/api/v1/datasource/table/{target['datasetId']}/column/{target['column']['name']}/values/")
    return [v for v in r["result"] if v is not None]


def run(api: Superset, chart_id: int, col: str | None = None, value: Any = None) -> tuple[str, int]:
    """Run a chart's saved query, optionally with one filter value; returns (error, rows)."""
    chart = api.get(f"/api/v1/chart/{chart_id}")["result"]
    if not chart.get("query_context"):
        return "", -1  # text and maps without a saved query are checked in the browser
    ctx = json.loads(chart["query_context"])
    if col is not None:
        for q in ctx["queries"]:
            # the visitor's choice replaces a saved condition on the same column
            q["filters"] = [x for x in q.get("filters", []) if x.get("col") != col]
            q["filters"].append({"col": col, "op": "IN", "val": [value]})
    r = api.s.post(f"{BASE}/api/v1/chart/data", json=ctx, timeout=120)
    if not r.ok:
        return f"{r.status_code} {r.text[:160]}", 0
    return "", sum(res.get("rowcount", 0) for res in r.json()["result"])


def main() -> int:
    api = Superset()
    problems: list[str] = []
    empty: list[str] = []
    for d in dashboards(api):
        meta = json.loads(api.get(f"/api/v1/dashboard/{d['id']}")["result"]["json_metadata"] or "{}")
        charts = {c["id"]: c["slice_name"] for c in api.get(f"/api/v1/dashboard/{d['id']}/charts")["result"]}
        filters = meta.get("native_filter_configuration", [])
        tried = 0
        for f in filters:
            col = f["targets"][0]["column"]["name"]
            for value in filter_values(api, f):
                for chart_id, name in charts.items():
                    if chart_id in f.get("scope", {}).get("excluded", []):
                        continue
                    error, rows = run(api, chart_id, col, value)
                    tried += 1
                    where = f"{d['dashboard_title']} · {name} [{f['name']} = {value}]"
                    if error:
                        problems.append(f"{where}: {error}")
                    elif rows == 0:
                        empty.append(where)
        if not filters:
            for chart_id, name in charts.items():
                error, _ = run(api, chart_id)
                tried += 1
                if error:
                    problems.append(f"{d['dashboard_title']} · {name}: {error}")
        print(f"{d['dashboard_title']}: {len(charts)} charts, {len(filters)} filter(s), {tried} chart runs")
    if empty:
        print(f"\nNo rows for this value ({len(empty)}), the chart shows No results:")
        print("  " + "\n  ".join(empty))
    print(f"\n{len(problems)} problem(s)." if problems else "\nNo problems.")
    for p in problems:
        print("  - " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

"""Build the two "Expansion Blueprint" dashboards in Superset from code.

Wireframe: https://claude.ai/artifact/51VJzKsv8KyiFnu9z44qkN (pages 6a and 6b)
  expansion-goal   the goal, the candidate cities compared, the chosen cities
  expansion-path   per-city heatmaps (coverage x level), year by year to the goal, what it takes
Every number comes from Cube (cubes expansion_city and expansion_path on the gold views); the goal,
cities, coverages and recommended setup come from the client config (expansion section).

Usage (Superset and Cube running): make superset-expansion   (or: python build_expansion.py goal)
"""
from __future__ import annotations

import json
import sys
from typing import Any

from build_atlas_geography import column
from build_dashboard import Superset, dataset_ids, metric, publish, query_context, where
from build_industry import (BLUE, chart, columns_chart, finish, kpi, line_chart, note, rows_layout, table,
                            text)


def chosen_cities(api: Superset, ds_id: int) -> list[str]:
    """The chosen cities, in config order (asked from Cube, so the page follows the config)."""
    q = {"columns": ["city"], "metrics": [metric("MEASURE(city_order_min)", "o")],
         "filters": [{"subject": "chosen", "operator": "==", "comparator": True}]}
    rows = api.post("/api/v1/chart/data", json.loads(query_context(
        {"params": {"viz_type": "table", "datasource": f"{ds_id}__table"}, "query": q}, ds_id)))["result"][0]["data"]
    return [r["city"] for r in sorted(rows, key=lambda r: r["o"])]


# ---------- 6a. Goal and cities

def goal(api: Superset) -> str:
    title, slug = "Expansion Blueprint: goal and cities", "expansion-goal"
    ds = dataset_ids(api, ["expansion_city", "expansion_path", "industry_standard"])
    comparison = [where("is_comparison", "==", True)]
    specs = [
        kpi("goal", "Your goal", "expansion_path", "goal_revenue", "$,.0f", "revenue over the next 5 years"),
        kpi("today", "Today", "industry_standard", "revenue", "$,.0f", "revenue, last 12 months",
            [where("standard_order", "==", 0)]),
        kpi("recommended", "Recommended setup", "expansion_path", "running_total", "$,.0f",
            "5-year total from the chosen cities"),
        columns_chart("cities", "Which cities could get you there", "expansion_city", "city",
                      [("five_year_revenue", "5-year revenue")], "$,.0f", order="five_year_revenue",
                      ascending=False, filters=[*comparison, where("is_today", "==", False)]),
        table("compare", "The cities compared", "expansion_city", [("city", "City")],
              [("businesses", "Businesses", ",.0f"), ("households", "Households $75K+", ",.0f"),
               ("growth_pct", "Industry growth a year %", "+,.1f"), ("year1_revenue", "Year 1", "$,.0f"),
               ("five_year_revenue", "5-year total", "$,.0f")],
              order="five_year_revenue", descending=True, filters=comparison, limit=20),
    ]
    rows = [
        [text("Your goal: revenue over the next 5 years",
              "Which two cities could get you there, from the same target market and benchmark as your area "
              "today")],
        [chart("goal", 4, 24), chart("today", 4, 24), chart("recommended", 4, 24)],
        [text("Which cities could get you there",
              "5-year revenue each city could bring at the comparison level and coverage (set in your plan)")],
        [chart("cities", 12, 60)],
        [text("The cities compared", "Same target market as today: grocery stores, restaurants and private "
                                     "schools (B2B); households earning $75K+ (B2C). Your area today is shown "
                                     "for comparison")],
        [chart("compare", 12, 48)],
        [note("Industry growth = change in the number of target businesses from 2022 to 2023 (US Census ZIP Code "
              "Business Patterns). A new city starts at the share of the full level you reach in your own area "
              "today, and rises in equal steps to the full level by year 5. Full level = level penetration × target "
              "market × revenue per customer, growing each year with the industry.", 12, 9)],
        [text("Why these two cities", "The biggest markets within a day's drive of your warehouse")],
        [note("Size: the two biggest target markets in the comparison. Growth: both are growing. Each needs its "
              "own warehouse. Together they make the most of any pair, so the goal is reachable at a level you "
              "already reach in your own best zip codes.", 12, 9)],
    ]
    return publish(api, title, slug, finish(specs, ds), rows_layout(title, rows), lambda charts: [])


# ---------- 6b. The 5-year path

def heatmap(key: str, city: str) -> dict[str, Any]:
    """One city: 5-year revenue for each coverage (rows) and benchmark level (columns, highest first)."""
    total = metric("MEASURE(five_year_revenue)", "5-year revenue")
    rows_col, cols_col = column("coverage", "Coverage"), column("level", "Level")
    city_filter = [where("city", "==", city)]
    return {"key": key, "title": city, "dataset": "expansion_city", "viz": "pivot_table_v2",
            "params": {"groupbyRows": [rows_col], "groupbyColumns": [cols_col], "metrics": [total],
                       "metricsLayout": "COLUMNS", "aggregateFunction": "Sum", "colTotals": False,
                       "rowTotals": False, "valueFormat": "$,.2s", "adhoc_filters": city_filter,
                       "row_limit": 1000, "rowOrder": "key_a_to_z", "colOrder": "value_z_to_a",
                       "conditional_formatting": [{"colorScheme": BLUE, "column": "5-year revenue",
                                                   "operator": "None"}]},
            "query": {"columns": [rows_col, cols_col], "metrics": [total], "filters": city_filter}}


def path(api: Superset) -> str:
    title, slug = "Expansion Blueprint: 5-year path", "expansion-path"
    ds = dataset_ids(api, ["expansion_city", "expansion_path"])
    cities = chosen_cities(api, ds["expansion_city"])
    recommended = [where("is_recommended", "==", True)]
    specs = [
        kpi("total", "5-year total", "expansion_path", "running_total", "$,.0f", "from the chosen cities"),
        kpi("coverage", "Coverage", "expansion_city", "miles_min", ",.0f", "miles around each city centre",
            recommended),
        kpi("start", "Gradual start", "expansion_city", "ramp_start_pct", ",.0f",
            "% of the full level in year 1, rising to 100% by year 5", recommended),
        kpi("reached", "Goal reached", "expansion_path", "goal_reached_year", ",.0f", "year of the plan"),
        *(heatmap(f"city_{i}", city) for i, city in enumerate(cities)),
        columns_chart("years", "Revenue from each city, every year", "expansion_path", "year_label",
                      [("revenue", "Revenue")], "$,.0f", order="plan_year_min", groupby=["city"], stack=True),
        line_chart("running", "Running total against the goal", "expansion_path", "year_label",
                   [("running_total", "Running total"), ("goal_revenue", "Goal")], "$,.0f", order="plan_year_min"),
        table("takes", "What it takes", "expansion_city", [("city", "City")],
              [("b2b_customers_needed", "Businesses needed", ",.0f"), ("businesses", "Businesses in reach", ",.0f"),
               ("b2c_customers_needed", "Households needed", ",.0f"), ("households", "Households in reach", ",.0f"),
               ("year1_revenue", "Year 1 (gradual start)", "$,.0f"),
               ("full_level_revenue", "A year at the full level", "$,.0f"), ("five_year_revenue", "5-year total", "$,.0f")],
              order="city_order_min", filters=[*recommended, where("chosen", "==", True)]),
    ]
    width = 12 // max(1, len(cities))
    rows = [
        [text("The path to the goal: how much you cover and how deep you go",
              "The chosen cities together, year by year, and what it takes")],
        [chart("total", 3, 24), chart("coverage", 3, 24), chart("start", 3, 24), chart("reached", 3, 24)],
        [text("How much you cover and how deep you go",
              "5-year revenue from each city for each coverage and benchmark level. Darker = more")],
        [chart(f"city_{i}", width, 40) for i in range(len(cities))],
        [note("Wider coverage means more customers to reach; a higher level means a bigger share of them. "
              "The recommended coverage and level are set in your plan.", 12, 7)],
        [text("Year by year", "Revenue from each city every year, and the running total against the goal")],
        [chart("years", 6, 55), chart("running", 6, 55)],
        [text("What it takes", "Customers each city needs at the recommended level and coverage")],
        [note("<b>Read with care.</b> Each city starts where you are in your own area today and reaches the full "
              "level by year 5. A slower start than that pushes the goal further out.", 12, 6)],
        [chart("takes", 12, 30)],
        [text("Action items", "How to get there faster")],
        [note("Open a warehouse in each city. Buy a wholesaler (acquisition partner) in each city to start with "
              "customers. Team up with caterers, bakeries and cold-chain trucking (strategic partners). Start with "
              "the best zip codes in each city. You approve the cities, coverage, benchmark level and growth source "
              "before the work starts.", 12, 9)],
    ]
    return publish(api, title, slug, finish(specs, ds), rows_layout(title, rows), lambda charts: [])


PAGES = {"goal": goal, "path": path}


if __name__ == "__main__":
    api = Superset()
    for name in sys.argv[1:] or list(PAGES):
        print(f"{name}: {PAGES[name](api)}")

"""Build the "Customer Atlas: summary" dashboard in Superset from code.

Wireframe: https://claude.ai/artifact/51VJzKsv8KyiFnu9z44qkN (page 4a)
Who the customers are: how many, repeat vs one-time, current / new / previous, B2B vs B2C, and the buying
pattern by year. Every number comes from Cube (cubes customer_status and purchase_frequency, built on the
gold Customer Atlas views); the classifications are made in gold SQL.

Usage (Superset and Cube running): make superset-summary
"""
from __future__ import annotations

from typing import Any

from build_atlas_geography import column
from build_dashboard import (Superset, dataset_ids, grid_positions, heading, markdown, metric, native_filter,
                             publish, where)

TITLE = "Customer Atlas: summary"
SLUG = "customer-atlas-summary"
DATASETS = ["customer_status", "purchase_frequency"]
BLUE = "#1D4ED8"


def big_number(key: str, title: str, purchase_type: str | None) -> dict[str, Any]:
    m = metric("MEASURE(customers)", "Customers")
    filters = [where("purchase_type", "==", purchase_type)] if purchase_type else []
    return {"key": key, "title": title, "dataset": "customer_status", "viz": "big_number_total",
            "params": {"metric": m, "adhoc_filters": filters, "subheader": title.lower(), "y_axis_format": ",.0f",
                       "header_font_size": 0.3, "subheader_font_size": 0.15},
            "query": {"columns": [], "metrics": [m], "filters": filters}}


def split_table(key: str, title: str, dim: str, header: str) -> dict[str, Any]:
    metrics = [metric("MEASURE(customers)", "Customers"), metric("MEASURE(revenue)", "Revenue")]
    return {"key": key, "title": title, "dataset": "customer_status", "viz": "table",
            "params": {"query_mode": "aggregate", "groupby": [column(dim, header)], "metrics": metrics,
                       "timeseries_limit_metric": metrics[1], "order_desc": True, "row_limit": 20,
                       "adhoc_filters": [], "include_search": False, "show_cell_bars": True, "color_pn": False,
                       "column_config": {"Customers": {"d3NumberFormat": ",.0f"},
                                         "Revenue": {"d3NumberFormat": "$,.0f"}}},
            "query": {"columns": [column(dim, header)], "metrics": metrics, "filters": [],
                      "orderby": [[metrics[1], False]]}}


def chart_specs(ds: dict[str, int]) -> list[dict[str, Any]]:
    customers = metric("MEASURE(customer_years)", "Customers")
    specs = [
        big_number("customers", "Customers", None),
        big_number("repeat", "Repeat customers", "Repeat"),
        big_number("one_time", "One-time customers", "One-time"),
        split_table("status", "Customer status", "customer_status", "Status"),
        split_table("segment", "B2B and B2C", "upper(segment_name)", "Segment"),
        {"key": "pattern", "title": "Customers by buying pattern and year", "dataset": "purchase_frequency",
         "viz": "pivot_table_v2",
         "params": {"groupbyRows": [column("purchase_pattern", "Buying pattern")],
                    "groupbyColumns": [column("analysis_year_label", "Year")],
                    "metrics": [customers], "metricsLayout": "COLUMNS", "aggregateFunction": "Sum",
                    "colTotals": True, "rowTotals": False, "valueFormat": ",.0f", "adhoc_filters": [],
                    "row_limit": 1000,
                    "conditional_formatting": [{"colorScheme": BLUE, "column": "Customers", "operator": "None"}]},
         "query": {"columns": [column("purchase_pattern", "Buying pattern"), column("analysis_year_label", "Year")],
                   "metrics": [customers],
                   "filters": []}},
    ]
    for spec in specs:
        spec["params"].update({"viz_type": spec["viz"], "datasource": f"{ds[spec['dataset']]}__table"})
    return specs


def layout(charts: dict[str, int], titles: dict[str, str]) -> dict[str, Any]:
    def chart(key: str, width: int, height: int) -> dict[str, Any]:
        return {"type": "CHART", "meta": {"chartId": charts[key], "width": width, "height": height,
                                          "sliceName": titles[key]}}
    rows = [
        [markdown(heading("Your customers at a glance", "All three years. Repeat = bought on more than one "
                                                        "date; one-time = a single purchase date"), 12, 9)],
        [chart("customers", 4, 24), chart("repeat", 4, 24), chart("one_time", 4, 24)],
        [markdown(heading("Customer status", "Current = bought in the last 12 months and before; new = first "
                                             "purchase in the last 12 months; previous = no purchase in the "
                                             "last 12 months"), 6, 12),
         markdown(heading("B2B and B2C", "Businesses and households"), 6, 12)],
        [chart("status", 6, 40), chart("segment", 6, 40)],
        [markdown(heading("Buying pattern, year by year",
                          "Frequent, occasional, burst or one-time buyers in each year. Darker blue = more "
                          "customers"), 12, 9)],
        [chart("pattern", 12, 45)],
    ]
    return grid_positions(rows, TITLE)


def build() -> str:
    api = Superset()
    ds = dataset_ids(api, DATASETS)

    def filters(charts: dict[str, int]) -> list[dict[str, Any]]:
        return [native_filter("Segment", "segment_name", ds["customer_status"])]
    return publish(api, TITLE, SLUG, chart_specs(ds), layout, filters)


if __name__ == "__main__":
    print(f"{TITLE}: {build()}")

"""Build the "Customer Atlas: operating radius" dashboard in Superset from code.

Wireframe: https://claude.ai/artifact/51VJzKsv8KyiFnu9z44qkN (page 4c)
How far customers are from the client location: headline distances, customer density by distance band
(rings and table), revenue by band, and reach by segment and by year. Every number comes from Cube
(cubes operating_radius and distance_band, built on the gold geography views).

Usage (Superset and Cube running): make superset-radius
"""
from __future__ import annotations

from typing import Any

from build_atlas_geography import column, map_params, rings_viewport
from build_dashboard import (Superset, dataset_ids, grid_positions, heading, markdown, metric, native_filter,
                             publish, where)

TITLE = "Customer Atlas: operating radius"
SLUG = "customer-atlas-radius"
DATASETS = ["operating_radius", "distance_band"]
BLUE = "#1D4ED8"


def big_number(key: str, title: str, measure: str, label: str, fmt: str, subheader: str) -> dict[str, Any]:
    m = metric(f"MEASURE({measure})", label)
    everyone = [where("scope", "==", "All customers")]
    return {"key": key, "title": title, "dataset": "operating_radius", "viz": "big_number_total",
            "params": {"metric": m, "adhoc_filters": everyone, "subheader": subheader, "y_axis_format": fmt,
                       "header_font_size": 0.3, "subheader_font_size": 0.15},
            "query": {"columns": [], "metrics": [m], "filters": everyone}}


def reach_table(key: str, title: str, scope: str, header: str) -> dict[str, Any]:
    scoped = [where("scope", "==", scope)]
    metrics = [metric("MEASURE(customers)", "Customers"),
               metric("MEASURE(half_miles)", "Half within (mi)"),
               metric("MEASURE(reach_miles)", "85% within (mi)"),
               metric("MEASURE(average_miles)", "Average (mi)"),
               metric("MEASURE(revenue_inside_half_pct)", "Revenue inside half radius %")]
    order = metric("MEASURE(scope_order_max)", "Order")
    return {"key": key, "title": title, "dataset": "operating_radius", "viz": "table",
            "params": {"query_mode": "aggregate", "groupby": [column("scope_value", header)], "metrics": metrics,
                       "timeseries_limit_metric": order, "order_desc": False, "row_limit": 20,
                       "adhoc_filters": scoped, "include_search": False, "show_cell_bars": False,
                       "column_config": {"Customers": {"d3NumberFormat": ",.0f"},
                                         "Half within (mi)": {"d3NumberFormat": ",.1f"},
                                         "85% within (mi)": {"d3NumberFormat": ",.1f"},
                                         "Average (mi)": {"d3NumberFormat": ",.1f"},
                                         "Revenue inside half radius %": {"d3NumberFormat": ",.0f"}}},
            "query": {"columns": [column("scope_value", header)], "metrics": metrics, "filters": scoped,
                      "orderby": [[order, True]]}}


def chart_specs(ds: dict[str, int], ring_view: dict[str, float]) -> list[dict[str, Any]]:
    specs = [
        big_number("half", "Half of customers within", "half_miles", "Miles", ",.1f", "miles"),
        big_number("reach", "85% of customers within", "reach_miles", "Miles", ",.1f", "miles"),
        big_number("revenue_half", "Revenue from inside the half-customer radius", "revenue_inside_half_pct",
                   "Share", ",.0f", "% of revenue"),
        big_number("furthest", "Furthest customer", "furthest_miles", "Miles", ",.1f", "miles"),
    ]

    # Rings around the client location, shaded by customers per square mile.
    density = metric("MEASURE(density_100)", "Customers per 100 sq miles")
    specs.append({
        "key": "rings", "title": "Customer density by distance band", "dataset": "distance_band",
        "viz": "deck_polygon",
        "params": {**map_params(ring_view), "autozoom": False, "line_column": "ring_polygon", "line_type": "json",
                   "metric": density, "point_radius_fixed": {"type": "fix", "value": 0},
                   "reverse_long_lat": False, "filled": True, "stroked": True, "extruded": False,
                   "line_width": 2, "line_width_unit": "pixels", "opacity": 70,
                   "stroke_color_picker": {"r": 255, "g": 255, "b": 255, "a": 1},
                   "color_scheme_type": "linear_palette", "linear_color_scheme": "fcae_blue_scale",
                   "legend_position": "tr", "legend_format": ".1f", "num_buckets": 5,
                   "tooltip_contents": [
                       {"item_type": "column", "column_name": "band_label", "verbose_name": "Band"},
                       {"item_type": "metric", "metric_name": "Customers per 100 sq miles",
                        "label": "Customers per 100 sq miles", "verbose_name": "Customers per 100 sq miles"}]},
        "query": {"columns": ["ring_polygon", "band_label"], "metrics": [density],
                  "filters": [{"subject": "ring_polygon", "operator": "IS NOT NULL", "comparator": None}]},
    })

    # The bands as a table: customers, share, running coverage, density.
    band_metrics = [metric("MEASURE(outer_miles)", "Outer edge (miles)"),
                    metric("MEASURE(customers_in_band)", "Customers"),
                    metric("MEASURE(band_share_pct)", "Share %"),
                    metric("MEASURE(coverage_pct)", "Coverage %"),
                    metric("MEASURE(density_100)", "Per 100 sq miles")]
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
                                     "Per 100 sq miles": {"d3NumberFormat": ",.1f"}},
                   "conditional_formatting": [{"colorScheme": BLUE, "column": "Coverage %",
                                               "operator": "≥", "targetValue": 85}]},
        "query": {"columns": [column("band_label", "Band")], "metrics": band_metrics, "filters": [],
                  "orderby": [[band_metrics[0], True]]},
    })

    # Revenue by band, nearest first: per 100 sq miles, because the bands are different widths.
    band_revenue = metric("MEASURE(revenue_100)", "Revenue per 100 sq miles")
    band_order = metric("MEASURE(outer_miles_or_last)", "Band order")
    specs.append({
        "key": "band_revenue", "title": "Revenue by distance band", "dataset": "distance_band",
        "viz": "echarts_timeseries_bar",
        "params": {"x_axis": "band_label", "metrics": [band_revenue], "groupby": [], "adhoc_filters": [],
                   "x_axis_sort": "Band order", "x_axis_sort_asc": True, "timeseries_limit_metric": band_order,
                   "row_limit": 20, "show_value": True, "show_legend": False, "y_axis_format": "$,.3s",
                   "orientation": "vertical", "xAxisLabelInterval": "0",
                   "color_scheme": "fcae_blues", "x_axis_title": "", "y_axis_title": ""},
        "query": {"columns": ["band_label"], "metrics": [band_revenue, band_order], "filters": [],
                  "orderby": [[band_order, True]]},
    })

    revenue_metrics = [metric("MEASURE(revenue_in_band)", "Revenue"), metric("MEASURE(band_area)", "Area (sq miles)")]
    specs.append({
        "key": "band_revenue_table", "title": "Revenue in each band", "dataset": "distance_band", "viz": "table",
        "params": {"query_mode": "aggregate", "groupby": [column("band_label", "Band")], "metrics": revenue_metrics,
                   "timeseries_limit_metric": band_order, "order_desc": False, "row_limit": 10, "adhoc_filters": [],
                   "include_search": False, "show_cell_bars": False,
                   "column_config": {"Revenue": {"d3NumberFormat": "$,.3s"},
                                     "Area (sq miles)": {"d3NumberFormat": ",.0f"}}},
        "query": {"columns": [column("band_label", "Band")], "metrics": [*revenue_metrics, band_order],
                  "filters": [], "orderby": [[band_order, True]]},
    })

    specs.append(reach_table("segments", "Reach by segment", "Segment", "Segment"))
    specs.append(reach_table("years", "Reach by year", "Year", "Year"))
    for spec in specs:
        spec["params"].update({"viz_type": spec["viz"], "datasource": f"{ds[spec['dataset']]}__table"})
    return specs


def layout(charts: dict[str, int], titles: dict[str, str]) -> dict[str, Any]:
    def chart(key: str, width: int, height: int) -> dict[str, Any]:
        return {"type": "CHART", "meta": {"chartId": charts[key], "width": width, "height": height,
                                          "sliceName": titles[key]}}
    rows = [
        [markdown(heading("How far your customers are", "Straight-line miles from the client location to each "
                                                        "customer's zip code, all three years"), 12, 9)],
        [chart("half", 3, 26), chart("reach", 3, 26), chart("revenue_half", 3, 26), chart("furthest", 3, 26)],
        [markdown(heading("Customer density by distance band",
                          "Darker ring = more customers in each 100 square miles. The last band covers at least 85% of "
                          "customers where the data allows."), 12, 10)],
        [chart("rings", 6, 90), chart("bands", 6, 90)],
        [markdown(heading("Revenue by distance band", "The bands are different widths, so each is shown per 100 "
                                                      "square miles: a fair way to compare near and far"), 6, 9),
         markdown(heading("Revenue in each band", "Net revenue from the customers in each band, all three years"),
                  6, 9)],
        [chart("band_revenue", 6, 55), chart("band_revenue_table", 6, 55)],
        [markdown(heading("Reach by segment and by year",
                          "Distance within which half and 85% of the customers are"), 12, 9)],
        [chart("segments", 6, 48), chart("years", 6, 48)],
    ]
    return grid_positions(rows, TITLE)


def build() -> str:
    api = Superset()
    ds = dataset_ids(api, DATASETS)

    def filters(charts: dict[str, int]) -> list[dict[str, Any]]:
        return [native_filter("Client location", "client_location", ds["operating_radius"])]
    return publish(api, TITLE, SLUG, chart_specs(ds, rings_viewport(api, ds["distance_band"])), layout, filters)


if __name__ == "__main__":
    print(f"{TITLE}: {build()}")

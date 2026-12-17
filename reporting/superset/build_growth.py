"""Build the personas, cross-selling and partners dashboards in Superset from code.

  customer-atlas-personas       your ideal customers: who they are and how they buy, B2B and B2C
  customer-atlas-cross-selling  what to offer each customer next, and the referral list
  expansion-partners            strategic and acquisition partner candidates, and where to look first
Every number comes from Cube (semantic/model/cubes/growth.js on the gold views). Charts are vertical
columns, never horizontal bars.

Usage (Superset and Cube running): make superset-growth   (or: python build_growth.py personas)
"""
from __future__ import annotations

import html
import json
import sys

from build_atlas_geography import column, map_params
from build_dashboard import Superset, dataset_ids, metric, publish, query_context, where
from build_industry import (area_view, chart, columns_chart, finish, kpi, note, rows_layout, table, text)

Spec = dict


def top(n: int, spec: Spec) -> Spec:
    """Only the first n rows of a chart (its own order)."""
    spec["params"]["row_limit"] = n
    spec["query"]["row_limit"] = n
    return spec


# ---------- Customer Atlas: your ideal customers

def story_rows(api: Superset, ds_id: int) -> dict[str, list[dict[str, str]]]:
    """The persona in words (vw_persona_story through Cube), per segment, in section order. Read when the
    dashboard is built: Superset's Handlebars chart breaks embedded dashboards, so the text goes into
    Markdown cells. Rebuild the dashboard (make superset-growth) after the gold build."""
    q = {"columns": ["segment_name", "persona_name", "heading", "body"],
         "metrics": [metric("MEASURE(section_order_min)", "o")], "filters": []}
    rows = api.post("/api/v1/chart/data", json.loads(query_context(
        {"params": {"viz_type": "table", "datasource": f"{ds_id}__table"}, "query": q}, ds_id)))["result"][0]["data"]
    out: dict[str, list[dict[str, str]]] = {}
    for r in sorted(rows, key=lambda r: r["o"]):
        out.setdefault(r["segment_name"], []).append(r)
    return out


def profile_html(rows: list[dict[str, str]], intro: bool = False) -> str:
    """One persona as headings and sentences (Markdown cell HTML; text escaped)."""
    esc = html.escape
    head = "" if intro else (f'<h2 style="color:#991B1B;font-size:22px;margin:4px 0 6px">'
                             f'{esc(rows[0]["persona_name"])}</h2>')
    parts = [f'<h4 style="color:#1E3A8A;font-size:12px;letter-spacing:.05em;text-transform:uppercase;'
             f'margin:16px 0 4px">{esc(r["heading"])}</h4>'
             f'<p style="font-size:16px;line-height:1.6;margin:0;color:#16181D">{esc(r["body"])}</p>' for r in rows]
    return f'<div style="padding:8px 14px">{head}{"".join(parts)}</div>'


def personas(api: Superset) -> str:
    title, slug = "Customer Atlas: your ideal customers", "customer-atlas-personas"
    ds = dataset_ids(api, ["persona", "persona_story"])
    story = story_rows(api, ds["persona_story"])
    specs: list[Spec] = [
        columns_chart("spend", "Revenue a year per customer", "persona", "segment_name",
                      [("ideal_revenue_per_customer_12m", "Ideal customer"),
                       ("revenue_per_customer_12m", "Average customer")], "$,.0f"),
    ]
    rows = [
        [text("Meet your ideal customers", "Who your best customers are, how they buy, and how to find more like "
                                           "them, in plain words")],
        [("text", profile_html(story["All"], intro=True), 12, 18)],
        [("text", profile_html(story["b2b"]), 6, 85), ("text", profile_html(story["b2c"]), 6, 85)],
        [text("What an ideal customer is worth", "Revenue a year per customer, last 12 months", 6),
         text("How to use this", "", 6)],
        [chart("spend", 6, 55),
         note("Aim your marketing at people like these: the same kind of business, or households in zip codes "
              "like theirs, within the same distance. Lead with what they buy most, before their busiest month. "
              "The rule for an ideal customer is set in your plan, and you can change it.", 6, 55)],
    ]
    return publish(api, title, slug, finish(specs, ds), rows_layout(title, rows), lambda charts: [])


# ---------- Customer Atlas: sell more (cross-selling)

def cross_selling(api: Superset) -> str:
    title, slug = "Customer Atlas: sell more to the customers you have", "customer-atlas-cross-selling"
    ds = dataset_ids(api, ["cross_selling", "cross_selling_customer"])
    everyone = [where("segment_name", "==", "All")]
    specs: list[Spec] = [
        kpi("customers", "Customers to offer something new", "cross_selling_customer", "customers", ",.0f",
            "buy one product, not yet another"),
        kpi("current", "Buying now", "cross_selling_customer", "customers", ",.0f",
            "of them bought in the last 12 months (first-time buyers included)",
            [where("last_12_months", "==", "Bought in the last 12 months")]),
        kpi("previous", "Not buying now", "cross_selling_customer", "customers", ",.0f",
            "of them have not bought in the last 12 months: win them back",
            [where("last_12_months", "==", "No purchase in 12 months")]),
        top(10, columns_chart("gaps", "Customers who buy the first product but not the second", "cross_selling",
                      "pair_label", [("customers_a_not_b", "Customers")], ",.0f", order="customers_a_not_b",
                      ascending=False, filters=everyone)),
        table("pairs", "Bought together", "cross_selling",
              [("product_a", "They buy"), ("product_b", "Offer them")],
              [("customers_a", "Buy the first", ",.0f"), ("customers_both", "Buy both", ",.0f"),
               ("attach_rate_pct", "Also buy the second %", ",.0f"),
               ("customers_a_not_b", "Buy the first, not the second", ",.0f")],
              order="customers_a_not_b", descending=True, filters=everyone, limit=30),
        table("offers", "What to offer each customer", "cross_selling_customer",
              [("customer_name", "Customer"), ("segment_name", "Segment"), ("customer_type", "Type"),
               ("last_12_months", "Last 12 months"), ("product_to_offer", "Offer"), ("because_they_buy", "Because they buy")],
              [("attach_rate_pct", "Bought together by %", ",.0f")], order="attach_rate_pct", descending=True,
              limit=300),
    ]
    rows = [
        [text("Sell more to the customers you have",
              "Products your customers often buy together, and who buys one but not yet the other (last 3 years)")],
        [chart("customers", 4, 24), chart("current", 4, 24), chart("previous", 4, 24)],
        [text("The 10 biggest gaps", "Customers who buy the first product but not the second. The longer the "
                                  "column, the more customers to offer it to")],
        [chart("gaps", 12, 60)],
        [text("Bought together", "Of the customers who buy the first product, the share who also buy the "
                                 "second")],
        [chart("pairs", 12, 50)],
        [text("What to offer each customer", "The product most often bought with what they already buy. Previous "
                                             "customers are a reason to call them back")],
        [chart("offers", 12, 70)],
    ]
    return publish(api, title, slug, finish(specs, ds), rows_layout(title, rows), lambda charts: [])


# ---------- Expansion Blueprint: partners

def partners(api: Superset) -> str:
    title, slug = "Expansion Blueprint: partners", "expansion-partners"
    ds = dataset_ids(api, ["partner_zip", "partner_type"])
    strategic = [where("partner_kind", "==", "Strategic partner")]
    acquisition = [where("partner_kind", "==", "Acquisition partner")]
    view = area_view(api)
    candidates = metric("MEASURE(businesses)", "Candidates")
    potential = metric("MEASURE(potential_at_top_level)", "Untapped revenue a year")
    specs: list[Spec] = [
        kpi("strategic", "Strategic partner candidates", "partner_zip", "businesses", ",.0f",
            "same customers, products you don't sell", strategic),
        kpi("acquisition", "Acquisition partner candidates", "partner_zip", "businesses", ",.0f",
            "wholesalers you could buy", acquisition),
        kpi("zips", "Zip codes with candidates", "partner_zip", "zip_codes", ",.0f", "inside your radius"),
        table("types", "Partner candidates by type", "partner_type",
              [("partner_kind", "Kind"), ("official_name", "Official name (industry code)")],
              [("businesses", "Candidates", ",.0f"), ("zip_codes", "Zip codes", ",.0f"),
               ("businesses_in_top_10_zips", "In your 10 priority zip codes", ",.0f")],
              order="businesses", descending=True),
        {"key": "map", "title": "Where the candidates are", "dataset": "partner_zip", "viz": "deck_scatter",
         "params": {**map_params(view),
                    "spatial": {"type": "latlong", "latCol": "latitude", "lonCol": "longitude"},
                    "metrics": [candidates, potential], "dimension": "partner_kind",
                    "color_scheme": "fcae_blues", "point_radius_fixed": {"type": "fix", "value": 900},
                    "point_unit": "radius_m", "min_radius": 6, "max_radius": 14, "multiplier": 1,
                    "tooltip_contents": [
                        {"item_type": "column", "column_name": "zip_label", "verbose_name": "Zip code"},
                        {"item_type": "column", "column_name": "partner_kind", "verbose_name": "Kind"},
                        {"item_type": "column", "column_name": "types", "verbose_name": "Types"},
                        *({"item_type": "metric", "metric_name": m["label"], "label": m["label"],
                           "verbose_name": m["label"]} for m in (candidates, potential))]},
         "query": {"columns": ["longitude", "latitude", "zip_label", "partner_kind", "types"],
                   "metrics": [candidates, potential], "filters": []}},
        *(table(f"top_{k}", f"Where to look first: {label}", "partner_zip",
                [("zip_label", "Zip code"), ("types", "Types (candidates)")],
                [("potential_at_top_level", "Untapped revenue a year", "$,.0f"),
                 ("customers", "Your customers there", ",.0f"), ("businesses", "Candidates", ",.0f")],
                order="priority_rank_min", filters=f, limit=10)
          for k, label, f in (("strategic", "strategic partners", strategic),
                              ("acquisition", "acquisition partners", acquisition))),
    ]
    rows = [
        [text("Partners: grow faster with other businesses",
              "Strategic partners sell to the same customers; acquisition partners are wholesalers you could buy")],
        [chart("strategic", 4, 24), chart("acquisition", 4, 24), chart("zips", 4, 24)],
        [text("Who they are", "Businesses of each type inside your radius (US Census ZIP Code Business "
                              "Patterns, latest year)", 6),
         text("Where they are", "Hover a zip code for the candidates and its untapped revenue", 6)],
        [chart("types", 6, 60), chart("map", 6, 60)],
        [text("Where to look first", "Zip codes with the most untapped revenue at your top benchmark level come "
                                     "first: a partner there brings you customers you don't reach yet")],
        [chart("top_strategic", 6, 45), chart("top_acquisition", 6, 45)],
        [note("The Census counts businesses by type and zip code but does not name them. Names and contacts come "
              "next, from public business listings, for the zip codes you choose.", 12, 7)],
    ]
    return publish(api, title, slug, finish(specs, ds), rows_layout(title, rows), lambda charts: [])


PAGES = {"personas": personas, "cross_selling": cross_selling, "partners": partners}


if __name__ == "__main__":
    api = Superset()
    for name in sys.argv[1:] or list(PAGES):
        print(f"{name}: {PAGES[name](api)}")

"""Silver -> gold star schema for one client.

Tables: fact_transaction, dim_customer, dim_customer_segment, dim_location,
dim_product_services (category only), dim_client_location, dim_date. For clients with a market section:
the market tables and the Industry Analysis / Expansion Blueprint views (public reference data).
Usage: python -m pipelines.gold.build [--client CLIENT_ID]
"""
from __future__ import annotations

import argparse
import json
from typing import Any

from pipelines.common.config import (Settings, active_clients, client_segments, gold_export_dir, load_settings,
                                     operating_radius, schema, home_story_file, website_export_file)
from pipelines.common.warehouse import RunLogEntry, connect, log_run, new_run_id, now, q, render_sql, run_sql_script
from pipelines.reference.market import ensure_market_data, figures
from pipelines.reference.zip_centroids import ensure_zip_centroids
from pipelines.silver.build import bronze_table, silver_table, sql_str

PIPELINE = "gold_build"
ATLAS_VIEWS = ["vw_arc_cd", "vw_current_region_arc_cd", "vw_customer_new_vs_repeat", "vw_customer_purchase_frequency",
               "vw_customer_year_revenue", "vw_seasonality", "vw_cross_selling", "vw_cross_selling_customer"]
GEOGRAPHY_VIEWS = ["vw_customer_distance", "vw_distance_bands", "vw_customer_distance_band", "vw_customer_geography",
                   "vw_operating_radius"]
MARKET_TABLES = ["vw_operating_radius_setting", "dim_target_market_attribute", "fact_market_area_zip",
                 "fact_household_income", "fact_target_market_count", "fact_competitor_count", "ref_industry_figure",
                 "ref_household_spending", "dim_partner_type", "fact_partner_count", "fact_zip_profile"]
MARKET_VIEWS = ["vw_benchmark_level_setting", "vw_revenue_per_customer", "vw_market_zip", "vw_penetration_zip",
                "vw_benchmark_level", "vw_penetration_zip_level", "vw_penetration_band", "vw_potential_zip",
                "vw_product_potential_zip", "vw_product_potential", "vw_competitor_trend", "vw_competitor_change",
                "vw_competitor_zip", "vw_competitor_type", "vw_industry_standard", "vw_market_share",
                "vw_share_scenario", "vw_expansion_city_segment", "vw_expansion_city", "vw_expansion_path",
                "vw_ideal_customer", "vw_persona", "vw_persona_story", "vw_partner_zip", "vw_partner_type",
                "vw_report_takeaway"]
STORY_VIEWS = ["vw_home_story", "vw_home_story_points"]  # the Home page story, exported as JSON
FOUNDATION_VIEWS = ["vw_data_foundation_summary", "vw_data_checks", "vw_sample_upload"]  # for the website, exported as JSON
COVERAGE_VIEWS = ["vw_data_coverage"]  # months of data and the report flag (red / green / purple)
GOLD_TABLES = ["dim_date", "dim_customer_segment", "dim_location", "dim_client_location", "dim_customer",
               "dim_product_services", "fact_transaction"]


def client_locations_values(settings: Settings, client: dict[str, Any]) -> str:
    """The client's locations as VALUES rows, with the analyst's confirmed radius (NULL until the radius file exists)."""
    radius = operating_radius(settings, client)
    return values([(loc["location_name"], loc["location_type"],
                    f"{loc['street_address']}, {loc['city']}, {loc['state']} {loc['zip_code']}",
                    str(loc["zip_code"]), loc["city"], loc["state"], radius.get(loc["location_name"]))
                   for loc in client["client_locations"]])


def segments_values(client: dict[str, Any]) -> str:
    """The configured segments as VALUES rows (order, name, label, value basis)."""
    return values([(i, s["segment"], s["label"], s["value_basis"]) for i, s in enumerate(client_segments(client), 1)])


def distance_band_params(client: dict[str, Any]) -> dict[str, str]:
    """Candidate band edges (miles) and the coverage target from the client config, as SQL literals."""
    bands = client["atlas"]["distance_bands"]
    edges = sorted({float(e) for e in bands["edges_miles"]})
    target = float(bands["coverage_target"])
    if not edges or any(e <= 0 for e in edges) or not 0 < target <= 1:
        raise ValueError("atlas.distance_bands: edges_miles must be positive, coverage_target in (0, 1]")
    return {"band_edges": ", ".join(f"({e:g})" for e in edges), "coverage_target": f"{target:g}"}


def values(rows: list[tuple[Any, ...]]) -> str:
    """Rows as a SQL VALUES list (strings quoted, None as NULL, booleans as true/false)."""
    def lit(v: Any) -> str:
        if v is None:
            return "NULL"
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return repr(v)
        return sql_str(str(v))
    return ", ".join("(" + ", ".join(lit(v) for v in row) + ")" for row in rows)


def target_market_attributes(client: dict[str, Any], acs_year: int) -> tuple[list[tuple], list[tuple]]:
    """Who counts as a potential customer, for any segment: an entry with naics counts businesses per zip code
    (ZIP Code Business Patterns), one with acs_columns counts households (American Community Survey).
    Returns the dim_target_market_attribute rows and the (attribute_key, acs column, year) rows."""
    known = {s["segment"] for s in client_segments(client)}
    attributes, acs = [], []
    for segment, entries in client["market"]["target_market"].items():
        segment = str(segment).strip().lower()
        if segment not in known:
            raise ValueError(f"market.target_market: {segment} is not one of the segments {sorted(known)}")
        for t in entries:
            key = len(attributes) + 1
            if t.get("naics"):
                attributes.append((key, segment, t["type"], "ZIP Code Business Patterns", t["naics"], t["official_name"]))
            elif t.get("acs_columns"):
                attributes.append((key, segment, t["type"], "American Community Survey", ", ".join(t["acs_columns"]),
                                   t["official_name"]))
                acs += [(key, col, acs_year) for col in t["acs_columns"]]
            else:
                raise ValueError(f"market.target_market: {segment}: each entry needs naics or acs_columns")
    return attributes, acs


def market_params(settings: Settings, client: dict[str, Any]) -> dict[str, str]:
    """Placeholders for sql/gold/market_tables.sql and market_views.sql, from the client config and the
    reference figures."""
    market, expansion = client["market"], client["expansion"]
    comp, ref = market["competitors"], figures(settings)
    files = dict(zip(["zbp_file", "acs_file", "ec_file", "susb_file", "acs_profile_file"], ensure_market_data(settings)))
    attributes, acs = target_market_attributes(client, settings.reference["market"]["acs_income"]["year"])
    levels = market["benchmark"]["levels"]
    average = min(levels, key=lambda l: abs(l["percentile"] - 0.5))["level"]
    zbp_years = sorted(comp["zbp_years"])
    spending = [(c["bls_class"], col, c["food_at_home"], c["fruits_and_vegetables"])
                for c in ref["bls_consumer_expenditure"]["income_classes"] for col in c["acs_columns"]]
    survey = ref["food_hub_survey"]
    kinds = {"strategic": "Strategic partner", "acquisition": "Acquisition partner"}
    partner_types = [(kinds[kind], t["naics"], t["official_name"])
                     for kind in kinds for t in market.get("partners", {}).get(kind, [])]
    ideal = client["personas"]["ideal_customer"]
    if not 0 < float(ideal["top_revenue_share"]) <= 1:
        raise ValueError("personas.ideal_customer.top_revenue_share must be in (0, 1]")
    params = {
        "client_name": client["display_name"].replace("'", "''"),
        "zcta_file": str(ensure_zip_centroids(settings)).replace("'", "''"),
        **{k: str(v).replace("'", "''") for k, v in files.items()},
        "attributes_values": values(attributes), "acs_values": values(acs),
        "cities_values": values([(i, c["city"], c["center_zip"], bool(c.get("chosen")))
                                 for i, c in enumerate(expansion["cities"], 1)]),
        "city_max_miles": f"{max(float(m) for m in expansion['coverage_miles']):g}",
        "zbp_year": str(int(market["zbp_year"])), "prev_year": str(zbp_years[-2]), "first_year": str(zbp_years[0]),
        "zbp_naics": comp["zbp_naics"], "closest_naics": comp["closest_naics"],
        "competitor_types": values([(i, t["naics"], t["official_name"]) for i, t in enumerate(comp["types"], 1)]),
        "metro_geo_id": comp["metro"]["geo_id"], "metro_name": comp["metro"]["name"].replace("'", "''"),
        "state_code": comp["state"]["code"],
        "size_class_values": values([(i, c["code"], c["label"]) for i, c in enumerate(comp["size_classes"], 1)]),
        "survey_values": values([(i, f["key"], f["label"], survey["title"], f["value"])
                                 for i, f in enumerate(survey["figures"], 1)]),
        "spending_values": values(spending),
        "levels_values": values([(i, l["level"], l["percentile"]) for i, l in enumerate(levels, 1)]),
        "percentiles": ", ".join(f"{float(l['percentile']):g}" for l in levels),
        "iqr": f"{float(market['benchmark']['outlier_iqr']):g}", "average_level": average,
        "penetration_months": str(max(0, int(market["benchmark"].get("penetration_months", 12)))),
        "years": str(int(expansion["years"])), "goal": f"{float(expansion['goal_revenue']):g}",
        "ramp_years": str(max(1, int(expansion.get("ramp_years", expansion["years"])))),
        "coverage_values": values([(float(m),) for m in expansion["coverage_miles"]]),
        "rec_miles": f"{float(expansion['recommended']['miles']):g}", "rec_level": expansion["recommended"]["level"],
        "cmp_miles": f"{float(expansion['compare_at']['miles']):g}", "cmp_level": expansion["compare_at"]["level"],
        "scenario_values": values([(i, float(p)) for i, p in enumerate(market["share_scenarios_pct"], 1)]),
        # (0, NULL...) keeps the VALUES list valid when the client has no partners; the SQL drops key 0
        "partner_types_values": values([(i, *t) for i, t in enumerate(partner_types, 1)] or [(0, None, None, None)]),
        "ideal_share": f"{float(ideal['top_revenue_share']):g}",
        "ideal_purchase_type": str(ideal["purchase_type"]).replace("'", "''"),
    }
    return params


def market_names(client: dict[str, Any]) -> list[str]:
    return MARKET_TABLES + MARKET_VIEWS if client.get("market") else []


def check_reconciles(con: Any, client: dict[str, Any]) -> None:
    gold = q(schema(client, "gold"))
    silver_rows, silver_sum = con.execute(f"SELECT count(*), sum(revenue) FROM {silver_table(client)}").fetchone()
    fact_rows, fact_sum = con.execute(f"SELECT count(*), sum(amount) FROM {gold}.fact_transaction").fetchone()
    if (silver_rows, silver_sum) != (fact_rows, fact_sum):
        raise ValueError(f"gold does not reconcile to silver: silver {silver_rows} rows / {silver_sum}, "
                         f"fact {fact_rows} rows / {fact_sum}")


def export_parquet(con: Any, settings: Settings, client: dict[str, Any]) -> None:
    """Write every gold table and view to Parquet for the semantic model (Cube) and other tools."""
    out = gold_export_dir(settings, client)
    out.mkdir(parents=True, exist_ok=True)
    gold = q(schema(client, "gold"))
    for name in GOLD_TABLES + ATLAS_VIEWS + GEOGRAPHY_VIEWS + COVERAGE_VIEWS + market_names(client):
        target = str(out / f"{name}.parquet").replace("'", "''")
        con.execute(f"COPY (SELECT * FROM {gold}.{q(name)}) TO '{target}' (FORMAT parquet)")


def export_website_json(con: Any, settings: Settings, client: dict[str, Any]) -> None:
    """For the website: the Data Foundation summary (headline numbers + latest data checks) as JSON, and the
    data as received in the upload template (sample_upload.csv) to try the instant data check on."""
    gold = q(schema(client, "gold"))
    metrics = {m: int(v) for _, m, v in con.execute(
        f"SELECT metric_order, metric, value FROM {gold}.vw_data_foundation_summary ORDER BY metric_order").fetchall()}
    checks = [{"check": c, "action": a, "status": s, "rows": int(r), "description": d}
              for c, a, s, r, d, _ in con.execute(f"SELECT * FROM {gold}.vw_data_checks").fetchall()]
    out = website_export_file(settings, client)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"client_name": client["display_name"], "metrics": metrics, "checks": checks},
                              indent=1))
    if client.get("market"):  # the Home page story: its facts and the customer points for its map
        facts = {f: (t if t is not None else v) for f, v, t in
                 con.execute(f"SELECT fact, value, text FROM {gold}.vw_home_story").fetchall()}
        points = [list(r) for r in con.execute(f"SELECT * FROM {gold}.vw_home_story_points").fetchall()]
        home_story_file(settings, client).write_text(json.dumps(
            {"client_name": client["display_name"], "city": client["client_locations"][0].get("city", ""),
             "radius_miles": con.execute(f"SELECT radius_miles FROM {gold}.vw_operating_radius_setting "
                                         "ORDER BY client_location_key LIMIT 1").fetchone()[0],
             "facts": facts, "points": points}, indent=1))
    sample = str(out.parent / "sample_upload.csv").replace("'", "''")
    con.execute(f"COPY (SELECT * FROM {gold}.vw_sample_upload) TO '{sample}' (HEADER, DELIMITER ',')")


def build_client(settings: Settings, client: dict[str, Any], run_id: str) -> tuple[RunLogEntry, dict[str, int]]:
    name = client["display_name"]
    gold = q(schema(client, "gold"))
    started = now()
    with connect(settings, client) as con:
        in_tx, rows_in = False, 0
        try:
            rows_in = con.execute(f"SELECT count(*) FROM {silver_table(client)}").fetchone()[0]
            con.execute("BEGIN TRANSACTION")
            in_tx = True
            run_sql_script(con, render_sql(settings, "gold/star_schema.sql", silver_table=silver_table(client),
                                           gold=gold, client_name=name.replace("'", "''"),
                                           region=client.get("region", "").replace("'", "''"),
                                           client_locations_values=client_locations_values(settings, client),
                                           segments_values=segments_values(client)))
            check_reconciles(con, client)
            run_sql_script(con, render_sql(settings, "gold/atlas_views.sql", gold=gold,
                                           frequent_months=str(int(client["atlas"]["frequent_months"]))))
            run_sql_script(con, render_sql(settings, "gold/geography_views.sql", gold=gold,
                                           **distance_band_params(client)))
            run_sql_script(con, render_sql(settings, "gold/foundation_views.sql", gold=gold,
                                           ops=q(schema(client, "ops")), bronze_table=bronze_table(client),
                                           silver_table=silver_table(client)))
            if client.get("market"):
                params = {"gold": gold, **market_params(settings, client)}
                run_sql_script(con, render_sql(settings, "gold/market_tables.sql", **params))
                run_sql_script(con, render_sql(settings, "gold/market_views.sql", **params))
                run_sql_script(con, render_sql(settings, "gold/story_views.sql", gold=gold))
            counts = {t: con.execute(f"SELECT count(*) FROM {gold}.{q(t)}").fetchone()[0]
                      for t in GOLD_TABLES + ATLAS_VIEWS + GEOGRAPHY_VIEWS + COVERAGE_VIEWS + market_names(client)}
            entry = RunLogEntry(PIPELINE, name, "silver", client["silver"]["table"], "success", rows_in,
                                counts["fact_transaction"])
            log_run(con, client, run_id, entry, started, now())
            con.execute("COMMIT")
            in_tx = False
            export_parquet(con, settings, client)
            export_website_json(con, settings, client)
            return entry, counts
        except Exception as exc:  # noqa: BLE001
            if in_tx:
                con.execute("ROLLBACK")
            entry = RunLogEntry(PIPELINE, name, "silver", client["silver"]["table"], "failed", rows_in, 0,
                                f"{type(exc).__name__}: {exc}")
            log_run(con, client, run_id, entry, started, now())
            return entry, {}


def run(settings: Settings, only_client: str | None = None) -> tuple[str, list[tuple[RunLogEntry, dict[str, int]]]]:
    run_id = new_run_id()
    return run_id, [build_client(settings, c, run_id) for c in active_clients(settings, only_client)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client")
    args = parser.parse_args()
    run_id, results = run(load_settings(), args.client)
    print(f"gold run {run_id}")
    failed = False
    for entry, counts in results:
        print(f"  {entry.status:8} {entry.client_name}")
        for table, n in counts.items():
            print(f"    {table:22} {n:6}")
        if entry.status == "failed":
            print(f"  FAILED: {entry.error}")
            failed = True
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

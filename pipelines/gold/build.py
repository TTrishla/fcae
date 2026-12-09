"""Silver -> gold star schema for one client.

Tables: fact_transaction, dim_customer, dim_customer_segment, dim_location,
dim_product_services (category only), dim_client_location, dim_date.
Usage: python -m pipelines.gold.build [--client CLIENT_ID]
"""
from __future__ import annotations

import argparse
import json
from typing import Any

from pipelines.common.config import (Settings, active_clients, gold_export_dir, load_settings, schema,
                                     website_export_file)
from pipelines.common.warehouse import RunLogEntry, connect, log_run, new_run_id, now, q, render_sql, run_sql_script
from pipelines.silver.build import bronze_table, silver_table, sql_str

PIPELINE = "gold_build"
ATLAS_VIEWS = ["vw_current_region_arc_cd", "vw_customer_new_vs_repeat", "vw_customer_purchase_frequency",
               "vw_customer_year_revenue", "vw_seasonality"]
GEOGRAPHY_VIEWS = ["vw_customer_distance", "vw_distance_bands", "vw_customer_distance_band", "vw_customer_geography",
                   "vw_operating_radius"]
FOUNDATION_VIEWS = ["vw_data_foundation_summary", "vw_data_checks", "vw_sample_upload"]  # for the website, exported as JSON
GOLD_TABLES = ["dim_date", "dim_customer_segment", "dim_location", "dim_client_location", "dim_customer",
               "dim_product_services", "fact_transaction"]


def client_locations_values(client: dict[str, Any]) -> str:
    return ", ".join(
        "(" + ", ".join(sql_str(v) for v in (
            loc["location_name"], loc["location_type"],
            f"{loc['street_address']}, {loc['city']}, {loc['state']} {loc['zip_code']}",
            str(loc["zip_code"]), loc["city"], loc["state"])) + ")"
        for loc in client["client_locations"])


def distance_band_params(client: dict[str, Any]) -> dict[str, str]:
    """Candidate band edges (miles) and the coverage target from the client config, as SQL literals."""
    bands = client["atlas"]["distance_bands"]
    edges = sorted({float(e) for e in bands["edges_miles"]})
    target = float(bands["coverage_target"])
    if not edges or any(e <= 0 for e in edges) or not 0 < target <= 1:
        raise ValueError("atlas.distance_bands: edges_miles must be positive, coverage_target in (0, 1]")
    return {"band_edges": ", ".join(f"({e:g})" for e in edges), "coverage_target": f"{target:g}"}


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
    for name in GOLD_TABLES + ATLAS_VIEWS + GEOGRAPHY_VIEWS:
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
                                           client_locations_values=client_locations_values(client)))
            check_reconciles(con, client)
            run_sql_script(con, render_sql(settings, "gold/atlas_views.sql", gold=gold,
                                           frequent_months=str(int(client["atlas"]["frequent_months"]))))
            run_sql_script(con, render_sql(settings, "gold/geography_views.sql", gold=gold,
                                           **distance_band_params(client)))
            run_sql_script(con, render_sql(settings, "gold/foundation_views.sql", gold=gold,
                                           ops=q(schema(client, "ops")), bronze_table=bronze_table(client),
                                           silver_table=silver_table(client)))
            counts = {t: con.execute(f"SELECT count(*) FROM {gold}.{q(t)}").fetchone()[0]
                      for t in GOLD_TABLES + ATLAS_VIEWS + GEOGRAPHY_VIEWS}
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

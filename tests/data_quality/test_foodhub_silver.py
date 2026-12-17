"""Silver: quality checks applied, one table in the agreed format."""
from __future__ import annotations

import json

SILVER = "silver_fcae_foodhub.transactions"
EXPECTED_COLUMNS = [
    "client_name", "client_location", "client_address", "client_latitude", "client_longitude",
    "customer_id", "customer_name", "customer_segment", "customer_type", "address_1", "address_2", "zipcode", "city", "state",
    "analytic_address", "latitude", "longitude", "geocode_level", "invoice_number", "project_id", "line_id", "invoice_date",
    "product_service_category", "product_service_sub_category", "revenue", "quantity",
]


def silver_run_id(silver_run) -> str:
    run_id, results = silver_run
    assert [e.status for e, _ in results] == ["success"], results
    return run_id


def test_columns_are_the_agreed_list(silver_run, db) -> None:
    cols = [r[0] for r in db("SELECT column_name FROM information_schema.columns WHERE table_schema = "
                             "'silver_fcae_foodhub' AND table_name = 'transactions' ORDER BY ordinal_position")]
    assert cols == EXPECTED_COLUMNS


def test_rows_equal_bronze_minus_rejected(silver_run, db) -> None:
    run_id = silver_run_id(silver_run)
    bronze = db("SELECT count(*) FROM bronze_fcae_foodhub.transactions")[0][0]
    rejected = db("SELECT count(DISTINCT (source_file, file_row_number)) FROM ops.dq_rejected_rows "
                  "WHERE run_id = ?", [run_id])[0][0]
    assert db(f"SELECT count(*) FROM {SILVER}")[0][0] == bronze - rejected


def test_planted_duplicate_is_rejected(settings, silver_run, db) -> None:
    run_id = silver_run_id(silver_run)
    manifest = json.loads((settings.raw_root / "demo_foodhub" / "_manifest.json").read_text())
    planted = next(p for p in manifest["problems"] if p["type"] == "exact_duplicate_line")["rows"]
    got = db("SELECT file_row_number FROM ops.dq_rejected_rows WHERE run_id = ? AND check_name = "
             "'exact_duplicate_line'", [run_id])
    assert sorted(r[0] for r in got) == sorted(r["row"] for r in planted)


def test_revenue_reconciles_to_bronze(silver_run, db) -> None:
    run_id = silver_run_id(silver_run)
    bronze_total = db("SELECT sum(CAST(amount AS DECIMAL(12,2))) FROM bronze_fcae_foodhub.transactions")[0][0]
    rejected_total = db("""
        SELECT COALESCE(sum(CAST(b.amount AS DECIMAL(12,2))), 0) FROM bronze_fcae_foodhub.transactions b
        WHERE EXISTS (SELECT 1 FROM ops.dq_rejected_rows r WHERE r.run_id = ?
                      AND r.source_file = b._source_file AND r.file_row_number = b._file_row_number)""",
                        [run_id])[0][0]
    assert db(f"SELECT sum(revenue) FROM {SILVER}")[0][0] == bronze_total - rejected_total


def test_required_values_present(silver_run, db) -> None:
    required = ["client_name", "client_location", "client_address", "client_latitude", "client_longitude",
                "customer_id", "customer_name", "customer_segment", "zipcode", "city", "state", "analytic_address",
                "latitude", "longitude", "geocode_level", "invoice_number", "line_id", "invoice_date",
                "product_service_category", "product_service_sub_category", "revenue", "quantity"]
    nulls = " + ".join(f"count(*) FILTER (WHERE {c} IS NULL)" for c in required)
    assert db(f"SELECT {nulls} FROM {SILVER}")[0][0] == 0


def test_invoice_lines_unique(silver_run, db) -> None:
    assert db(f"SELECT count(*) FROM (SELECT invoice_number, line_id FROM {SILVER} "
              "GROUP BY 1, 2 HAVING count(*) > 1)")[0][0] == 0


def test_text_is_trimmed(silver_run, db) -> None:
    assert db(f"SELECT count(*) FROM {SILVER} WHERE customer_name <> trim(customer_name)")[0][0] == 0


def test_segments_and_geocoding(silver_run, db) -> None:
    assert {r[0] for r in db(f"SELECT DISTINCT customer_segment FROM {SILVER}")} == {"b2b", "b2c"}
    assert {r[0] for r in db(f"SELECT DISTINCT geocode_level FROM {SILVER}")} == {"zip"}
    b2b = db(f"SELECT count(*) FROM {SILVER} WHERE customer_segment = 'b2b'")[0][0]
    invoicing = db("SELECT count(*) FROM bronze_fcae_foodhub.transactions WHERE _source_system = 'invoicing'")[0][0]
    assert b2b == invoicing
    types = {r[0]: r[1] for r in db(f"SELECT customer_segment, list(DISTINCT customer_type ORDER BY customer_type) "
                                      f"FROM {SILVER} GROUP BY 1")}
    assert types == {"b2b": ["food bank", "grocer", "restaurant", "school"], "b2c": ["household"]}


def test_refunds_are_negative(silver_run, db) -> None:
    assert db(f"SELECT count(*) FROM {SILVER} WHERE revenue < 0")[0][0] > 0
    assert db(f"SELECT count(*) FROM {SILVER} WHERE revenue < 0 AND quantity > 0")[0][0] == 0


def test_every_check_logged(silver_run, db) -> None:
    from pipelines.silver.build import CHECKS, PROFILE_CHECKS
    run_id = silver_run_id(silver_run)
    logged = {r[0] for r in db("SELECT check_name FROM ops.dq_results WHERE run_id = ?", [run_id])}
    assert logged == {c.name for c in CHECKS} | set(PROFILE_CHECKS)


def test_profile_checks_pass_for_foodhub(silver_run, db) -> None:
    """Three years of data, every segment configured, customer basis fits: no soft warning."""
    from pipelines.silver.build import PROFILE_CHECKS
    run_id = silver_run_id(silver_run)
    rows = dict(db("SELECT check_name, status FROM ops.dq_results WHERE run_id = ? AND check_name IN "
                   f"({', '.join('?' * len(PROFILE_CHECKS))})", [run_id, *PROFILE_CHECKS]))
    assert rows == {name: "pass" for name in PROFILE_CHECKS}

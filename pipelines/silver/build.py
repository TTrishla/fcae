"""Bronze -> silver for one client: data quality checks, then one clean table.

Checks with action 'reject' keep the row out of silver and list it in
ops.dq_rejected_rows. 'warn' checks only count rows. 'fix' checks count rows
that silver corrects (e.g. trimmed spaces). Every check writes ops.dq_results.

Usage: python -m pipelines.silver.build [--client CLIENT_ID]
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import Any

import duckdb

from pipelines.common.config import Settings, active_clients, client_segments, load_settings, schema
from pipelines.common.warehouse import (
    RunLogEntry, connect, log_run, new_run_id, now, q, render_sql, run_sql_script,
)
from pipelines.reference.zip_centroids import ensure_zip_centroids

PIPELINE = "silver_build"


@dataclass(frozen=True)
class Check:
    name: str
    action: str        # reject | warn | fix
    predicate: str     # SQL over the `staged` view: TRUE = row has the problem
    description: str


CHECKS: list[Check] = [
    Check("required_fields_present", "reject",
          "COALESCE(invoice_id, '') = '' OR COALESCE(line_id_text, '') = '' OR COALESCE(invoice_date_text, '') = '' "
          "OR COALESCE(customer_id, '') = '' OR COALESCE(amount_text, '') = '' OR COALESCE(quantity_text, '') = ''",
          "invoice, line, date, customer, amount and quantity are all present"),
    Check("valid_types", "reject",
          "(COALESCE(invoice_date_text, '') <> '' AND invoice_date IS NULL) "
          "OR (COALESCE(line_id_text, '') <> '' AND line_id IS NULL) "
          "OR (COALESCE(amount_text, '') <> '' AND revenue IS NULL) "
          "OR (COALESCE(quantity_text, '') <> '' AND quantity IS NULL)",
          "date, line, amount and quantity parse as date / integer / decimal"),
    Check("customer_matched", "reject", "customer_name IS NULL",
          "line's customer_id exists in the customer file"),
    Check("product_matched", "reject", "product_service_category IS NULL",
          "line's product_id exists in the product file"),
    Check("client_location_known", "reject",
          "client_location_id NOT IN (SELECT client_location_id FROM client_locations)",
          "line's client location is in the client config"),
    Check("segment_assigned", "reject", "COALESCE(customer_segment, '') = ''",
          "line has a customer segment (from its channel or the segment column)"),
    Check("exact_duplicate_line", "reject", "dup_rank > 1",
          "identical raw line already seen (re-export); first copy kept"),
    Check("refund_sign_consistent", "warn",
          "(original_invoice_id IS NOT NULL) <> (revenue < 0)",
          "refund lines (with original invoice) are negative, other lines are not"),
    Check("refund_links_to_invoice", "warn",
          "original_invoice_id IS NOT NULL AND original_invoice_id NOT IN (SELECT invoice_id FROM staged)",
          "refund points to an invoice that exists"),
    Check("zip_is_5_digits", "warn", "NOT regexp_matches(COALESCE(zipcode, ''), '^[0-9]{5}$')",
          "customer zip code is 5 digits"),
    Check("zip_has_center_point", "warn",
          "zipcode NOT IN (SELECT zipcode FROM zip_centroids)",
          "zip code found in the Census Gazetteer (latitude/longitude available)"),
    Check("street_address_present", "warn", "COALESCE(street, '') = ''",
          "customer has a street address (otherwise zip-level only)"),
    Check("billing_address_used", "warn", "address_source = 'billing'",
          "delivery address missing, billing address used"),
    Check("whitespace_trimmed", "fix", "COALESCE(had_whitespace, FALSE)",
          "leading/trailing spaces removed"),
]


def sql_str(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def channel_case(client: dict[str, Any]) -> str:
    """Each line's customer_segment (lower case): from a column in the data when silver.customer_segment_column
    is set (values renamed with customer_segment_values), else from the transaction source's channel."""
    cfg = client["silver"]
    column = cfg.get("customer_segment_column")
    if column:
        raw = f"lower(trim(b.{q(column)}))"
        renames = {str(k).strip().lower(): str(v).strip().lower()
                   for k, v in (cfg.get("customer_segment_values") or {}).items()}
        whens = " ".join(f"WHEN {raw} = {sql_str(k)} THEN {sql_str(v)}" for k, v in renames.items())
        return f"CASE {whens} ELSE NULLIF({raw}, '') END" if whens else f"NULLIF({raw}, '')"
    mapping = cfg["customer_segment_by_channel"]
    whens = " ".join(f"WHEN b._source_system = {sql_str(s['source_system'])} "
                     f"THEN {sql_str(str(mapping[s['channel']]).strip().lower())}"
                     for s in client["sources"] if s.get("channel"))
    return f"CASE {whens} END"


def project_id_expr(client: dict[str, Any]) -> str:
    """The project a line belongs to (several instalment invoices can share one), or NULL when the client has none."""
    column = client["silver"].get("project_id_column")
    return f"NULLIF(trim(b.{q(column)}), '')" if column else "CAST(NULL AS VARCHAR)"


def customer_type_expr(client: dict[str, Any]) -> str:
    """The client's own customer type as received (trimmed, lower case), or NULL when the client has none."""
    column = client["silver"].get("customer_type_column")
    return f"NULLIF(lower(trim(b.{q(column)})), '')" if column else "CAST(NULL AS VARCHAR)"


def client_locations_values(client: dict[str, Any]) -> str:
    rows = []
    for loc in client["client_locations"]:
        address = f"{loc['street_address']}, {loc['city']}, {loc['state']} {loc['zip_code']}"
        rows.append("(" + ", ".join(sql_str(v) for v in (loc["client_location_id"], loc["location_name"],
                                                          loc["location_type"], address, str(loc["zip_code"]))) + ")")
    return ", ".join(rows)


def silver_table(client: dict[str, Any]) -> str:
    return f"{q(schema(client, 'silver'))}.{q(client['silver']['table'])}"


def bronze_table(client: dict[str, Any]) -> str:
    return f"{q(schema(client, 'bronze'))}.{q(client['bronze']['table'])}"


def run_checks(con: duckdb.DuckDBPyConnection, client: dict[str, Any], run_id: str) -> list[tuple[str, str, int]]:
    ops, name = q(schema(client, "ops")), client["display_name"]
    results = []
    for check in CHECKS:
        rows = con.execute(f"SELECT count(*) FROM staged WHERE {check.predicate}").fetchone()[0]
        if check.action == "reject" and rows:
            con.execute(f"""
                INSERT INTO {ops}.dq_rejected_rows
                SELECT ?, ?, ?, source_file, file_row_number, invoice_id, line_id_text
                FROM staged WHERE {check.predicate}""", [run_id, name, check.name])
        status = "pass" if rows == 0 else ("rejected" if check.action == "reject" else
                                           "fixed" if check.action == "fix" else "warning")
        con.execute(f"INSERT INTO {ops}.dq_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [run_id, name, check.name, check.action, rows, status, check.description, now()])
        results.append((check.name, status, rows))
    return results


# Soft checks on the whole silver table (warn only; nothing is removed). docs/build/step-03-segments-arc-penetration.md
PROFILE_CHECKS = {
    "data_history": "the data covers at least 12 months (the analysis is annual: last 12 months)",
    "segment_in_config": "every segment in the data is listed in the client config's segments",
    "value_basis_fit": "each segment's value basis (customer, transaction, project) suits how its customers buy",
}
SINGLE_PURCHASE_LIMIT = 1.2   # purchases per customer a year below this on the customer basis: IDs may not be reused
REPEAT_PURCHASE_LIMIT = 2.0   # at or above this on the transaction basis: customers are identifiable, use customer


def months_of_data(con: duckdb.DuckDBPyConnection, table: str) -> int:
    """Months the data covers: first to last invoice date (inclusive) / 30.44, rounded (as gold vw_data_coverage)."""
    days = con.execute(f"SELECT CAST(max(invoice_date) AS DATE) - CAST(min(invoice_date) AS DATE) + 1 "
                       f"FROM {table}").fetchone()[0]
    return round((days or 0) / 30.44)


def basis_findings(con: duckdb.DuckDBPyConnection, client: dict[str, Any], table: str) -> tuple[int, list[str]]:
    """Lines affected and one message per segment whose value basis may not fit (last 12 months of data)."""
    stats = {seg: (lines, purchases, no_project) for seg, lines, purchases, no_project in con.execute(f"""
        SELECT customer_segment, count(*),
               count(DISTINCT invoice_number) FILTER (WHERE revenue > 0)
                   / nullif(count(DISTINCT customer_id) FILTER (WHERE revenue > 0), 0),
               count(*) FILTER (WHERE COALESCE(project_id, '') = '')
        FROM {table}
        WHERE CAST(invoice_date AS DATE) > (SELECT CAST(max(invoice_date) AS DATE) FROM {table}) - 365
        GROUP BY 1""").fetchall()}
    rows, messages = 0, []
    for seg in client_segments(client):
        name, basis = seg["segment"], seg["value_basis"]
        if name not in stats:
            continue
        lines, purchases, no_project = stats[name]
        if basis == "customer" and purchases is not None and purchases < SINGLE_PURCHASE_LIMIT:
            rows += lines
            messages.append(f"{name}: customers bought {purchases:.1f} times a year on average; if customer IDs "
                            "are not reused (walk-in sales), consider the transaction basis")
        elif basis == "transaction" and purchases is not None and purchases >= REPEAT_PURCHASE_LIMIT:
            rows += lines
            messages.append(f"{name}: customers are identifiable and bought {purchases:.1f} times a year on "
                            "average; the customer basis fits")
        elif basis == "project" and no_project:
            rows += no_project
            messages.append(f"{name}: {no_project} lines have no project ID (each counts its invoice as the project)")
    return rows, messages


def run_profile_checks(con: duckdb.DuckDBPyConnection, client: dict[str, Any], run_id: str) -> list[tuple[str, str, int]]:
    """The PROFILE_CHECKS, written to ops.dq_results like the line checks (rows = lines the finding concerns)."""
    ops, name, table = q(schema(client, "ops")), client["display_name"], silver_table(client)
    total = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    months = months_of_data(con, table)
    configured = [s["segment"] for s in client_segments(client)]
    unlisted = con.execute(f"SELECT customer_segment, count(*) FROM {table} "
                           f"WHERE customer_segment NOT IN (SELECT unnest(?)) GROUP BY 1 ORDER BY 1",
                           [configured]).fetchall()
    basis_rows, basis_messages = basis_findings(con, client, table)
    findings = {
        "data_history": (total if months < 12 else 0,
                         f"the data covers {months} months: not enough for an annual analysis" if months < 12
                         else f"the data covers {months} months"),
        "segment_in_config": (sum(n for _, n in unlisted),
                              "segments not in the config: " + ", ".join(s for s, _ in unlisted) if unlisted
                              else PROFILE_CHECKS["segment_in_config"]),
        "value_basis_fit": (basis_rows, "; ".join(basis_messages) or PROFILE_CHECKS["value_basis_fit"]),
    }
    results = []
    for check, (rows, description) in findings.items():
        status = "pass" if rows == 0 else "warning"
        con.execute(f"INSERT INTO {ops}.dq_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [run_id, name, check, "warn", rows, status, description, now()])
        results.append((check, status, rows))
    return results


def assert_unique_lines(con: duckdb.DuckDBPyConnection, client: dict[str, Any]) -> None:
    dupes = con.execute(f"SELECT count(*) FROM (SELECT invoice_number, line_id FROM {silver_table(client)} "
                        "GROUP BY 1, 2 HAVING count(*) > 1)").fetchone()[0]
    if dupes:
        raise ValueError(f"{dupes} invoice lines appear more than once in silver")


def build_client(settings: Settings, client: dict[str, Any], run_id: str) -> tuple[RunLogEntry, list]:
    zcta = ensure_zip_centroids(settings)
    name = client["display_name"]
    started = now()
    with connect(settings, client) as con:
        rows_in, in_tx = 0, False
        try:
            rows_in = con.execute(f"SELECT count(*) FROM {bronze_table(client)}").fetchone()[0]
            run_sql_script(con, render_sql(settings, "silver/staged.sql", bronze_table=bronze_table(client),
                                           channel_case=channel_case(client), zcta_file=str(zcta),
                                           customer_type=customer_type_expr(client),
                                           project_id=project_id_expr(client),
                                           client_locations_values=client_locations_values(client)))
            con.execute("BEGIN TRANSACTION")
            in_tx = True
            checks = run_checks(con, client, run_id)
            run_sql_script(con, render_sql(settings, "silver/transactions.sql", silver_table=silver_table(client),
                                           ops=q(schema(client, "ops")), run_id=run_id,
                                           client_name=name.replace("'", "''")))
            assert_unique_lines(con, client)
            checks += run_profile_checks(con, client, run_id)
            rows_out = con.execute(f"SELECT count(*) FROM {silver_table(client)}").fetchone()[0]
            entry = RunLogEntry(PIPELINE, name, "bronze", client["bronze"]["table"], "success", rows_in, rows_out)
            log_run(con, client, run_id, entry, started, now())
            con.execute("COMMIT")
            return entry, checks
        except Exception as exc:  # noqa: BLE001
            if in_tx:
                con.execute("ROLLBACK")
            entry = RunLogEntry(PIPELINE, name, "bronze", client["bronze"]["table"], "failed", rows_in, 0,
                                f"{type(exc).__name__}: {exc}")
            log_run(con, client, run_id, entry, started, now())
            return entry, []


def run(settings: Settings, only_client: str | None = None) -> tuple[str, list[tuple[RunLogEntry, list]]]:
    run_id = new_run_id()
    return run_id, [build_client(settings, c, run_id) for c in active_clients(settings, only_client)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client")
    args = parser.parse_args()
    run_id, results = run(load_settings(), args.client)
    print(f"silver run {run_id}")
    failed = False
    for entry, checks in results:
        print(f"  {entry.status:8} {entry.client_name}: bronze rows={entry.rows_in}  silver rows={entry.rows_loaded}")
        for name, status, rows in checks:
            print(f"    {status:9} {name:26} rows={rows}")
        if entry.status == "failed":
            print(f"  FAILED: {entry.error}")
            failed = True
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

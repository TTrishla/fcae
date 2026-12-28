"""Bronze -> silver: check every line, then write the clean ones to one table in the agreed format.

The rules are in pipelines/silver/rules.py; sql/silver/lines.sql applies them all in one pass and
sql/silver/transactions.sql records the results and builds the table. Three softer checks then look at the table as a
whole (history, segments, value basis). Every outcome is in ops.dq_results.

Usage: python -m pipelines.silver.build [--client CLIENT_ID]
"""
from __future__ import annotations

from typing import Any

import duckdb

from pipelines.common.config import Settings, active_clients, client_segments, load_settings, schema
from pipelines.common.warehouse import (StepResult, connect, exit_if_failed, layer_table, logged_step, new_run_id, now,
                                        q, requested_client, run_sql_file)
from pipelines.reference.zip_centroids import ensure_zip_centroids
from pipelines.silver.rules import CHECKS, problems_sql, rules_values

CheckResult = tuple[str, str, int]   # name, status, lines


def sql_str(text: str) -> str:
    """A quoted SQL text value."""
    return f"""'{text.replace("'", "''")}'"""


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
    """The client's own locations as VALUES rows (id, name, type, full address, zip code)."""
    return ", ".join(
        "({})".format(", ".join(map(sql_str, (
            place["client_location_id"], place["location_name"], place["location_type"],
            "{street_address}, {city}, {state} {zip_code}".format_map(place), str(place["zip_code"])))))
        for place in client["client_locations"])


def silver_table(client: dict[str, Any]) -> str:
    return layer_table(client, "silver")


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


def line_results(con: duckdb.DuckDBPyConnection, client: dict[str, Any], run_id: str) -> list[CheckResult]:
    found = {name: (name, status, rows) for name, status, rows in con.execute(
        f"SELECT check_name, status, rows_affected FROM {q(schema(client, 'ops'))}.dq_results WHERE run_id = ?",
        [run_id]).fetchall()}
    return [found[rule.name] for rule in CHECKS]


def refuse_repeated_lines(con: duckdb.DuckDBPyConnection, client: dict[str, Any]) -> None:
    """An invoice line that is in silver twice (same number, different content) would count its revenue twice."""
    lines, different = con.execute(
        f"SELECT count(*), count(DISTINCT (invoice_number, line_id)) FROM {silver_table(client)}").fetchone()
    if lines != different:
        raise ValueError(f"{lines - different} invoice lines appear more than once in silver")


def build_client(settings: Settings, client: dict[str, Any], run_id: str) -> tuple[StepResult, list[CheckResult]]:
    centers = ensure_zip_centroids(settings)
    bronze, silver = layer_table(client, "bronze"), silver_table(client)
    results: list[CheckResult] = []
    with connect(settings, client) as con, logged_step(con, client, run_id, StepResult(
            "silver_build", client["display_name"], "bronze", client["bronze"]["table"])) as step:
        step.rows_in = con.execute(f"SELECT count(*) FROM {bronze}").fetchone()[0]
        run_sql_file(con, settings, "silver/lines.sql", bronze_table=bronze, segment=channel_case(client),
                     customer_type=customer_type_expr(client), project_id=project_id_expr(client),
                     zcta_file=str(centers).replace("'", "''"), problems=problems_sql(),
                     client_locations_values=client_locations_values(client))
        run_sql_file(con, settings, "silver/transactions.sql", silver_table=silver, ops=q(schema(client, "ops")),
                     run_id=run_id, client_name=client["display_name"].replace("'", "''"),
                     rules_values=rules_values())
        refuse_repeated_lines(con, client)
        results = line_results(con, client, run_id) + run_profile_checks(con, client, run_id)
        step.rows_loaded = con.execute(f"SELECT count(*) FROM {silver}").fetchone()[0]
    return step, results if step.status == "success" else []


def run(settings: Settings, only_client: str | None = None) -> tuple[str, list[tuple[StepResult, list[CheckResult]]]]:
    run_id = new_run_id()
    return run_id, [build_client(settings, client, run_id) for client in active_clients(settings, only_client)]


def main() -> None:
    run_id, built = run(load_settings(), requested_client(__doc__))
    print(f"silver run {run_id}")
    for step, results in built:
        print(f"  {step.status:8} {step.client_name}: {step.rows_loaded} of {step.rows_in} lines kept")
        for name, status, lines in results:
            print(f"    {status:9} {name:26} {lines:5} lines")
    exit_if_failed(step for step, _ in built)


if __name__ == "__main__":
    main()

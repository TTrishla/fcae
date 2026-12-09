"""Instant data check for a file a visitor uploads on the website ("Check your data").

Reads one CSV in the upload template (config/pipeline.yaml: upload_check), runs the checks in DuckDB
and returns a summary for the page. Nothing is stored: the file is read from a temporary path and the
in-memory database is closed when the check ends.

Usage: python -m pipelines.check.upload FILE.csv
"""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from pipelines.common.config import Settings, load_settings
from pipelines.reference.zip_centroids import zip_centroid_file

AMOUNT = "TRY_CAST(replace(replace(trim({c}), '$', ''), ',', '') AS DECIMAL(14, 2))"


@dataclass(frozen=True)
class Check:
    name: str
    label: str
    severity: str        # blocker: the data can't be used as it is; warning: usable, worth fixing; fixed: we fix it
    predicate: str       # SQL condition that marks a failing line
    needs: tuple[str, ...] = ()  # columns the check needs (skipped if the file doesn't have them)


def blank(col: str) -> str:
    return f"({col} IS NULL OR trim({col}) = '')"


def checks(required: list[str], columns: list[str], customer_types: list[str]) -> list[Check]:
    types = ", ".join(f"'{t}'" for t in customer_types)
    trimmed = " OR ".join(f"{c} <> trim({c})" for c in columns)
    return [
        Check("required_fields", "Required fields filled in", "blocker", " OR ".join(blank(c) for c in required)),
        Check("valid_date", "Invoice dates readable (YYYY-MM-DD)", "blocker",
              "NOT " + blank("invoice_date") + " AND TRY_CAST(trim(invoice_date) AS DATE) IS NULL"),
        Check("valid_amount", "Revenue is a number", "blocker",
              "NOT " + blank("revenue") + " AND " + AMOUNT.format(c="revenue") + " IS NULL"),
        Check("valid_quantity", "Quantity is a number", "blocker",
              "NOT " + blank("quantity") + " AND TRY_CAST(trim(quantity) AS DOUBLE) IS NULL"),
        Check("exact_duplicate", "No exact duplicate lines", "fixed", "_copy > 1"),
        Check("repeated_line_id", "Invoice number + line id is unique", "warning",
              "_copy = 1 AND _id_variants > 1"),
        Check("zip_5_digits", "Zip codes have 5 digits", "warning",
              "NOT " + blank("zipcode") + " AND NOT regexp_full_match(trim(zipcode), '[0-9]{5}')"),
        Check("zip_on_map", "Zip codes found on the map", "warning",
              "regexp_full_match(trim(zipcode), '[0-9]{5}') AND trim(zipcode) NOT IN (SELECT zipcode FROM zips)"),
        Check("street_address", "Customers have a street address", "warning", blank("address_1"), ("address_1",)),
        Check("customer_type", f"Customer type is {' or '.join(customer_types)}", "warning",
              f"NOT {blank('customer_type')} AND lower(trim(customer_type)) NOT IN ({types})", ("customer_type",)),
        Check("extra_spaces", "No extra spaces around values", "fixed", trimmed or "FALSE"),
    ]


def lines_sql(columns: list[str]) -> str:
    """Table `lines` from `up`: _copy is 1 for the first of identical lines; _id_variants counts the different
    lines that share an invoice number + line id."""
    return f"""CREATE TABLE lines AS
               WITH copies AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY {", ".join(columns)}) AS _copy FROM up)
               SELECT *, count(*) FILTER (WHERE _copy = 1)
                             OVER (PARTITION BY invoice_number, line_id) AS _id_variants
               FROM copies"""


SUMMARY_SQL = f"""SELECT count(*), count(DISTINCT trim(customer_id)),
                         min(TRY_CAST(trim(invoice_date) AS DATE)), max(TRY_CAST(trim(invoice_date) AS DATE)),
                         sum({AMOUNT.format(c='revenue')}),
                         count(*) FILTER (WHERE {AMOUNT.format(c='revenue')} < 0)
                  FROM lines"""
CATEGORIES_SQL = "SELECT count(DISTINCT trim(product_category)) FROM lines WHERE NOT " + blank("product_category")


def browser_plan(settings: Settings | None = None) -> dict[str, Any]:
    """The same check for the public (static) website, run in the visitor's browser with DuckDB-WASM.

    The browser maps the file's columns with the same rule as clean_name, creates `up` with every template
    column (a column the file lacks is NULL, so it never fails a check) and `zips`, then runs these
    statements. A check whose `needs` are not in the file is skipped, as in check_file."""
    settings = settings or load_settings()
    cfg = settings.upload_check
    required, optional = list(cfg["required_columns"]), list(cfg["optional_columns"])
    columns = required + optional
    return {"max_megabytes": cfg["max_megabytes"], "required": required, "optional": optional,
            "lines_sql": lines_sql(columns), "summary_sql": SUMMARY_SQL, "categories_sql": CATEGORIES_SQL,
            "checks": [{"check": c.name, "label": c.label, "severity": c.severity,
                        "sql": f"SELECT count(*) FROM lines WHERE {c.predicate}", "needs": list(c.needs)}
                       for c in checks(required, columns, cfg["customer_types"])]}


def clean_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def check_file(path: Path, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or load_settings()
    cfg = settings.upload_check
    required, optional = list(cfg["required_columns"]), list(cfg["optional_columns"])
    con = duckdb.connect()
    try:
        try:
            con.execute("CREATE TABLE raw AS SELECT * FROM read_csv(?, all_varchar = true, header = true, "
                        "sample_size = -1)", [str(path)])
        except duckdb.Error as exc:
            return {"status": "unreadable", "message": f"The file could not be read as CSV: {str(exc)[:200]}"}
        original = [r[0] for r in con.execute("DESCRIBE raw").fetchall()]
        names = {clean_name(c): c for c in original}
        missing = [c for c in required if c not in names]
        if missing:
            return {"status": "missing_columns", "missing": missing, "found": sorted(names),
                    "message": "Some required columns are missing."}
        present = [c for c in required + optional if c in names]
        select = ", ".join(f'"{names[c]}" AS {c}' for c in present)
        con.execute(f"CREATE TABLE up AS SELECT {select} FROM raw")
        con.execute("CREATE TABLE zips AS SELECT trim(GEOID) AS zipcode FROM read_csv(?, delim = '\t', "
                    "header = true, all_varchar = true)", [str(zip_centroid_file(settings))])
        con.execute(lines_sql(present))
        results = []
        for c in checks(required, present, cfg["customer_types"]):
            if not all(n in present for n in c.needs):
                continue
            rows = con.execute(f"SELECT count(*) FROM lines WHERE {c.predicate}").fetchone()[0]
            results.append({"check": c.name, "label": c.label, "severity": c.severity, "rows": int(rows),
                            "status": "pass" if rows == 0 else c.severity})
        summary = con.execute(SUMMARY_SQL).fetchone()
        categories = con.execute(CATEGORIES_SQL).fetchone()[0] if "product_category" in present else None
        blockers = sum(r["rows"] for r in results if r["severity"] == "blocker")
        return {
            "status": "ready" if blockers == 0 else "needs_work",
            "summary": {"lines": int(summary[0]), "customers": int(summary[1]),
                        "first_date": str(summary[2]) if summary[2] else None,
                        "last_date": str(summary[3]) if summary[3] else None,
                        "revenue": float(summary[4] or 0), "refund_lines": int(summary[5]),
                        "categories": categories},
            "checks": results,
            "optional_missing": [c for c in optional if c not in present],
        }
    finally:
        con.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    print(json.dumps(check_file(parser.parse_args().file), indent=1))


if __name__ == "__main__":
    main()

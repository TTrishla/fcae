"""Bronze: one combined table, raw text exactly as received, full tracking."""
from __future__ import annotations

import csv
import random
from pathlib import Path

from pipelines.bronze import loader
from tests.conftest import raw_file

BRONZE = "bronze_fcae_foodhub.transactions"


def csv_records(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    return rows[0], rows[1:]


def test_only_active_clients_load(bronze_run) -> None:
    _, results = bronze_run
    assert {r.client_name for r in results} == {"Lakeshore Harvest Food Hub"}  # demo_spa is parked
    assert [r.status for r in results] == ["success", "success"]


def test_bronze_count_equals_raw_transaction_lines(settings, foodhub, bronze_run, db) -> None:
    for source in foodhub["bronze"]["transaction_sources"]:
        _, rows = csv_records(raw_file(settings, foodhub, source))
        got = db(f"SELECT count(*) FROM {BRONZE} WHERE _source_system = ?", [source])[0][0]
        assert got == len(rows), source


def test_business_columns_are_text(bronze_run, db) -> None:
    types = db("SELECT column_name, data_type FROM information_schema.columns "
               "WHERE table_schema = 'bronze_fcae_foodhub' AND table_name = 'transactions'")
    business = {t for c, t in types if not c.startswith("_")}
    assert business == {"VARCHAR"}


def test_metadata_filled(bronze_run, db) -> None:
    nulls = " + ".join(f"count(*) FILTER (WHERE {c} IS NULL)" for c in loader.META_COLUMNS)
    assert db(f"SELECT {nulls} FROM {BRONZE}")[0][0] == 0


def test_values_match_raw_exactly(settings, foodhub, bronze_run, db) -> None:
    """Transaction, customer and product values in bronze equal the raw text."""
    _, cust_rows = csv_records(raw_file(settings, foodhub, "customers"))
    cust_header, _ = csv_records(raw_file(settings, foodhub, "customers"))
    prod_header, prod_rows = csv_records(raw_file(settings, foodhub, "products"))
    customers = {r[0]: dict(zip(cust_header, r)) for r in cust_rows}
    products = {r[0]: dict(zip(prod_header, r)) for r in prod_rows}
    rng = random.Random(7)
    for source in foodhub["bronze"]["transaction_sources"]:
        header, rows = csv_records(raw_file(settings, foodhub, source))
        for n in rng.sample(range(1, len(rows) + 1), 40):
            raw = dict(zip(header, rows[n - 1]))
            cols = header + ["customer_name", "delivery_zip", "category", "sub_category"]
            got = db(f"SELECT {', '.join(cols)} FROM {BRONZE} WHERE _source_system = ? AND _file_row_number = ?",
                     [source, n])
            assert len(got) == 1
            row = dict(zip(cols, got[0]))
            assert [row[c] for c in header] == [raw[c] for c in header]
            assert row["customer_name"] == customers[raw["customer_id"]]["customer_name"]
            assert row["delivery_zip"] == customers[raw["customer_id"]]["delivery_zip"]
            assert row["category"] == products[raw["product_id"]]["category"]
            assert row["sub_category"] == products[raw["product_id"]]["sub_category"]


def test_nothing_trimmed_in_bronze(bronze_run, db) -> None:
    assert db(f"SELECT count(*) FROM {BRONZE} WHERE customer_name LIKE '% '")[0][0] > 0


def test_rerun_adds_no_rows_and_logs_skips(settings, silver_run, db) -> None:
    before = db(f"SELECT count(*) FROM {BRONZE}")[0][0]
    run_id, results = loader.run(settings)
    assert results and all(r.status == "skipped" for r in results)
    assert db(f"SELECT count(*) FROM {BRONZE}")[0][0] == before
    assert db("SELECT status, count(*) FROM ops.run_log WHERE run_id = ? GROUP BY 1", [run_id]) == \
        [("skipped", len(results))]

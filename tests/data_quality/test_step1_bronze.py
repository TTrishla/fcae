"""Step 1: bronze layer loads raw exactly as received, with full tracking."""
from __future__ import annotations

import csv
import random
from pathlib import Path

import duckdb
from openpyxl import load_workbook

from pipelines.bronze import loader
from tests.conftest import raw_file


def raw_records(path: Path) -> list[list[str | None]]:
    """Independent reader for the test, not the loader's own."""
    if path.suffix == ".csv":
        with path.open(newline="", encoding="utf-8") as fh:
            return list(csv.reader(fh))[1:]
    wb = load_workbook(path, read_only=True, data_only=True)
    rows = [[loader.cell_text(v) for v in r] for r in wb.worksheets[0].iter_rows(values_only=True)][1:]
    wb.close()
    return rows


def query(settings, sql: str, params: list | None = None) -> list[tuple]:
    con = duckdb.connect(str(settings.warehouse), read_only=True)
    try:
        return con.execute(sql, params or []).fetchall()
    finally:
        con.close()


def bronze_table(client_id: str, source: str) -> str:
    return f'bronze."{client_id}__{source}"'


def all_sources(clients):
    for client_id, client in clients.items():
        for source in client["sources"]:
            yield client_id, client, source["source_system"]


def test_first_load_succeeds(first_load, clients) -> None:
    _, results = first_load
    expected = sum(len(c["sources"]) for c in clients.values())
    assert len(results) == expected
    assert all(r.status == "success" for r in results), [r for r in results if r.status != "success"]


def test_bronze_count_equals_raw_count(settings, clients, first_load) -> None:
    for client_id, client, source in all_sources(clients):
        path = raw_file(settings, client, source)
        n_raw = len(raw_records(path))
        n_bronze = query(settings, f"SELECT count(*) FROM {bronze_table(client_id, source)}")[0][0]
        assert n_bronze == n_raw, (client_id, source)


def test_business_columns_are_text(settings, clients, first_load) -> None:
    for client_id, _, source in all_sources(clients):
        types = query(settings, "SELECT column_name, data_type FROM information_schema.columns "
                                "WHERE table_schema = 'bronze' AND table_name = ?", [f"{client_id}__{source}"])
        business = [t for c, t in types if not c.startswith("_")]
        assert business and set(business) == {"VARCHAR"}, (client_id, source, types)


def test_metadata_filled(settings, clients, first_load) -> None:
    for client_id, _, source in all_sources(clients):
        nulls = " + ".join(f"count(*) FILTER (WHERE {c} IS NULL)" for c in loader.META_COLUMNS)
        assert query(settings, f"SELECT {nulls} FROM {bronze_table(client_id, source)}")[0][0] == 0
        wrong = query(settings, f"SELECT count(*) FROM {bronze_table(client_id, source)} "
                                "WHERE _client_id <> ? OR _source_system <> ?", [client_id, source])[0][0]
        assert wrong == 0


def test_bronze_matches_raw_text_exactly(settings, clients, first_load) -> None:
    rng = random.Random(7)
    for client_id, client, source in all_sources(clients):
        path = raw_file(settings, client, source)
        records = raw_records(path)
        con = duckdb.connect(str(settings.warehouse), read_only=True)
        cols = [r[0] for r in con.execute(f"DESCRIBE {bronze_table(client_id, source)}").fetchall()
                if not r[0].startswith("_")]
        select = ", ".join(f'"{c}"' for c in cols)
        for n in rng.sample(range(1, len(records) + 1), min(50, len(records))):
            got = con.execute(f"SELECT {select} FROM {bronze_table(client_id, source)} WHERE _file_row_number = ?",
                              [n]).fetchall()
            assert len(got) == 1
            assert list(got[0]) == records[n - 1], (client_id, source, n)
        con.close()


def test_whitespace_and_symbols_preserved(settings, first_load) -> None:
    """Spot check that nothing was trimmed or cast on the messy client."""
    leading = query(settings, f"SELECT count(*) FROM {bronze_table('demo_spa', 'pos_new')} "
                              "WHERE customer_full_name LIKE ' %'")[0][0]
    dollars = query(settings, f"SELECT count(*) FROM {bronze_table('demo_spa', 'pos_old')} "
                              "WHERE \"Total\" LIKE '$%'")[0][0]
    assert leading > 0 and dollars > 0


def test_rerun_adds_no_rows_and_logs_skips(settings, clients, first_load) -> None:
    before = {(c, s): query(settings, f"SELECT count(*) FROM {bronze_table(c, s)}")[0][0]
              for c, _, s in all_sources(clients)}
    run_id, results = loader.run(settings)
    assert results and all(r.status == "skipped" for r in results)
    after = {(c, s): query(settings, f"SELECT count(*) FROM {bronze_table(c, s)}")[0][0]
             for c, _, s in all_sources(clients)}
    assert before == after
    logged = query(settings, "SELECT status, count(*) FROM ops.run_log WHERE run_id = ? GROUP BY 1", [run_id])
    assert logged == [("skipped", len(before))]


def test_run_log_records_every_load(settings, clients, first_load) -> None:
    run_id, _ = first_load
    rows = query(settings, "SELECT client_id, source_system, status, rows_in, rows_loaded, started_at, ended_at "
                           "FROM ops.run_log WHERE run_id = ?", [run_id])
    assert {(r[0], r[1]) for r in rows} == {(c, s) for c, _, s in all_sources(clients)}
    for r in rows:
        assert r[2] == "success" and r[3] == r[4] > 0 and r[5] <= r[6]


def test_changed_columns_fail_and_are_logged(settings, clients, first_load, tmp_path) -> None:
    """A file with drifted columns in an existing source is rejected, not silently merged."""
    client = clients["demo_foodhub"]
    source = next(s for s in client["sources"] if s["source_system"] == "products")
    bad = settings.raw_root / "demo_foodhub" / "products" / "2099-01-01" / "products_2099-01-01.csv"
    bad.parent.mkdir(parents=True)
    bad.write_text("sku,name\nX1,Thing\n")
    try:
        con = loader.connect(settings)
        result = loader.load_file(con, settings, "test-run", "demo_foodhub", source, bad)
        con.close()
        assert result.status == "failed" and "Columns changed" in (result.error or "")
        assert query(settings, f"SELECT count(*) FROM {bronze_table('demo_foodhub', 'products')} "
                               "WHERE _source_file LIKE '%2099%'")[0][0] == 0
    finally:
        bad.unlink()
        bad.parent.rmdir()

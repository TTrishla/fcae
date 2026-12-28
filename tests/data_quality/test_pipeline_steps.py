"""The parts every layer shares: logged steps, raw files that never change, and loading what bronze is given."""
from __future__ import annotations

import copy

import duckdb
import pytest
from openpyxl import Workbook

from data.synthetic.generator.landing import land
from pipelines.bronze import loader
from pipelines.common.config import load_settings
from pipelines.common.warehouse import StepResult, connect, logged_step


@pytest.fixture()
def place(tmp_path, foodhub):
    """An empty warehouse and a client with one small sales file and its lookups."""
    settings = load_settings(raw_root=tmp_path / "raw", warehouse_dir=tmp_path / "warehouse")
    client = copy.deepcopy(foodhub)
    client["bronze"]["transaction_sources"] = ["invoicing"]
    raw = settings.raw_root / client["client_id"]
    for source, text in {"customers": "customer_id,name\nC1,Ann \nC2,Bob\n", "products": "product_id,name\nP1,Kale\n",
                         "invoicing": "invoice_id,customer_id,product_id,note\n7,C1,P1,\n8,C9,P1,\"a, b\"\n"}.items():
        land(raw / source / "2026-12-01" / f"{source}_1.csv", text.encode())
    return settings, client, raw


def bronze(settings, client, columns: str) -> list[tuple]:
    with connect(settings, client, read_only=True) as con:
        return con.execute(f"SELECT {columns} FROM bronze_fcae_foodhub.transactions "
                           "ORDER BY _source_file, _file_row_number").fetchall()


def test_a_failed_step_keeps_nothing_and_is_logged(place) -> None:
    settings, client, _ = place
    with connect(settings, client) as con:
        with logged_step(con, client, "r1", StepResult("trial", "x", "y", "z", rows_loaded=5)) as step:
            con.execute("CREATE TABLE ops.half_done (a INTEGER)")
            raise ValueError("stopped halfway")
        assert (step.status, step.rows_loaded, step.error) == ("failed", 0, "ValueError: stopped halfway")
        assert con.execute("SELECT status, error_message FROM ops.run_log").fetchall() == [
            ("failed", "ValueError: stopped halfway")]
        with pytest.raises(duckdb.CatalogException):
            con.execute("FROM ops.half_done")


def test_landed_files_never_change(tmp_path) -> None:
    land(tmp_path / "a" / "f.csv", b"1\n")
    land(tmp_path / "a" / "f.csv", b"1\n")
    with pytest.raises(FileExistsError):
        land(tmp_path / "a" / "f.csv", b"2\n")
    assert (tmp_path / "a" / "f.csv").read_bytes() == b"1\n"


def test_bronze_keeps_text_as_received_and_unmatched_lines(place) -> None:
    settings, client, _ = place
    _, steps = loader.run(settings, "nobody")
    assert steps == []
    assert [s.status for s in loader.load_client(settings, client, "r1")] == ["success"]
    # empty stays empty text, spaces stay, a customer that is not in the file is NULL, a repeated name gets a prefix
    assert bronze(settings, client, "invoice_id, note, name, products_name, _file_row_number") == [
        ("7", "", "Ann ", "Kale", 1), ("8", "a, b", None, "Kale", 2)]


def test_bronze_refuses_other_columns_and_uneven_lines(place) -> None:
    settings, client, raw = place
    loader.load_client(settings, client, "r1")
    land(raw / "invoicing" / "2026-12-02" / "invoicing_2.csv", b"invoice_id,customer_id,product_id\n9,C1,P1\n")
    land(raw / "invoicing" / "2026-12-03" / "invoicing_3.csv",
         b"invoice_id,customer_id,product_id,note\n9,C1,P1,ok\n10,C1\n")
    assert [s.status for s in loader.load_client(settings, client, "r2")] == ["skipped", "failed", "failed"]
    assert len(bronze(settings, client, "invoice_id")) == 2


def test_a_lookup_with_a_repeated_key_stops_the_load(place) -> None:
    settings, client, raw = place
    land(raw / "customers" / "2026-12-02" / "customers_2.csv", b"customer_id,name\nC1,Ann\nC1,Anne\n")
    with pytest.raises(ValueError, match="counted twice"):
        loader.load_client(settings, client, "r1")


def test_excel_files_load_as_the_text_people_see(place) -> None:
    settings, client, raw = place
    book = Workbook()
    for line in (["invoice_id", "customer_id", "product_id", "note"], [7.0, "C1", "P1", None], [8, "C2", "P1", 1.5]):
        book.active.append(line)
    (raw / "invoicing" / "2026-12-01" / "invoicing_1.xlsx").parent.mkdir(parents=True, exist_ok=True)
    book.save(raw / "invoicing" / "2026-12-01" / "invoicing_1.xlsx")
    invoicing = next(s for s in client["sources"] if s["source_system"] == "invoicing")
    invoicing.update(file_format="xlsx", file_pattern="invoicing_*.xlsx")
    assert [s.error for s in loader.load_client(settings, client, "r1")] == [None]
    assert bronze(settings, client, "invoice_id, note, name") == [("7", None, "Ann "), ("8", "1.5", "Bob")]

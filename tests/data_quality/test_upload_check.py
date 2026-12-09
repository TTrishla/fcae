"""Website "Check your data": the instant checks on an uploaded CSV."""
from __future__ import annotations

from pathlib import Path

from pipelines.check.upload import check_file
from pipelines.common.config import website_export_file

HEADER = ("invoice_number,line_id,invoice_date,customer_id,customer_name,customer_type,address_1,city,state,"
          "zipcode,product_service,product_category,revenue,quantity\n")
GOOD = "INV-1,1,2026-01-05,C-1,Corner Grocer,b2b,1 Main St,Cleveland,OH,44113,Apples,Produce,120.00,10\n"


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "upload.csv"
    path.write_text(text)
    return path


def by_name(result: dict) -> dict[str, dict]:
    return {c["check"]: c for c in result["checks"]}


def test_sample_file_shows_the_known_issues(gold_run, settings, foodhub) -> None:
    result = check_file(website_export_file(settings, foodhub).parent / "sample_upload.csv", settings)
    checks = by_name(result)
    assert result["status"] == "ready"
    assert result["summary"]["lines"] == 997 and result["summary"]["customers"] == 94
    assert checks["exact_duplicate"]["rows"] == 1 and checks["repeated_line_id"]["rows"] == 0
    assert checks["extra_spaces"]["rows"] > 0


def test_clean_file_passes_every_check(tmp_path, settings) -> None:
    result = check_file(write(tmp_path, HEADER + GOOD), settings)
    assert result["status"] == "ready"
    assert all(c["status"] == "pass" for c in result["checks"])
    assert result["summary"]["revenue"] == 120.0


def test_blockers_make_the_file_need_work(tmp_path, settings) -> None:
    bad = ("INV-2,1,05/01/2026,C-2,Cafe,b2b,2 Oak Ave,Cleveland,OH,44113,Bread,Bakery,ten,1\n"
           "INV-3,1,2026-01-06,,Diner,b2x,,Cleveland,OH,4411,Milk,Dairy,5.00,1\n")
    checks = by_name(result := check_file(write(tmp_path, HEADER + GOOD + bad), settings))
    assert result["status"] == "needs_work"
    assert checks["valid_date"]["rows"] == 1 and checks["valid_amount"]["rows"] == 1
    assert checks["required_fields"]["rows"] == 1
    assert checks["zip_5_digits"]["rows"] == 1 and checks["customer_type"]["rows"] == 1
    assert checks["street_address"]["rows"] == 1


def test_repeated_line_ids_and_duplicates_are_told_apart(tmp_path, settings) -> None:
    changed = GOOD.replace("120.00", "130.00")
    checks = by_name(check_file(write(tmp_path, HEADER + GOOD + GOOD + changed), settings))
    assert checks["exact_duplicate"]["rows"] == 1
    assert checks["repeated_line_id"]["rows"] == 2


def test_missing_columns_are_named(tmp_path, settings) -> None:
    result = check_file(write(tmp_path, "invoice,date,amount\nA,2026-01-01,5\n"), settings)
    assert result["status"] == "missing_columns"
    assert "invoice_number" in result["missing"] and "zipcode" in result["missing"]


def test_column_names_are_matched_loosely(tmp_path, settings) -> None:
    header = HEADER.replace("invoice_number", "Invoice Number").replace("zipcode", " ZIPCODE ")
    assert check_file(write(tmp_path, header + GOOD), settings)["status"] == "ready"


def test_unreadable_file(tmp_path, settings) -> None:
    path = tmp_path / "upload.csv"
    path.write_bytes(b"\x00\x01\x02\xff\xfe")
    assert check_file(path, settings)["status"] in {"unreadable", "missing_columns"}

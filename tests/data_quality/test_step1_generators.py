"""Step 1: synthetic generators and raw folder."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from data.synthetic.generator.common import land_file
from data.synthetic.generator.run import generate_all
from pipelines.common.config import load_settings
from tests.conftest import raw_file


def file_hashes(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_same_seed_gives_identical_files(tmp_path: Path, settings, generated) -> None:
    again = load_settings(raw_root=tmp_path / "raw")
    generate_all(again)
    first, second = file_hashes(settings.raw_root), file_hashes(again.raw_root)
    assert first and first == second


def test_raw_layout(settings, clients, generated) -> None:
    for client_id, client in clients.items():
        load_date = client["generator"]["load_date"]
        for source in client["sources"]:
            path = raw_file(settings, client, source["source_system"])
            assert path.parent == settings.raw_root / client_id / source["source_system"] / load_date


def test_row_targets(generated, clients) -> None:
    food = generated["demo_foodhub"]["invoicing"] + generated["demo_foodhub"]["online_orders"]
    spa = generated["demo_spa"]["pos_old"] + generated["demo_spa"]["pos_new"]
    assert food == pytest.approx(clients["demo_foodhub"]["generator"]["row_target"], rel=0.05)
    assert spa == pytest.approx(clients["demo_spa"]["generator"]["row_target"], rel=0.05)


def test_foodhub_b2b_share(generated) -> None:
    g = generated["demo_foodhub"]
    assert g["invoicing"] / (g["invoicing"] + g["online_orders"]) == pytest.approx(0.70, abs=0.03)


def test_raw_is_immutable(tmp_path: Path) -> None:
    path = tmp_path / "f.csv"
    assert land_file(path, b"a\n") == "written"
    assert land_file(path, b"a\n") == "unchanged"
    with pytest.raises(FileExistsError):
        land_file(path, b"b\n")


def test_spa_manifest_has_every_problem(settings, generated) -> None:
    manifest = json.loads((settings.raw_root / "demo_spa" / "_manifest.json").read_text())
    problems = {p["type"]: p for p in manifest["problems"]}
    assert len(problems) >= 30
    zero = [t for t, p in problems.items() if p["count"] <= 0]
    assert not zero, f"problem types with no injected rows: {zero}"
    for p in problems.values():
        if p["type"] != "schema_drift":
            assert p["count"] == len(p["rows"])


def test_spa_manifest_rows_point_at_real_rows(settings, generated) -> None:
    manifest = json.loads((settings.raw_root / "demo_spa" / "_manifest.json").read_text())
    sizes = {s: f["rows"] for s, f in manifest["files"].items()}
    for p in manifest["problems"]:
        for r in p["rows"]:
            assert 1 <= r["row"] <= sizes[r["source"]], (p["type"], r)


def test_spa_walk_in_rate(settings, generated) -> None:
    manifest = json.loads((settings.raw_root / "demo_spa" / "_manifest.json").read_text())
    walk = next(p for p in manifest["problems"] if p["type"] == "walk_in_no_customer_id")
    pos_rows = manifest["files"]["pos_old"]["rows"] + manifest["files"]["pos_new"]["rows"]
    share = sum(1 for r in walk["rows"] if r["source"].startswith("pos")) / pos_rows
    assert share == pytest.approx(0.55, abs=0.05)


def test_foodhub_required_fields_complete(settings, clients, generated) -> None:
    client = clients["demo_foodhub"]
    required = {
        "invoicing": ["invoice_id", "line_id", "invoice_date", "customer_id", "product_id", "quantity", "amount",
                      "client_location_id"],
        "online_orders": ["invoice_id", "line_id", "invoice_date", "customer_id", "product_id", "quantity",
                          "amount", "client_location_id"],
        "customers": ["customer_id", "customer_name", "segment", "delivery_zip", "delivery_city", "delivery_state"],
        "products": ["product_id", "product_name", "category", "sub_category"],
    }
    for source, cols in required.items():
        rows = csv_rows(raw_file(settings, client, source))
        assert rows
        missing = [(source, n, c) for n, r in enumerate(rows, 1) for c in cols if not r[c].strip()]
        assert not missing, missing[:10]


def test_foodhub_refunds_negative_and_linked(settings, clients, generated) -> None:
    client = clients["demo_foodhub"]
    for source in ("invoicing", "online_orders"):
        rows = csv_rows(raw_file(settings, client, source))
        ids = {r["invoice_id"] for r in rows}
        refunds = [r for r in rows if r["original_invoice_id"]]
        assert refunds
        assert all(float(r["amount"]) < 0 for r in refunds)
        assert all(r["original_invoice_id"] in ids for r in refunds)
        assert all(float(r["amount"]) >= 0 for r in rows if not r["original_invoice_id"])


def test_foodhub_covers_three_years(settings, clients, generated) -> None:
    rows = csv_rows(raw_file(settings, clients["demo_foodhub"], "invoicing"))
    dates = sorted(r["invoice_date"] for r in rows)
    assert dates[0] < "2024-01-01" and dates[-1] > "2026-10-01"

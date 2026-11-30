"""Load raw files into one combined bronze table per client, exactly as received.

The bronze table has one row per transaction line (the configured transaction
sources stacked), with the matching lookup rows (customers, products) attached
by their key. Every business value is the raw text: no trimming, no casting,
no dedupe. A key with no match leaves the lookup columns NULL.

A transaction file whose sha256 is already in ops.loaded_files is skipped.
Usage: python -m pipelines.bronze.loader [--client CLIENT_ID]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import duckdb
from openpyxl import load_workbook

from pipelines.common.config import Settings, active_clients, load_settings, schema
from pipelines.common.warehouse import RunLogEntry, connect, log_run, new_run_id, now, q

PIPELINE = "bronze_load"
META_COLUMNS = ["_client_name", "_source_system", "_source_file", "_file_row_number", "_lookup_files",
                "_batch_id", "_loaded_at", "_row_hash"]


@dataclass
class Table:
    header: list[str]
    rows: list[list[str | None]]


# ---------------------------------------------------------------- raw files

def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path: Path) -> Table:
    reader = csv.reader(io.StringIO(path.read_bytes().decode("utf-8"), newline=""))
    header = next(reader)
    return Table(header, [list(r) for r in reader])


def cell_text(value: Any) -> str | None:
    """Excel cell as text. Empty cell -> NULL; integral numbers keep their stored form."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def read_xlsx(path: Path, sheet: str | None) -> Table:
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = (wb[sheet] if sheet else wb.worksheets[0]).iter_rows(values_only=True)
        header = [cell_text(v) or "" for v in next(rows)]
        return Table(header, [[cell_text(v) for v in r] for r in rows])
    finally:
        wb.close()


def read_raw(path: Path, source: dict[str, Any]) -> Table:
    if source["file_format"] == "csv":
        return read_csv(path)
    if source["file_format"] == "xlsx":
        return read_xlsx(path, source.get("sheet"))
    raise ValueError(f"Unsupported file_format: {source['file_format']}")


def source_config(client: dict[str, Any], name: str) -> dict[str, Any]:
    return next(s for s in client["sources"] if s["source_system"] == name)


def source_files(settings: Settings, client: dict[str, Any], name: str) -> list[Path]:
    """raw/<client>/<source>/<load_date>/<file>, oldest load date first."""
    src = source_config(client, name)
    return sorted((settings.raw_root / client["client_id"] / name).glob(f"*/{src['file_pattern']}"))


def display_path(settings: Settings, path: Path) -> str:
    for base in (settings.repo_root, settings.raw_root.parent):
        if path.is_relative_to(base):
            return str(path.relative_to(base))
    return str(path)


def row_hash(values: list[str | None]) -> str:
    return hashlib.sha256("\x1f".join("\x00" if v is None else v for v in values).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- lookups

@dataclass
class Lookup:
    source: str
    key: str
    columns: list[str]          # lookup columns added to bronze (key excluded)
    output_names: list[str]     # names in the bronze table
    by_key: dict[str, list[str | None]]
    file: str


def build_lookup(settings: Settings, client: dict[str, Any], spec: dict[str, str],
                 taken: set[str]) -> Lookup:
    files = source_files(settings, client, spec["source"])
    if not files:
        raise FileNotFoundError(f"No raw file for lookup source {spec['source']}")
    path = files[-1]  # latest load date
    table = read_raw(path, source_config(client, spec["source"]))
    key_idx = table.header.index(spec["key"])
    columns = [c for c in table.header if c != spec["key"]]
    idx = [table.header.index(c) for c in columns]
    by_key: dict[str, list[str | None]] = {}
    for n, row in enumerate(table.rows, start=1):
        key = row[key_idx]
        if key in by_key:
            raise ValueError(f"Duplicate key {key!r} in {spec['source']} (row {n}); bronze would duplicate lines")
        by_key[key] = [row[i] for i in idx]  # type: ignore[index]
    names = [c if c not in taken else f"{spec['source']}_{c}" for c in columns]
    return Lookup(spec["source"], spec["key"], columns, names, by_key, display_path(settings, path))


# ---------------------------------------------------------------- table

def bronze_table(client: dict[str, Any]) -> str:
    return f"{q(schema(client, 'bronze'))}.{q(client['bronze']['table'])}"


def existing_columns(con: duckdb.DuckDBPyConnection, client: dict[str, Any]) -> list[str] | None:
    rows = con.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = ? AND "
                       "table_name = ? ORDER BY ordinal_position",
                       [schema(client, "bronze"), client["bronze"]["table"]]).fetchall()
    return [r[0] for r in rows] or None


def ensure_table(con: duckdb.DuckDBPyConnection, client: dict[str, Any], business: list[str]) -> None:
    current = existing_columns(con, client)
    if current is None:
        cols = ", ".join(f"{q(c)} VARCHAR" for c in business)
        meta = ("_client_name VARCHAR NOT NULL, _source_system VARCHAR NOT NULL, _source_file VARCHAR NOT NULL, "
                "_file_row_number BIGINT NOT NULL, _lookup_files VARCHAR NOT NULL, _batch_id VARCHAR NOT NULL, "
                "_loaded_at TIMESTAMP NOT NULL, _row_hash VARCHAR NOT NULL")
        con.execute(f"CREATE TABLE {bronze_table(client)} ({cols}, {meta})")
    elif current != business + META_COLUMNS:
        raise ValueError(f"Bronze columns changed. Table: {current[:-len(META_COLUMNS)]}; incoming: {business}")


def already_loaded(con: duckdb.DuckDBPyConnection, client: dict[str, Any], source: str, sha: str) -> bool:
    return con.execute(f"SELECT count(*) FROM {q(schema(client, 'ops'))}.loaded_files "
                       "WHERE source_system = ? AND file_sha256 = ?", [source, sha]).fetchone()[0] > 0


# ---------------------------------------------------------------- load

def combine(table: Table, lookups: list[Lookup]) -> list[list[str | None]]:
    out = []
    for row in table.rows:
        values: list[str | None] = list(row)
        for lk in lookups:
            match = lk.by_key.get(row[table.header.index(lk.key)])  # type: ignore[arg-type]
            values.extend(match if match is not None else [None] * len(lk.columns))
        out.append(values)
    return out


def load_file(con: duckdb.DuckDBPyConnection, settings: Settings, client: dict[str, Any], run_id: str,
              source: str, path: Path, lookups: list[Lookup]) -> RunLogEntry:
    name = client["display_name"]
    rel = display_path(settings, path)
    started = now()
    if already_loaded(con, client, source, file_sha256(path)):
        entry = RunLogEntry(PIPELINE, name, source, rel, "skipped", 0, 0, "file already loaded (same sha256)")
        log_run(con, client, run_id, entry, started, now())
        return entry
    rows_in, in_tx = 0, False
    try:
        table = read_raw(path, source_config(client, source))
        rows_in = len(table.rows)
        business = table.header + [n for lk in lookups for n in lk.output_names]
        combined = combine(table, lookups)
        batch_id, loaded_at = uuid.uuid4().hex, now()
        lookup_files = ";".join(lk.file for lk in lookups)
        records = []
        for n, (raw, values) in enumerate(zip(table.rows, combined), start=1):
            if len(raw) != len(table.header):
                raise ValueError(f"row {n} has {len(raw)} fields, header has {len(table.header)}")
            records.append([*values, name, source, rel, n, lookup_files, batch_id, loaded_at, row_hash(raw)])
        con.execute("BEGIN TRANSACTION")
        in_tx = True
        ensure_table(con, client, business)
        if records:
            marks = ", ".join(["?"] * (len(business) + len(META_COLUMNS)))
            con.executemany(f"INSERT INTO {bronze_table(client)} VALUES ({marks})", records)
        con.execute(f"INSERT INTO {q(schema(client, 'ops'))}.loaded_files VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [name, source, rel, file_sha256(path), batch_id, run_id, len(records), loaded_at])
        entry = RunLogEntry(PIPELINE, name, source, rel, "success", rows_in, len(records))
        log_run(con, client, run_id, entry, started, now())
        con.execute("COMMIT")
        in_tx = False
    except Exception as exc:  # noqa: BLE001 - every failure is logged
        if in_tx:
            con.execute("ROLLBACK")
        entry = RunLogEntry(PIPELINE, name, source, rel, "failed", rows_in, 0, f"{type(exc).__name__}: {exc}")
        log_run(con, client, run_id, entry, started, now())
    return entry


def load_client(settings: Settings, client: dict[str, Any], run_id: str) -> list[RunLogEntry]:
    with connect(settings, client) as con:
        txn_sources = client["bronze"]["transaction_sources"]
        taken: set[str] = set()
        for s in txn_sources:
            for path in source_files(settings, client, s)[:1]:
                taken |= set(read_raw(path, source_config(client, s)).header)
        lookups = []
        for spec in client["bronze"]["lookups"]:
            lk = build_lookup(settings, client, spec, taken)
            taken |= set(lk.output_names)
            lookups.append(lk)
        return [load_file(con, settings, client, run_id, s, path, lookups)
                for s in txn_sources for path in source_files(settings, client, s)]


def run(settings: Settings, only_client: str | None = None) -> tuple[str, list[RunLogEntry]]:
    run_id = new_run_id()
    results: list[RunLogEntry] = []
    for client in active_clients(settings, only_client):
        results.extend(load_client(settings, client, run_id))
    return run_id, results


def iter_failed(results: list[RunLogEntry]) -> Iterator[RunLogEntry]:
    return (r for r in results if r.status == "failed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client")
    args = parser.parse_args()
    run_id, results = run(load_settings(), args.client)
    print(f"bronze run {run_id}")
    for r in results:
        print(f"  {r.status:8} {r.client_name} / {r.source_system:14} rows_in={r.rows_in:5} "
              f"rows_loaded={r.rows_loaded:5}  {r.source_file}")
    failed = list(iter_failed(results))
    for r in failed:
        print(f"  FAILED {r.source_file}: {r.error}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

"""Load raw files into the bronze layer, exactly as received.

- One table per client and source: bronze.<client_id>__<source_system>.
- Every business column is VARCHAR; no trimming, casting or dedupe.
- CSV empty fields stay empty strings; empty Excel cells become NULL.
- A file whose sha256 is already in ops.loaded_files is skipped and logged.
- Sources come from config/clients/*.yaml: a new client needs no code change.

Usage: python -m pipelines.bronze.loader [--client CLIENT_ID]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import duckdb
from openpyxl import load_workbook

from pipelines.common.config import Settings, load_clients, load_settings

PIPELINE = "bronze_load"
META_COLUMNS = ["_client_id", "_source_system", "_source_file", "_file_row_number", "_batch_id", "_loaded_at",
                "_row_hash"]


@dataclass
class FileResult:
    client_id: str
    source_system: str
    source_file: str
    status: str
    rows_in: int
    rows_loaded: int
    error: str | None = None


# ---------------------------------------------------------------- reading raw files

def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path: Path) -> tuple[list[str], list[list[str | None]]]:
    text = path.read_bytes().decode("utf-8")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader)
    return header, [list(row) for row in reader]


def cell_text(value: Any) -> str | None:
    """Excel cell value as text. Empty cell -> NULL; numbers keep their stored form."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def read_xlsx(path: Path, sheet: str | None) -> tuple[list[str], list[list[str | None]]]:
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet else wb.worksheets[0]
        rows = ws.iter_rows(values_only=True)
        header = [cell_text(v) or "" for v in next(rows)]
        data = [[cell_text(v) for v in row] for row in rows]
    finally:
        wb.close()
    return header, data


def read_raw(path: Path, source: dict[str, Any]) -> tuple[list[str], list[list[str | None]]]:
    fmt = source["file_format"]
    if fmt == "csv":
        return read_csv(path)
    if fmt == "xlsx":
        return read_xlsx(path, source.get("sheet"))
    raise ValueError(f"Unsupported file_format: {fmt}")


def row_hash(values: list[str | None]) -> str:
    joined = "\x1f".join("\x00" if v is None else v for v in values)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def source_files(settings: Settings, client_id: str, source: dict[str, Any]) -> Iterator[Path]:
    """raw/<client>/<source>/<load_date>/<file>, oldest load date first."""
    base = settings.raw_root / client_id / source["source_system"]
    yield from sorted(base.glob(f"*/{source['file_pattern']}"))


# ---------------------------------------------------------------- warehouse

def q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def connect(settings: Settings) -> duckdb.DuckDBPyConnection:
    settings.warehouse.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(settings.warehouse))
    ensure_ops(con, settings)
    return con


def ensure_ops(con: duckdb.DuckDBPyConnection, s: Settings) -> None:
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {q(s.bronze_schema)}")
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {q(s.ops_schema)}")
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {q(s.ops_schema)}.run_log (
            run_id VARCHAR, pipeline VARCHAR, client_id VARCHAR, source_system VARCHAR, source_file VARCHAR,
            started_at TIMESTAMP, ended_at TIMESTAMP, status VARCHAR, rows_in BIGINT, rows_loaded BIGINT,
            error_message VARCHAR)""")
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {q(s.ops_schema)}.loaded_files (
            client_id VARCHAR, source_system VARCHAR, source_file VARCHAR, file_sha256 VARCHAR,
            batch_id VARCHAR, run_id VARCHAR, rows_loaded BIGINT, loaded_at TIMESTAMP)""")


def table_name(s: Settings, client_id: str, source_system: str) -> str:
    return f"{q(s.bronze_schema)}.{q(f'{client_id}__{source_system}')}"


def existing_columns(con: duckdb.DuckDBPyConnection, s: Settings, client_id: str, source: str) -> list[str] | None:
    rows = con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = ? AND table_name = ? "
        "ORDER BY ordinal_position", [s.bronze_schema, f"{client_id}__{source}"]).fetchall()
    return [r[0] for r in rows] or None


def ensure_table(con: duckdb.DuckDBPyConnection, s: Settings, client_id: str, source: str,
                 header: list[str]) -> None:
    current = existing_columns(con, s, client_id, source)
    expected = header + META_COLUMNS
    if current is None:
        business = ", ".join(f"{q(c)} VARCHAR" for c in header)
        meta = ("_client_id VARCHAR NOT NULL, _source_system VARCHAR NOT NULL, _source_file VARCHAR NOT NULL, "
                "_file_row_number BIGINT NOT NULL, _batch_id VARCHAR NOT NULL, _loaded_at TIMESTAMP NOT NULL, "
                "_row_hash VARCHAR NOT NULL")
        con.execute(f"CREATE TABLE {table_name(s, client_id, source)} ({business}, {meta})")
    elif current != expected:
        raise ValueError(f"Columns changed for {client_id}/{source}; register the new layout as its own source. "
                         f"Table has {current[:len(current) - len(META_COLUMNS)]}, file has {header}")


def already_loaded(con: duckdb.DuckDBPyConnection, s: Settings, client_id: str, source: str, sha: str) -> bool:
    return con.execute(
        f"SELECT count(*) FROM {q(s.ops_schema)}.loaded_files WHERE client_id = ? AND source_system = ? "
        "AND file_sha256 = ?", [client_id, source, sha]).fetchone()[0] > 0


def log_run(con: duckdb.DuckDBPyConnection, s: Settings, run_id: str, r: FileResult, started: datetime,
            ended: datetime) -> None:
    con.execute(f"INSERT INTO {q(s.ops_schema)}.run_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [run_id, PIPELINE, r.client_id, r.source_system, r.source_file, started, ended, r.status,
                 r.rows_in, r.rows_loaded, r.error])


def display_path(s: Settings, path: Path) -> str:
    """Path relative to the repo root (or to the raw root's parent when outside the repo)."""
    for base in (s.repo_root, s.raw_root.parent):
        if path.is_relative_to(base):
            return str(path.relative_to(base))
    return str(path)


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------- loading

def load_file(con: duckdb.DuckDBPyConnection, s: Settings, run_id: str, client_id: str,
              source: dict[str, Any], path: Path) -> FileResult:
    name = source["source_system"]
    rel = display_path(s, path)
    started = now()
    sha = file_sha256(path)
    if already_loaded(con, s, client_id, name, sha):
        result = FileResult(client_id, name, rel, "skipped", 0, 0, "file already loaded (same sha256)")
        log_run(con, s, run_id, result, started, now())
        return result
    header, rows = [], []
    in_tx = False
    try:
        header, rows = read_raw(path, source)
        batch_id = uuid.uuid4().hex
        loaded_at = now()
        con.execute("BEGIN TRANSACTION")
        in_tx = True
        ensure_table(con, s, client_id, name, header)
        width = len(header)
        records = []
        for n, values in enumerate(rows, start=1):
            if len(values) != width:
                raise ValueError(f"row {n} has {len(values)} fields, header has {width}")
            records.append([*values, client_id, name, rel, n, batch_id, loaded_at, row_hash(values)])
        if records:
            placeholders = ", ".join(["?"] * (width + len(META_COLUMNS)))
            con.executemany(f"INSERT INTO {table_name(s, client_id, name)} VALUES ({placeholders})", records)
        con.execute(f"INSERT INTO {q(s.ops_schema)}.loaded_files VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [client_id, name, rel, sha, batch_id, run_id, len(records), loaded_at])
        result = FileResult(client_id, name, rel, "success", len(rows), len(records))
        log_run(con, s, run_id, result, started, now())
        con.execute("COMMIT")
        in_tx = False
    except Exception as exc:  # noqa: BLE001 - every failure is logged, then the run continues
        if in_tx:
            con.execute("ROLLBACK")
        result = FileResult(client_id, name, rel, "failed", len(rows), 0, f"{type(exc).__name__}: {exc}")
        log_run(con, s, run_id, result, started, now())
    return result


def run(settings: Settings, only_client: str | None = None) -> tuple[str, list[FileResult]]:
    run_id = uuid.uuid4().hex
    results: list[FileResult] = []
    con = connect(settings)
    try:
        for client in load_clients(settings):
            if only_client and client["client_id"] != only_client:
                continue
            for source in client["sources"]:
                for path in source_files(settings, client["client_id"], source):
                    results.append(load_file(con, settings, run_id, client["client_id"], source, path))
    finally:
        con.close()
    return run_id, results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", help="only this client_id")
    args = parser.parse_args()
    run_id, results = run(load_settings(), args.client)
    print(f"bronze run {run_id}")
    for r in results:
        print(f"  {r.status:8} {r.client_id}/{r.source_system:14} rows_in={r.rows_in:5} "
              f"rows_loaded={r.rows_loaded:5}  {r.source_file}")
    failed = [r for r in results if r.status == "failed"]
    for r in failed:
        print(f"  FAILED {r.source_file}: {r.error}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

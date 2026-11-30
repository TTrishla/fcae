"""DuckDB helpers shared by every layer: connections, ops tables, run log."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import duckdb

from pipelines.common.config import Settings, client_database, schema


def q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_run_id() -> str:
    return uuid.uuid4().hex


@contextmanager
def connect(settings: Settings, client: dict[str, Any], read_only: bool = False) -> Iterator[duckdb.DuckDBPyConnection]:
    path: Path = client_database(settings, client)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path), read_only=read_only)
    try:
        if not read_only:
            ensure_schemas(con, client)
        yield con
    finally:
        con.close()


def ensure_schemas(con: duckdb.DuckDBPyConnection, client: dict[str, Any]) -> None:
    for layer in ("bronze", "silver", "gold", "ops"):
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {q(schema(client, layer))}")
    ops = q(schema(client, "ops"))
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {ops}.run_log (
            run_id VARCHAR, pipeline VARCHAR, client_name VARCHAR, source_system VARCHAR, source_file VARCHAR,
            started_at TIMESTAMP, ended_at TIMESTAMP, status VARCHAR, rows_in BIGINT, rows_loaded BIGINT,
            error_message VARCHAR)""")
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {ops}.loaded_files (
            client_name VARCHAR, source_system VARCHAR, source_file VARCHAR, file_sha256 VARCHAR,
            batch_id VARCHAR, run_id VARCHAR, rows_loaded BIGINT, loaded_at TIMESTAMP)""")
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {ops}.dq_results (
            run_id VARCHAR, client_name VARCHAR, check_name VARCHAR, action VARCHAR, rows_affected BIGINT,
            status VARCHAR, description VARCHAR, checked_at TIMESTAMP)""")
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {ops}.dq_rejected_rows (
            run_id VARCHAR, client_name VARCHAR, check_name VARCHAR, source_file VARCHAR,
            file_row_number BIGINT, invoice_id VARCHAR, line_id VARCHAR)""")


@dataclass
class RunLogEntry:
    pipeline: str
    client_name: str
    source_system: str
    source_file: str
    status: str
    rows_in: int
    rows_loaded: int
    error: str | None = None


def log_run(con: duckdb.DuckDBPyConnection, client: dict[str, Any], run_id: str, e: RunLogEntry,
            started: datetime, ended: datetime) -> None:
    con.execute(f"INSERT INTO {q(schema(client, 'ops'))}.run_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [run_id, e.pipeline, e.client_name, e.source_system, e.source_file, started, ended, e.status,
                 e.rows_in, e.rows_loaded, e.error])


def render_sql(settings: Settings, relative: str, **params: str) -> str:
    """Read a .sql file and fill {placeholders} (schema names, client values)."""
    return (settings.sql_dir / relative).read_text().format(**params)


def run_sql_script(con: duckdb.DuckDBPyConnection, sql: str) -> None:
    """Run statements separated by ';' at line end (no ';' inside string literals)."""
    for statement in sql.split(";\n"):
        if statement.strip() and not all(l.strip().startswith("--") or not l.strip()
                                         for l in statement.splitlines()):
            con.execute(statement)

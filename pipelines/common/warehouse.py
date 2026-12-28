"""The client's DuckDB database: opening it, running SQL files, and `logged_step`, which every layer builds inside.

A logged step is one transaction and one row in ops.run_log. If anything in it fails, nothing it did is kept and the
error is logged, so a layer is either the last good version or the new one, never half of each.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import astuple, dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Iterator
from uuid import uuid4

import duckdb

from pipelines.common.config import Settings, client_database, schema

LAYERS = ("bronze", "silver", "gold", "ops")


def q(name: str) -> str:
    """A quoted SQL identifier."""
    return f'''"{name.replace('"', '""')}"'''


def now() -> datetime:
    """UTC, without a time zone: the form the ops tables store."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_run_id() -> str:
    return uuid4().hex


def layer_table(client: dict[str, Any], layer: str) -> str:
    """The client's one bronze or silver table, ready to put in SQL."""
    return f"{q(schema(client, layer))}.{q(client[layer]['table'])}"


def run_sql_file(con: duckdb.DuckDBPyConnection, settings: Settings, file: str, **params: str) -> None:
    """Run every statement of a file in the sql folder, after filling its {placeholders}."""
    con.execute((settings.sql_dir / file).read_text(encoding="utf-8").format_map(params))


@contextmanager
def connect(settings: Settings, client: dict[str, Any], read_only: bool = False) -> Iterator[duckdb.DuckDBPyConnection]:
    """The client's database; opened for writing, it is created with its schemas and ops tables if new."""
    database = client_database(settings, client)
    if not read_only:
        database.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(database), read_only=read_only) as con:
        if not read_only:
            run_sql_file(con, settings, "ops/tables.sql", **{layer: q(schema(client, layer)) for layer in LAYERS})
        yield con


@dataclass
class StepResult:
    """What a step did. The code inside the step fills in the row counts."""
    pipeline: str
    client_name: str
    source_system: str
    source_file: str
    status: str = "success"
    rows_in: int = 0
    rows_loaded: int = 0
    error: str | None = None


@contextmanager
def logged_step(con: duckdb.DuckDBPyConnection, client: dict[str, Any], run_id: str,
                result: StepResult) -> Iterator[StepResult]:
    started = now()

    def log() -> None:
        name, client_name, system, file, *outcome = astuple(result)
        con.execute(f"INSERT INTO {q(schema(client, 'ops'))}.run_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [run_id, name, client_name, system, file, started, now(), *outcome])

    con.begin()
    try:
        yield result
        log()
        con.commit()
    except Exception as problem:  # noqa: BLE001 - reported in the log and the result, for every kind of failure
        con.rollback()
        result.status, result.rows_loaded, result.error = "failed", 0, f"{type(problem).__name__}: {problem}"
        log()


def requested_client(description: str | None) -> str | None:
    """The --client option every layer's command takes."""
    parser = argparse.ArgumentParser(description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--client", metavar="CLIENT_ID", help="build only this client")
    return parser.parse_args().client


def exit_if_failed(results: Iterable[StepResult]) -> None:
    """End the command with an error when a step failed, so `make` stops there."""
    failures = [f"FAILED {r.client_name}, {r.source_file}: {r.error}" for r in results if r.status == "failed"]
    if failures:
        raise SystemExit("\n".join(failures))

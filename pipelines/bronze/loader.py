"""Raw files -> bronze: one table per client that holds every transaction line exactly as received.

DuckDB does the work in sets. Each raw file becomes a staging table of text columns; the client's lookup files
(customers, products) are joined on by key; the result is appended with where each line came from. Nothing is trimmed,
converted or removed here: that is silver's job. A file whose content was loaded before is skipped.

Usage: python -m pipelines.bronze.loader [--client CLIENT_ID]
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import duckdb
from openpyxl import load_workbook

from pipelines.common.config import Settings, active_clients, load_settings, schema
from pipelines.common.warehouse import (StepResult, connect, exit_if_failed, layer_table, logged_step, new_run_id, now,
                                        q, requested_client)

META_TYPES = {"_client_name": "VARCHAR", "_source_system": "VARCHAR", "_source_file": "VARCHAR",
              "_file_row_number": "BIGINT", "_lookup_files": "VARCHAR", "_batch_id": "VARCHAR",
              "_loaded_at": "TIMESTAMP", "_row_hash": "VARCHAR"}
META_COLUMNS = list(META_TYPES)
ROW = "_row"                      # staging tables: the line's position in its file, from 1
NEVER_NULL = "\x01no-null\x01"    # an empty CSV field is empty text, not a missing value


# ---------------------------------------------------------------- finding and staging raw files

def source(client: dict[str, Any], name: str) -> dict[str, Any]:
    return {s["source_system"]: s for s in client["sources"]}[name]


def source_files(settings: Settings, client: dict[str, Any], name: str) -> list[Path]:
    """The source's files, oldest load date first: <raw_root>/<client_id>/<source>/<load date>/<file>."""
    folder = settings.raw_root / client["client_id"] / name
    return sorted(folder.glob("*/" + source(client, name)["file_pattern"]))


def recorded_path(settings: Settings, file: Path) -> str:
    """How the file is named in the warehouse: without the part of the path that differs between computers."""
    roots = [r for r in (settings.repo_root, settings.raw_root.parent) if file.is_relative_to(r)]
    return str(file.relative_to(roots[0]) if roots else file)


def excel_text(value: Any) -> str | None:
    """Excel stores 12 as 12.0; the text is what the person who typed it saw."""
    if value is None:
        return None
    return f"{value:.0f}" if isinstance(value, float) and value.is_integer() else str(value)


def stage(con: duckdb.DuckDBPyConnection, file: Path, spec: dict[str, Any], table: str) -> list[str]:
    """Copy a raw file into a temporary table, all columns text, and return the file's column names."""
    if spec["file_format"] == "csv":
        con.execute(f"""CREATE OR REPLACE TEMP TABLE {q(table)} AS
            SELECT row_number() OVER () AS {ROW}, * FROM read_csv(?, header = true, all_varchar = true, delim = ',',
                quote = '"', escape = '"', nullstr = ?, strict_mode = true, null_padding = false, parallel = false)""",
                    [str(file), NEVER_NULL])
    elif spec["file_format"] == "xlsx":
        book = load_workbook(file, read_only=True, data_only=True)
        sheet = book[spec["sheet"]] if spec.get("sheet") else book.worksheets[0]
        header, *lines = ([excel_text(v) for v in line] for line in sheet.iter_rows(values_only=True))
        book.close()
        con.execute(f"CREATE OR REPLACE TEMP TABLE {q(table)} ({ROW} BIGINT, "
                    + ", ".join(f"{q(name or '')} VARCHAR" for name in header) + ")")
        if lines:
            con.executemany(f"INSERT INTO {q(table)} VALUES (?{', ?' * len(header)})",
                            [[n, *line] for n, line in enumerate(lines, 1)])
    else:
        raise ValueError(f"{spec['source_system']}: file_format must be csv or xlsx, not {spec['file_format']!r}")
    return [name for name, *_ in con.execute(f"DESCRIBE {q(table)}").fetchall()[1:]]


# ---------------------------------------------------------------- lookups

@dataclass(frozen=True)
class Lookup:
    """A staged customer or product file. columns: its column -> the name it gets in bronze."""
    table: str
    key: str
    columns: dict[str, str]
    file: str


def stage_lookups(con: duckdb.DuckDBPyConnection, settings: Settings, client: dict[str, Any]) -> list[Lookup]:
    """The newest file of each lookup source. A column name that is already in use gets the source's name in front."""
    used: set[str] = set()
    for name in client["bronze"]["transaction_sources"]:
        for file in source_files(settings, client, name)[:1]:
            used |= set(stage(con, file, source(client, name), "incoming"))
    lookups = []
    for wanted in client["bronze"]["lookups"]:
        name, key, table = wanted["source"], wanted["key"], f"lookup_{wanted['source']}"
        files = source_files(settings, client, name)
        if not files:
            raise FileNotFoundError(f"{client['client_id']}: no raw file for the lookup {name}")
        header = stage(con, files[-1], source(client, name), table)
        repeated = con.execute(f"SELECT {q(key)} FROM {q(table)} GROUP BY 1 HAVING count(*) > 1 LIMIT 1").fetchone()
        if repeated:
            raise ValueError(f"{name}: {key} {repeated[0]!r} is in the file twice; its sales would be counted twice")
        columns = {c: f"{name}_{c}" if c in used else c for c in header if c != key}
        used |= set(columns.values())
        lookups.append(Lookup(table, key, columns, recorded_path(settings, files[-1])))
    return lookups


# ---------------------------------------------------------------- loading

def ensure_bronze(con: duckdb.DuckDBPyConnection, client: dict[str, Any], business: list[str]) -> None:
    """Create the table on the first load; after that, a file with other columns is refused."""
    con.execute(f"CREATE TABLE IF NOT EXISTS {layer_table(client, 'bronze')} ("
                + ", ".join([f"{q(c)} VARCHAR" for c in business]
                            + [f"{c} {kind} NOT NULL" for c, kind in META_TYPES.items()]) + ")")
    existing = [name for name, *_ in con.execute(f"DESCRIBE {layer_table(client, 'bronze')}").fetchall()]
    if existing != business + META_COLUMNS:
        difference = sorted(set(existing) ^ set(business + META_COLUMNS)) or "their order"
        raise ValueError(f"the file's columns are not the ones bronze was created with; different: {difference}")


def load_file(con: duckdb.DuckDBPyConnection, settings: Settings, client: dict[str, Any], run_id: str, name: str,
              file: Path, lookups: list[Lookup]) -> StepResult:
    ops, recorded = q(schema(client, "ops")), recorded_path(settings, file)
    with logged_step(con, client, run_id,
                     StepResult("bronze_load", client["display_name"], name, recorded)) as step:
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        if con.execute(f"FROM {ops}.loaded_files WHERE source_system = ? AND file_sha256 = ?",
                       [name, digest]).fetchone():
            step.status, step.error = "skipped", "file already loaded (same sha256)"
            return step
        header = stage(con, file, source(client, name), "incoming")
        step.rows_in = con.execute("SELECT count(*) FROM incoming").fetchone()[0]
        ensure_bronze(con, client, header + [new for lookup in lookups for new in lookup.columns.values()])
        batch, loaded_at = uuid4().hex, now()
        received = [f"incoming.{q(c)}" for c in header]
        attached = [f"{q(lookup.table)}.{q(c)}" for lookup in lookups for c in lookup.columns]
        joins = " ".join(f"LEFT JOIN {q(lookup.table)} ON {q(lookup.table)}.{q(lookup.key)} = "
                         f"incoming.{q(lookup.key)}" for lookup in lookups)
        # The hash identifies the line as received. chr(0) keeps a missing Excel cell apart from empty text.
        line_hash = f"sha256(concat_ws(chr(31), {', '.join(f'coalesce({c}, chr(0))' for c in received)}))"
        con.execute(f"""INSERT INTO {layer_table(client, 'bronze')}
            SELECT {', '.join(received + attached)}, ?, ?, ?, incoming.{ROW}, ?, ?, ?, {line_hash}
            FROM incoming {joins} ORDER BY incoming.{ROW}""",
                    [client["display_name"], name, recorded, ";".join(lookup.file for lookup in lookups), batch,
                     loaded_at])
        step.rows_loaded = con.execute(f"SELECT count(*) FROM {layer_table(client, 'bronze')} WHERE _batch_id = ?",
                                       [batch]).fetchone()[0]
        con.execute(f"INSERT INTO {ops}.loaded_files VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [client["display_name"], name, recorded, digest, batch, run_id, step.rows_loaded, loaded_at])
    return step


def load_client(settings: Settings, client: dict[str, Any], run_id: str) -> list[StepResult]:
    with connect(settings, client) as con:
        lookups = stage_lookups(con, settings, client)
        return [load_file(con, settings, client, run_id, name, file, lookups)
                for name in client["bronze"]["transaction_sources"]
                for file in source_files(settings, client, name)]


def run(settings: Settings, only_client: str | None = None) -> tuple[str, list[StepResult]]:
    run_id = new_run_id()
    return run_id, [step for client in active_clients(settings, only_client)
                    for step in load_client(settings, client, run_id)]


def main() -> None:
    run_id, steps = run(load_settings(), requested_client(__doc__))
    print(f"bronze run {run_id}")
    for s in steps:
        print(f"  {s.status:8} {s.client_name}, {s.source_system}: {s.rows_loaded} of {s.rows_in} lines  {s.source_file}")
    exit_if_failed(steps)


if __name__ == "__main__":
    main()

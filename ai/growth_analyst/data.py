"""What the agent can see: read-only lookups on an approved list of tables.

There is no SQL and no aggregation here on purpose. A lookup picks columns, filters, sorts and limits rows
of a finished table, so every number the agent can see was computed by the data pipeline.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

import duckdb
import yaml
from pydantic import BaseModel, ConfigDict, Field

from pipelines.common.config import REPO_ROOT, Settings, load_clients, load_settings, schema
from pipelines.common.warehouse import connect, q

AI_CONFIG = REPO_ROOT / "config" / "ai.yaml"
Operator = Literal["=", "!=", ">", ">=", "<", "<=", "contains"]
OPERATORS = ("=", "!=", ">", ">=", "<", "<=", "contains")


class LookupProblem(ValueError):
    """A lookup the agent can correct (unknown table, column or value)."""


class Filter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column: str
    operator: Operator
    value: str = Field(description="The value as text, e.g. Remarkable, true or 5000")


@dataclass(frozen=True)
class Lookup:
    """One lookup and its result. id is how the agent cites it: Q1, Q2, ..."""
    id: str
    table: str
    label: str
    columns: list[str]
    rows: list[list[Any]]
    description: str
    agent: str = ""


def load_ai_config() -> dict[str, Any]:
    return yaml.safe_load(AI_CONFIG.read_text())["growth_analyst"]


IN_WORDS = {"=": "is", "!=": "is not", ">": "above", ">=": "at least", "<": "below", "<=": "at most",
            "contains": "contains"}


def column_words(column: str) -> str:
    """A column name as a visitor reads it: penetration_pct -> penetration (%), revenue_12m -> revenue, last 12 months."""
    for ending, words in (("_pct", " (%)"), ("_12m", ", last 12 months"), ("_3y", ", last 3 years")):
        if column.endswith(ending):
            column = column.removesuffix(ending) + words
    return column.removesuffix("_name").replace("_", " ")


def plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


@dataclass
class GrowthData:
    """Lookups for one question, remembered so that the answer can be checked against them."""
    config: dict[str, Any] = field(default_factory=load_ai_config)
    settings: Settings = field(default_factory=load_settings)
    lookups: list[Lookup] = field(default_factory=list)
    lock: Any = field(default_factory=threading.Lock)  # specialists look things up at the same time

    def __post_init__(self) -> None:
        self.client = next(c for c in load_clients(self.settings) if c["client_id"] == self.config["client"])
        self.gold = schema(self.client, "gold")
        rows = self._run("SELECT table_name, column_name, data_type FROM information_schema.columns "
                         "WHERE table_schema = ? ORDER BY table_name, ordinal_position", [self.gold])[1]
        hidden = set(self.config["hidden_columns"])
        self.columns: dict[str, dict[str, str]] = {t: {} for t in self.config["tables"]}
        for table, column, kind in rows:
            if table in self.columns and column not in hidden:
                self.columns[table][column] = kind
        missing = [t for t, cols in self.columns.items() if not cols]
        if missing:
            raise RuntimeError(f"Tables not built yet: {', '.join(missing)}. Run make foodhub.")

    def _run(self, sql: str, params: list[Any]) -> tuple[list[str], list[list[Any]]]:
        with connect(self.settings, self.client, read_only=True) as con:
            cur = con.execute(sql, params)
            return [d[0] for d in cur.description], [[plain(v) for v in row] for row in cur.fetchall()]

    def catalogue(self, tables: list[str] | None = None) -> str:
        """The tables as an agent is told about them (all, or only its own)."""
        return "\n\n".join(f"{t}: {self.config['tables'][t]['about'].strip()}\n  columns: "
                           + ", ".join(f"{c} ({k.lower()})" for c, k in cols.items())
                           for t, cols in self.columns.items() if tables is None or t in tables)

    def _column(self, table: str, column: str) -> str:
        if column not in self.columns[table]:
            raise LookupProblem(f"{table} has no column {column!r}. Columns: {', '.join(self.columns[table])}")
        return q(column)

    def _filter_words(self, table: str, f: Filter) -> str:
        """A filter as a visitor reads it. Yes/no columns have their own words in config/ai.yaml (yes_no)."""
        if self.columns[table][f.column] == "BOOLEAN" and f.operator in ("=", "!="):
            yes = (f.value.strip().lower() in ("true", "t", "1", "yes")) == (f.operator == "=")
            words = self.config["yes_no"].get(f.column, column_words(f.column.removeprefix("is_")))
            return words if yes else f"not {words}"
        value = {"b2b": "business customers", "b2c": "households"}.get(f.value.lower(), f.value)
        return f"{column_words(f.column)} {IN_WORDS[f.operator]} {value}"

    def look_up(self, table: str, columns: list[str], filters: list[Filter], sort_by: str | None = None,
                descending: bool = True, limit: int = 20, agent: str = "", tables: list[str] | None = None) -> Lookup:
        allowed = [t for t in self.columns if tables is None or t in tables]
        if table not in allowed:
            raise LookupProblem(f"Unknown table {table!r}. Tables: {', '.join(allowed)}")
        names = list(dict.fromkeys(columns)) or list(self.columns[table])
        select = ", ".join(self._column(table, c) for c in names)
        where, params, said = [], [], []
        for f in filters:
            column = self._column(table, f.column)
            if f.operator not in OPERATORS:
                raise LookupProblem(f"Unknown operator {f.operator!r}")
            if f.operator == "contains":
                where.append(f"contains(lower(CAST({column} AS VARCHAR)), lower(?))")
            else:
                where.append(f"{column} {f.operator} CAST(? AS {self.columns[table][f.column]})")
            params.append(f.value)
            said.append(self._filter_words(table, f))
        sql = f"SELECT {select} FROM {q(self.gold)}.{q(table)}"
        if where:
            sql += " WHERE " + " AND ".join(where)
        if sort_by:
            sql += f" ORDER BY {self._column(table, sort_by)} {'DESC' if descending else 'ASC'} NULLS LAST"
            said.append(f"sorted by {column_words(sort_by)}, {'highest' if descending else 'lowest'} first")
        sql += f" LIMIT {max(1, min(int(limit), int(self.config['max_rows'])))}"
        try:
            found, rows = self._run(sql, params)
        except duckdb.ConversionException as exc:
            raise LookupProblem(f"A filter value does not fit its column: {exc}") from None
        with self.lock:
            result = Lookup(f"Q{len(self.lookups) + 1}", table, self.config["tables"][table]["label"], found, rows,
                            "; ".join(said) or "all rows", agent)
            self.lookups.append(result)
        return result

    def notes(self) -> list[str]:
        """What every answer must say about the data, straight from the tables."""
        gold = q(self.gold)
        coverage = self._run(f"SELECT data_note FROM {gold}.vw_data_coverage", [])[1]
        radius = self._run(f"SELECT location_name, radius_miles, radius_status FROM {gold}.vw_operating_radius_setting", [])[1]
        return ([f"{r[0]}." for r in coverage]
                + [f"{name}: {miles:g} mile radius ({status.lower()})." for name, miles, status in radius]
                + ["The demo business and its transactions are synthetic; market counts are public data."])

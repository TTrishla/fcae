"""Shared fixtures: generate raw data and run bronze, silver, gold into a temp folder.

Tests never touch data/raw or data/warehouse. The Census zip file in
data/reference is reused (downloaded once if missing).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pytest

from data.synthetic.generator.run import generate_all
from pipelines.bronze import loader
from pipelines.common.config import Settings, client_database, load_clients, load_settings
from pipelines.gold import build as gold
from pipelines.silver import build as silver


@pytest.fixture(scope="session")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    root = tmp_path_factory.mktemp("fcae")
    return load_settings(raw_root=root / "raw", warehouse_dir=root / "warehouse", exports_dir=root / "exports")


@pytest.fixture(scope="session")
def clients(settings: Settings) -> dict[str, dict]:
    return {c["client_id"]: c for c in load_clients(settings)}


@pytest.fixture(scope="session")
def foodhub(clients) -> dict[str, Any]:
    return clients["demo_foodhub"]


@pytest.fixture(scope="session")
def generated(settings: Settings) -> dict[str, dict[str, int]]:
    return generate_all(settings)


@pytest.fixture(scope="session")
def bronze_run(settings: Settings, generated):
    return loader.run(settings)


@pytest.fixture(scope="session")
def silver_run(settings: Settings, bronze_run):
    return silver.run(settings)


@pytest.fixture(scope="session")
def gold_run(settings: Settings, silver_run):
    return gold.run(settings)


@pytest.fixture()
def db(settings: Settings, foodhub):
    def query(sql: str, params: list | None = None) -> list[tuple]:
        con = duckdb.connect(str(client_database(settings, foodhub)), read_only=True)
        try:
            return con.execute(sql, params or []).fetchall()
        finally:
            con.close()
    return query


def raw_file(settings: Settings, client: dict, source_system: str) -> Path:
    files = loader.source_files(settings, client, source_system)
    assert len(files) == 1, files
    return files[0]

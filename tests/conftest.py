"""Shared fixtures: generate both clients and load bronze into a temp folder.

Tests never touch data/raw or data/warehouse.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from data.synthetic.generator.run import generate_all
from pipelines.bronze import loader
from pipelines.common.config import Settings, load_clients, load_settings


@pytest.fixture(scope="session")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    root = tmp_path_factory.mktemp("fcae")
    return load_settings(raw_root=root / "raw", warehouse=root / "warehouse" / "fcae.duckdb")


@pytest.fixture(scope="session")
def clients(settings: Settings) -> dict[str, dict]:
    return {c["client_id"]: c for c in load_clients(settings)}


@pytest.fixture(scope="session")
def generated(settings: Settings) -> dict[str, dict[str, int]]:
    return generate_all(settings)


@pytest.fixture(scope="session")
def first_load(settings: Settings, generated) -> tuple[str, list[loader.FileResult]]:
    return loader.run(settings)


def raw_file(settings: Settings, client: dict, source_system: str) -> Path:
    source = next(s for s in client["sources"] if s["source_system"] == source_system)
    files = list(loader.source_files(settings, client["client_id"], source))
    assert len(files) == 1, files
    return files[0]

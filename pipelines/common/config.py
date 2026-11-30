"""Load pipeline and client configs. All paths come from config/pipeline.yaml."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_CONFIG = REPO_ROOT / "config" / "pipeline.yaml"


@dataclass(frozen=True)
class Settings:
    repo_root: Path
    raw_root: Path
    warehouse: Path
    clients_dir: Path
    bronze_schema: str
    ops_schema: str


def _resolve(root: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


def load_settings(
    config_path: Path = PIPELINE_CONFIG,
    raw_root: Path | None = None,
    warehouse: Path | None = None,
) -> Settings:
    """Read pipeline.yaml. raw_root / warehouse overrides are used by tests."""
    cfg = yaml.safe_load(config_path.read_text())
    paths = cfg["paths"]
    return Settings(
        repo_root=REPO_ROOT,
        raw_root=raw_root or _resolve(REPO_ROOT, paths["raw_root"]),
        warehouse=warehouse or _resolve(REPO_ROOT, paths["warehouse"]),
        clients_dir=_resolve(REPO_ROOT, paths["clients_dir"]),
        bronze_schema=cfg["bronze"]["schema"],
        ops_schema=cfg["bronze"]["ops_schema"],
    )


def load_clients(settings: Settings) -> list[dict[str, Any]]:
    """Every client config in clients_dir, sorted by client_id."""
    clients = [yaml.safe_load(p.read_text()) for p in sorted(settings.clients_dir.glob("*.yaml"))]
    return sorted(clients, key=lambda c: c["client_id"])

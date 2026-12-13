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
    warehouse_dir: Path
    reference_dir: Path
    exports_dir: Path
    clients_dir: Path
    sql_dir: Path
    reference: dict[str, Any]
    upload_check: dict[str, Any]
    static_site: dict[str, Any]
    contact: dict[str, Any]


def _resolve(root: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


def load_settings(
    config_path: Path = PIPELINE_CONFIG,
    raw_root: Path | None = None,
    warehouse_dir: Path | None = None,
    exports_dir: Path | None = None,
) -> Settings:
    """Read pipeline.yaml. raw_root / warehouse_dir overrides are used by tests."""
    cfg = yaml.safe_load(config_path.read_text())
    paths = cfg["paths"]
    return Settings(
        repo_root=REPO_ROOT,
        raw_root=raw_root or _resolve(REPO_ROOT, paths["raw_root"]),
        warehouse_dir=warehouse_dir or _resolve(REPO_ROOT, paths["warehouse_dir"]),
        reference_dir=_resolve(REPO_ROOT, paths["reference_dir"]),
        exports_dir=exports_dir or _resolve(REPO_ROOT, paths["exports_dir"]),
        clients_dir=_resolve(REPO_ROOT, paths["clients_dir"]),
        sql_dir=_resolve(REPO_ROOT, paths["sql_dir"]),
        reference=cfg.get("reference", {}),
        upload_check=cfg.get("upload_check", {}),
        static_site=cfg.get("static_site", {}),
        contact=cfg.get("contact", {}),
    )


def load_clients(settings: Settings) -> list[dict[str, Any]]:
    """Every client config in clients_dir, sorted by client_id."""
    clients = [yaml.safe_load(p.read_text()) for p in sorted(settings.clients_dir.glob("*.yaml"))]
    return sorted(clients, key=lambda c: c["client_id"])


def active_clients(settings: Settings, only: str | None = None) -> list[dict[str, Any]]:
    """Clients with status: active (parked clients stop at raw)."""
    return [c for c in load_clients(settings)
            if c.get("status") == "active" and (only is None or c["client_id"] == only)]


def client_database(settings: Settings, client: dict[str, Any]) -> Path:
    return settings.warehouse_dir / f"{client['warehouse']['database']}.duckdb"


def schema(client: dict[str, Any], layer: str) -> str:
    return client["warehouse"]["schemas"][layer]


def gold_export_dir(settings: Settings, client: dict[str, Any]) -> Path:
    """Parquet copy of a client's gold layer: <exports_dir>/<database>/gold/<table>.parquet."""
    return settings.exports_dir / client["warehouse"]["database"] / "gold"


def home_story_file(settings: Settings, client: dict[str, Any]) -> Path:
    """Home page story facts and map points: <exports_dir>/<database>/website/home_story.json."""
    return website_export_file(settings, client).parent / "home_story.json"


def website_export_file(settings: Settings, client: dict[str, Any]) -> Path:
    """Data Foundation summary for the website: <exports_dir>/<database>/website/foundation_summary.json."""
    return settings.exports_dir / client["warehouse"]["database"] / "website" / "foundation_summary.json"

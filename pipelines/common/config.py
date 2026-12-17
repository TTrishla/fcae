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


VALUE_BASES = ("customer", "transaction", "project")  # the unit of ARC and CD (docs/build/step-03-...)


def client_segments(client: dict[str, Any]) -> list[dict[str, Any]]:
    """The client's customer segments in order: segment, label, value_basis.

    From the `segments` section; without one, the segment names the channel mapping produces (value basis
    customer). Any names and any number of segments; a project basis needs silver.project_id_column.
    """
    configured = client.get("segments")
    if not configured:
        names = dict.fromkeys(client.get("silver", {}).get("customer_segment_by_channel", {}).values())
        configured = [{"segment": n} for n in names]
    out, seen = [], set()
    for s in configured:
        name = str(s["segment"]).strip().lower()
        basis = str(s.get("value_basis", "customer")).lower()
        if not name or name in seen:
            raise ValueError(f"segments: segment names must be unique and not empty ({name!r})")
        if basis not in VALUE_BASES:
            raise ValueError(f"segments: {name}: value_basis must be one of {list(VALUE_BASES)}, not {basis!r}")
        if basis == "project" and not client.get("silver", {}).get("project_id_column"):
            raise ValueError(f"segments: {name}: value_basis project needs silver.project_id_column")
        seen.add(name)
        out.append({"segment": name, "label": s.get("label") or name.upper(), "value_basis": basis})
    return out


def operating_radius_file(settings: Settings, client: dict[str, Any]) -> Path:
    """The analyst's confirmed operating radius per location: <clients_dir>/<client_id>_operating_radius.csv."""
    return settings.clients_dir / f"{client['client_id']}_operating_radius.csv"


def operating_radius(settings: Settings, client: dict[str, Any]) -> dict[str, float]:
    """Confirmed radius (miles) per location name, from the radius file (columns location_name, radius_miles).
    Empty when the file does not exist yet: gold then uses the suggested radius (the 85% band edge)."""
    import csv
    path = operating_radius_file(settings, client)
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows or not {"location_name", "radius_miles"} <= set(rows[0]):
        raise ValueError(f"{path.name}: needs the columns location_name and radius_miles")
    names = [loc["location_name"] for loc in client["client_locations"]]
    radius: dict[str, float] = {}
    for row in rows:
        name = row["location_name"].strip()
        if name not in names:
            raise ValueError(f"{path.name}: {name!r} is not a location in the client config ({names})")
        if name in radius:
            raise ValueError(f"{path.name}: {name!r} appears twice")
        try:
            miles = float(row["radius_miles"])
        except ValueError:
            raise ValueError(f"{path.name}: {name}: radius_miles must be a number") from None
        if miles <= 0:
            raise ValueError(f"{path.name}: {name}: radius_miles must be positive")
        radius[name] = miles
    missing = [n for n in names if n not in radius]
    if missing:
        raise ValueError(f"{path.name}: every location needs a radius; missing {missing}")
    return radius

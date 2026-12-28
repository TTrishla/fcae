"""Settings (config/pipeline.yaml) and client configs (config/clients/*.yaml), plus the locations derived from them."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_CONFIG = REPO_ROOT / "config" / "pipeline.yaml"
Section = dict[str, Any]


@dataclass(frozen=True)
class Settings:
    """Folders are absolute. The dict fields are pipeline.yaml sections of the same name, empty when missing."""
    repo_root: Path
    raw_root: Path
    warehouse_dir: Path
    reference_dir: Path
    exports_dir: Path
    clients_dir: Path
    sql_dir: Path
    reference: Section = field(default_factory=dict)
    upload_check: Section = field(default_factory=dict)
    static_site: Section = field(default_factory=dict)
    contact: Section = field(default_factory=dict)


def load_settings(config_path: Path = PIPELINE_CONFIG, **folders: Path | None) -> Settings:
    """Settings from a pipeline.yaml. A folder given by name (raw_root=...) replaces the configured one, so tests and
    trial runs can write somewhere else."""
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    configured = config.pop("paths")
    if unknown := set(folders) - set(configured):
        raise TypeError(f"load_settings: no such folder in {config_path.name}: {sorted(unknown)}")
    chosen = configured | {name: folder for name, folder in folders.items() if folder is not None}
    # joining an absolute path to REPO_ROOT gives that absolute path
    return Settings(repo_root=REPO_ROOT, **{name: REPO_ROOT / folder for name, folder in chosen.items()}, **config)


def load_clients(settings: Settings) -> list[Section]:
    """All client configs, active or parked, in client_id order."""
    configs = (yaml.safe_load(f.read_text(encoding="utf-8")) for f in settings.clients_dir.glob("*.yaml"))
    return sorted(configs, key=lambda config: config["client_id"])


def active_clients(settings: Settings, only: str | None = None) -> list[Section]:
    """The clients the pipeline builds (status: active), or just the one named. Parked clients stop at raw files."""
    building = [client for client in load_clients(settings) if client.get("status") == "active"]
    return building if only is None else [client for client in building if client["client_id"] == only]


def schema(client: Section, layer: str) -> str:
    return client["warehouse"]["schemas"][layer]


def client_database(settings: Settings, client: Section) -> Path:
    """Each client has a database file of its own."""
    return settings.warehouse_dir / (client["warehouse"]["database"] + ".duckdb")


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

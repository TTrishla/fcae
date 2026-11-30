"""Download the US Census ZCTA Gazetteer (zip code center points) once.

Used to put a latitude/longitude on every address at zip level.
Usage: python -m pipelines.reference.zip_centroids
"""
from __future__ import annotations

import io
import urllib.request
import zipfile
from pathlib import Path

from pipelines.common.config import Settings, load_settings


def zip_centroid_file(settings: Settings) -> Path:
    return settings.reference_dir / settings.reference["zip_centroids"]["file"]


def ensure_zip_centroids(settings: Settings) -> Path:
    """Return the local gazetteer file, downloading it if missing."""
    target = zip_centroid_file(settings)
    if target.exists():
        return target
    cfg = settings.reference["zip_centroids"]
    with urllib.request.urlopen(cfg["url"], timeout=60) as resp:  # noqa: S310 - fixed public URL from config
        payload = resp.read()
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        data = zf.read(cfg["file"])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def main() -> None:
    print(ensure_zip_centroids(load_settings()))


if __name__ == "__main__":
    main()

"""Zip code center points: the US Census Gazetteer, which puts every address on the map at zip code level.

Downloaded once into the reference folder. Usage: python -m pipelines.reference.zip_centroids
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from pipelines.common.config import Settings, load_settings


def zip_centroid_file(settings: Settings) -> Path:
    return settings.reference_dir / settings.reference["zip_centroids"]["file"]


def ensure_zip_centroids(settings: Settings) -> Path:
    """The local file, downloaded first when it is not there. It only gets its name once complete, so an interrupted
    download is never mistaken for the real file."""
    wanted = zip_centroid_file(settings)
    if not wanted.exists():
        wanted.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=wanted.parent) as folder:
            archive = Path(folder) / "gazetteer.zip"
            with urlopen(settings.reference["zip_centroids"]["url"], timeout=60) as answer, archive.open("wb") as out:
                shutil.copyfileobj(answer, out)
            with ZipFile(archive) as zipped:
                Path(zipped.extract(wanted.name, folder)).replace(wanted)
    return wanted


if __name__ == "__main__":
    print(ensure_zip_centroids(load_settings()))

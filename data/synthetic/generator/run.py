"""Generate raw files for every client in config/clients/.

Usage: python -m data.synthetic.generator.run [--client CLIENT_ID]
"""
from __future__ import annotations

import argparse
import importlib
from pathlib import Path
from typing import Any

from pipelines.common.config import Settings, load_clients, load_settings


def generate_client(client: dict[str, Any], raw_root: Path) -> dict[str, int]:
    module = importlib.import_module(f"data.synthetic.generator.{client['generator']['module']}")
    return module.generate(client, raw_root)


def generate_all(settings: Settings, only: str | None = None) -> dict[str, dict[str, int]]:
    results = {}
    for client in load_clients(settings):
        if only and client["client_id"] != only:
            continue
        results[client["client_id"]] = generate_client(client, settings.raw_root)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", help="only this client_id")
    args = parser.parse_args()
    settings = load_settings()
    for client_id, counts in generate_all(settings, args.client).items():
        print(f"{client_id}: " + ", ".join(f"{s}={n}" for s, n in counts.items()))


if __name__ == "__main__":
    main()

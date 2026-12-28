"""Write the raw files of the demo clients. Each client config names the generator module that invents its data.

Usage: python -m data.synthetic.generator.run [--client CLIENT_ID]
"""
from __future__ import annotations

from importlib import import_module

from pipelines.common.config import Settings, load_clients, load_settings
from pipelines.common.warehouse import requested_client

RowCounts = dict[str, int]   # source -> rows


def generate_all(settings: Settings, only: str | None = None) -> dict[str, RowCounts]:
    """Every client's raw files, parked clients included, or just one client's."""
    return {client["client_id"]: import_module(f"{__package__}.{client['generator']['module']}").generate(
                client, settings.raw_root)
            for client in load_clients(settings) if only in (None, client["client_id"])}


if __name__ == "__main__":
    for name, rows in generate_all(load_settings(), requested_client(__doc__)).items():
        print(name, *(f"{source}: {count}" for source, count in rows.items()), sep="\n  ")

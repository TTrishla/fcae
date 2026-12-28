"""Putting generated files in the raw folder, with a manifest that says which flaws were planted and where.

The manifest is the answer key: tests compare what the pipeline finds with what is known to be there.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

Row = dict[str, Any]


def csv_file(rows: list[Row]) -> bytes:
    """The rows as CSV; the keys of the first row are the header."""
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return text.getvalue().encode("utf-8")


def land(file: Path, content: bytes) -> None:
    """Write a raw file once. What has landed never changes: other content for the same name is an error."""
    if file.exists():
        if file.read_bytes() != content:
            raise FileExistsError(f"{file} already holds different data. Raw files are never overwritten: use a new "
                                  "load date, or delete the raw folder to start over")
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)


class Landing:
    """One client's raw folder for one load date: collects sources and planted flaws, then writes them."""

    def __init__(self, client: dict[str, Any], raw_root: Path, flaws: dict[str, str]) -> None:
        self.client, self.folder, self.flaws = client, raw_root / client["client_id"], flaws
        self.sources: dict[str, list[Row]] = {}
        self.planted: dict[str, list[Row]] = defaultdict(list)

    def add(self, source: str, rows: list[Row]) -> None:
        self.sources[source] = rows

    def plant(self, flaw: str, source: str, row: int, **more: Any) -> None:
        """Record that a data row (counted from 1, without the header) has a flaw."""
        if flaw not in self.flaws:
            raise KeyError(f"no description for the flaw {flaw!r}")
        self.planted[flaw].append({"source": source, "row": row, **more})

    def write(self) -> dict[str, int]:
        """Write every source and the manifest. Returns the rows per source."""
        load_date, files = self.client["generator"]["load_date"], {}
        for source, rows in self.sources.items():
            file, content = self.folder / source / load_date / f"{source}_{load_date}.csv", csv_file(rows)
            land(file, content)
            files[source] = {"file": str(file.relative_to(self.folder)), "rows": len(rows),
                             "sha256": hashlib.sha256(content).hexdigest()}
        manifest = {
            "client_id": self.client["client_id"], "seed": self.client["generator"]["seed"], "load_date": load_date,
            "row_numbering": "1-based data rows, header excluded; matches bronze _file_row_number",
            "files": {source: files[source] for source in sorted(files)},
            "problems": [{"type": flaw, "description": self.flaws[flaw], "count": len(self.planted[flaw]),
                          "rows": sorted(self.planted[flaw], key=lambda at: (at["source"], at["row"]))}
                         for flaw in sorted(self.flaws)],
        }
        land(self.folder / "_manifest.json", (json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
        return {source: len(rows) for source, rows in self.sources.items()}

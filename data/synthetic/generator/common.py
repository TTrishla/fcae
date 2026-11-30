"""Shared helpers for the synthetic data generators.

Everything here is deterministic given a seed: same seed, same bytes.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable, Sequence

from faker import Faker
from openpyxl import Workbook

# Real US zip codes and their city, per demo region.
NE_OHIO_ZIPS: dict[str, str] = {
    "44102": "Cleveland", "44103": "Cleveland", "44105": "Cleveland", "44106": "Cleveland",
    "44109": "Cleveland", "44111": "Cleveland", "44113": "Cleveland", "44114": "Cleveland",
    "44115": "Cleveland", "44120": "Cleveland", "44135": "Cleveland", "44107": "Lakewood",
    "44118": "Cleveland Heights", "44122": "Beachwood", "44124": "Lyndhurst", "44129": "Parma",
    "44134": "Parma", "44136": "Strongsville", "44139": "Solon", "44140": "Bay Village",
    "44145": "Westlake", "44117": "Euclid", "44060": "Mentor", "44035": "Elyria",
    "44052": "Lorain", "44256": "Medina", "44236": "Hudson", "44240": "Kent",
    "44221": "Cuyahoga Falls", "44302": "Akron", "44303": "Akron", "44310": "Akron",
    "44313": "Akron", "44320": "Akron",
}

SEATTLE_ZIPS: dict[str, str] = {
    "98103": "Seattle", "98107": "Seattle", "98117": "Seattle", "98105": "Seattle",
    "98115": "Seattle", "98109": "Seattle", "98119": "Seattle", "98199": "Seattle",
    "98102": "Seattle", "98112": "Seattle", "98122": "Seattle", "98125": "Seattle",
    "98133": "Seattle", "98177": "Seattle", "98144": "Seattle", "98118": "Seattle",
    "98116": "Seattle", "98126": "Seattle", "98106": "Seattle", "98108": "Seattle",
    "98155": "Shoreline", "98020": "Edmonds", "98004": "Bellevue", "98033": "Kirkland",
    "98052": "Redmond", "98036": "Lynnwood",
}

FIXED_ZIP_TIME = (2020, 1, 1, 0, 0, 0)
FIXED_DOC_TIME = "2020-01-01T00:00:00Z"


def make_rng(seed: int) -> random.Random:
    return random.Random(seed)


def make_faker(seed: int) -> Faker:
    fake = Faker("en_US")
    fake.seed_instance(seed)
    return fake


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def daterange(start: date, end: date) -> Iterable[date]:
    for n in range((end - start).days + 1):
        yield start + timedelta(days=n)


def weighted_choice(rng: random.Random, weights: dict[Any, float]) -> Any:
    keys = list(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys], k=1)[0]


def money(value: float) -> str:
    return f"{value:.2f}"


def money_text(value: float, dollar: bool = True) -> str:
    """'$1,234.50' style, as old POS systems export amounts."""
    text = f"{abs(value):,.2f}"
    sign = "-" if value < 0 else ""
    return f"{sign}${text}" if dollar else f"{sign}{text}"


# ---------------------------------------------------------------- file writing

def csv_bytes(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return buf.getvalue().encode("utf-8")


def xlsx_bytes(sheet: str, header: Sequence[str], rows: Iterable[Sequence[Any]]) -> bytes:
    """Write an xlsx with fixed timestamps so the bytes are reproducible."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(list(header))
    for row in rows:
        ws.append(list(row))
    raw = io.BytesIO()
    wb.save(raw)
    return _normalize_xlsx(raw.getvalue())


def _normalize_xlsx(data: bytes) -> bytes:
    """Rewrite the zip with fixed entry times and fixed document dates."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in sorted(src.namelist()):
            content = src.read(name)
            if name == "docProps/core.xml":
                text = content.decode("utf-8")
                text = re.sub(r"(<dcterms:(created|modified)[^>]*>)[^<]*(</dcterms:\2>)",
                              rf"\g<1>{FIXED_DOC_TIME}\g<3>", text)
                content = text.encode("utf-8")
            info = zipfile.ZipInfo(name, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            dst.writestr(info, content)
    return out.getvalue()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def land_file(path: Path, data: bytes) -> str:
    """Write a raw file. Raw is immutable: an existing file is never changed.

    Returns 'written', or 'unchanged' if an identical file is already there.
    Raises if a different file already exists at that path.
    """
    if path.exists():
        if sha256_bytes(path.read_bytes()) == sha256_bytes(data):
            return "unchanged"
        raise FileExistsError(f"Raw file already landed with different content: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return "written"


def raw_path(raw_root: Path, client_id: str, source: str, load_date: str, filename: str) -> Path:
    return raw_root / client_id / source / load_date / filename


# ---------------------------------------------------------------- manifest

@dataclass
class Manifest:
    """Ground truth for every injected data problem."""
    client_id: str
    seed: int
    load_date: str
    descriptions: dict[str, str] = field(default_factory=dict)
    rows: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)
    files: dict[str, dict[str, Any]] = field(default_factory=dict)

    def describe(self, problem: str, description: str) -> None:
        self.descriptions[problem] = description
        self.rows.setdefault(problem, [])

    def add_row(self, problem: str, source: str, row: int, **extra: Any) -> None:
        if problem not in self.descriptions:
            raise KeyError(f"Problem type not described: {problem}")
        self.rows[problem].append({"source": source, "row": row, **extra})

    def set_count(self, problem: str, count: int, detail: Any = None) -> None:
        """For problems that are not row-level (e.g. schema drift)."""
        self.counts[problem] = count
        if detail is not None:
            self.details[problem] = detail

    def add_file(self, source: str, path: Path, rows: int, sha256: str, relative_to: Path) -> None:
        self.files[source] = {"file": str(path.relative_to(relative_to)), "rows": rows, "sha256": sha256}

    def to_bytes(self) -> bytes:
        problems = []
        for problem in sorted(self.descriptions):
            rows = sorted(self.rows[problem], key=lambda r: (r["source"], r["row"]))
            entry: dict[str, Any] = {
                "type": problem,
                "description": self.descriptions[problem],
                "count": self.counts.get(problem, len(rows)),
                "rows": rows,
            }
            if problem in self.details:
                entry["detail"] = self.details[problem]
            problems.append(entry)
        doc = {
            "client_id": self.client_id,
            "seed": self.seed,
            "load_date": self.load_date,
            "row_numbering": "1-based data rows, header excluded; matches bronze _file_row_number",
            "files": dict(sorted(self.files.items())),
            "problems": problems,
        }
        return (json.dumps(doc, indent=2) + "\n").encode("utf-8")

"""House rules for every report, checked in the report code itself (Superset builders and the public site)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT_CODE = sorted((ROOT / "reporting" / "superset").glob("build_*.py")) + [ROOT / "website" / "static_site.py",
                                                                              ROOT / "website" / "static" / "reports.js"]


def test_charts_are_vertical_columns() -> None:
    """Agreed: vertical columns, never horizontal bars."""
    offenders = [f"{p.name}:{n}" for p in REPORT_CODE for n, line in enumerate(p.read_text().splitlines(), 1)
                 if re.search(r"""["']orientation["']\s*:\s*["']horizontal""", line)]
    assert not offenders, offenders


def test_website_checks_have_make_targets() -> None:
    """The browser check and the Superset filter check can be rerun with make."""
    makefile = (ROOT / "Makefile").read_text()
    assert "website-check:" in makefile and "scripts/check_website.mjs" in makefile
    assert "superset-check:" in makefile and "check_dashboards.py" in makefile


def test_no_horizontal_bar_type() -> None:
    """The public site has no horizontal bar chart type either."""
    offenders = [f"{p.name}:{n}" for p in REPORT_CODE for n, line in enumerate(p.read_text().splitlines(), 1)
                 if re.search(r"""["']type["']\s*:\s*["']hbar["']|\bhbar\s*\(""", line)]
    assert not offenders, offenders


INTERNAL_WORDS = ["strategy approval form", "IQR", "agreed with you", "Referral current customer\", \"",
                  "CD %", "(NAICS code)", "tagged Referral"]


def test_no_internal_notes_in_client_text() -> None:
    """Client-facing text uses plain words: no working notes, statistics shorthand or internal tags."""
    offenders = [f"{p.name}:{n}: {w}" for p in REPORT_CODE for n, line in enumerate(p.read_text().splitlines(), 1)
                 for w in INTERNAL_WORDS if w in line and not line.lstrip().startswith(("#", "//", '"""'))]
    assert not offenders, offenders

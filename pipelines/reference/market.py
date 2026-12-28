"""Download the public market data for Industry Analysis and Expansion Blueprint, once.

US Census public files (no key needed), cut down to what the active clients use and saved as Parquet in
<reference_dir>/market/ (never committed):

- zbp.parquet: businesses per zip code and industry, per year, with the zip code's city (ZIP Code Business Patterns)
- acs_income.parquet: households by income per zip code area (American Community Survey, table B19001)
- economic_census.parquet: wholesale businesses, sales and employees for the US, states and metro areas
- susb.parquet: firms and sales by business size, per state and industry (Statistics of US Businesses)
- acs_profile.parquet: who lives in each zip code area: median income, home value, owners, age, household size
  (American Community Survey), for personas

Figures no script can download (BLS spending, food hub survey) are in config/reference/industry_figures.yaml.
Usage: python -m pipelines.reference.market [--force]
"""
from __future__ import annotations

import argparse
import json
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import duckdb
import yaml

from pipelines.common.config import Settings, active_clients, load_settings

TIMEOUT = 300


def market_dir(settings: Settings) -> Path:
    return settings.reference_dir / settings.reference["market"]["dir"]


def market_file(settings: Settings, name: str) -> Path:
    return market_dir(settings) / f"{name}.parquet"


def figures(settings: Settings) -> dict[str, Any]:
    return yaml.safe_load((settings.repo_root / settings.reference["market"]["figures"]).read_text())


def client_naics(settings: Settings) -> dict[str, set[str]]:
    """Industries the active clients need: target businesses and competitors (ZIP Code Business Patterns),
    and competitor types (Economic Census, Statistics of US Businesses)."""
    zbp: set[str] = set()
    types: set[str] = set()
    for client in active_clients(settings):
        market = client.get("market")
        if not market:
            continue
        # every segment's business entries (any segment name from the config; household entries have no naics)
        zbp |= {t["naics"] for entries in market["target_market"].values() for t in entries if t.get("naics")}
        zbp.add(market["competitors"]["zbp_naics"])
        zbp |= {t["naics"] for kind in market.get("partners", {}).values() for t in kind}
        types |= {t["naics"] for t in market["competitors"]["types"]}
    return {"zbp": zbp, "types": types}


def download(url: str, target: Path) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": "fcae-reference-download"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp, target.open("wb") as out:  # noqa: S310 - config URL
        while chunk := resp.read(1 << 20):
            out.write(chunk)
    return target


def extract(archive: Path, member: str, into: Path) -> Path:
    with zipfile.ZipFile(archive) as zf:
        zf.extract(member, into)
    return into / member


def sql_list(values: set[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in sorted(values))


def copy_out(con: duckdb.DuckDBPyConnection, select: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    con.execute(f"COPY ({select}) TO '{str(tmp).replace(chr(39), chr(39) * 2)}' (FORMAT parquet)")
    tmp.replace(target)


def path_sql(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def build_zbp(settings: Settings, con: duckdb.DuckDBPyConnection, work: Path, naics: set[str]) -> None:
    """ZBP detail files name a 6-digit industry '445110' and a 4-digit one '4244//'; stored without slashes."""
    cfg = settings.reference["market"]["zbp"]
    selects = []
    for year in cfg["years"]:
        yy = f"{year % 100:02d}"
        archive = download(cfg["url"].format(year=year, yy=yy), work / f"zbp{yy}.zip")
        text = extract(archive, cfg["file"].format(year=year, yy=yy), work)
        selects.append(f"""
            SELECT {int(year)} AS year, zip AS zip_code, city, stabbr AS state, rtrim(naics, '/') AS naics,
                   CAST(est AS INTEGER) AS businesses
            FROM read_csv({path_sql(text)}, header = true, all_varchar = true)
            WHERE rtrim(naics, '/') IN ({sql_list(naics)})""")
    copy_out(con, " UNION ALL ".join(selects), market_file(settings, "zbp"))


def build_acs(settings: Settings, con: duckdb.DuckDBPyConnection, work: Path) -> None:
    cfg = settings.reference["market"]["acs_income"]
    dat = download(cfg["url"], work / "acs_b19001.dat")
    columns = ", ".join(f"CAST(B19001_E{n:03d} AS INTEGER) AS B19001_E{n:03d}" for n in range(1, 18))
    copy_out(con, f"""
        SELECT right(GEO_ID, 5) AS zip_code, {columns}
        FROM read_csv({path_sql(dat)}, delim = '|', header = true, all_varchar = true)
        WHERE GEO_ID LIKE '860Z200US%'""", market_file(settings, "acs_income"))


def acs_profile_tables(settings: Settings) -> list[str]:
    return sorted({col.split("_")[0].lower() for col in settings.reference["market"]["acs_profile"]["columns"].values()})


def build_acs_profile(settings: Settings, con: duckdb.DuckDBPyConnection, work: Path) -> None:
    """One row per zip code area; one ACS summary file per table, joined on the zip code."""
    cfg = settings.reference["market"]["acs_profile"]
    selects = []
    for table in acs_profile_tables(settings):
        dat = download(cfg["url"].format(table=table), work / f"acs_{table}.dat")
        cols = ", ".join(f"CASE WHEN TRY_CAST({col} AS DOUBLE) >= 0 THEN TRY_CAST({col} AS DOUBLE) END AS {name}"
                         for name, col in cfg["columns"].items() if col.split("_")[0].lower() == table)
        selects.append(f"""(SELECT right(GEO_ID, 5) AS zip_code, {cols}
            FROM read_csv({path_sql(dat)}, delim = '|', header = true, all_varchar = true)
            WHERE GEO_ID LIKE '860Z200US%') AS {table}""")
    joined = selects[0] + "".join(f" FULL JOIN {s} USING (zip_code)" for s in selects[1:])
    copy_out(con, f"SELECT * FROM {joined}", market_file(settings, "acs_profile"))


def build_economic_census(settings: Settings, con: duckdb.DuckDBPyConnection, work: Path, types: set[str]) -> None:
    """US (geotype 01), states (02) and metro areas (08). Sales (RCPTOT) are in thousands of dollars;
    a flag in RCPTOT_F means the figure is withheld."""
    cfg = settings.reference["market"]["economic_census"]
    text = extract(download(cfg["url"], work / "ec42.zip"), cfg["file"], work)
    copy_out(con, f"""
        SELECT GEO_ID AS geo_id, GEO_LABEL AS geo_label, "#GEOTYPE" AS geo_type, NAICS2022 AS naics,
               NAICS2022_LABEL AS naics_label, TRY_CAST(ESTAB AS INTEGER) AS businesses,
               CASE WHEN coalesce(RCPTOT_F, '') = '' THEN TRY_CAST(RCPTOT AS DOUBLE) * 1000 END AS sales,
               CASE WHEN coalesce(EMP_F, '') = '' THEN TRY_CAST(EMP AS INTEGER) END AS employees
        FROM read_csv({path_sql(text)}, delim = '|', header = true, all_varchar = true)
        WHERE TYPOP = '00' AND "#GEOTYPE" IN ('01', '02', '08') AND NAICS2022 IN ({sql_list(types)})""",
             market_file(settings, "economic_census"))


def build_susb(settings: Settings, con: duckdb.DuckDBPyConnection, work: Path, types: set[str]) -> None:
    """Receipts (RCPT) are in thousands of dollars."""
    cfg = settings.reference["market"]["susb"]
    raw = download(cfg["url"], work / "susb_raw.txt")
    text = work / "susb.txt"  # a few industry names have Windows-1252 quotes: re-encode to UTF-8
    text.write_text(raw.read_bytes().decode("cp1252", errors="replace"), encoding="utf-8")
    copy_out(con, f"""
        SELECT STATE AS state_code, STATEDSCR AS state_name, NAICS AS naics, NAICSDSCR AS naics_label,
               ENTRSIZE AS size_code, ENTRSIZEDSCR AS size_label, CAST(FIRM AS INTEGER) AS firms,
               CAST(ESTB AS INTEGER) AS businesses, TRY_CAST(RCPT AS DOUBLE) * 1000 AS sales
        FROM read_csv({path_sql(text)}, header = true, all_varchar = true)
        WHERE NAICS IN ({sql_list(types)})""", market_file(settings, "susb"))


def ensure_market_data(settings: Settings, force: bool = False) -> list[Path]:
    """Return the market Parquet files, downloading whichever are missing."""
    naics = client_naics(settings)
    steps = [("zbp", lambda con, w: build_zbp(settings, con, w, naics["zbp"])),
             ("acs_income", lambda con, w: build_acs(settings, con, w)),
             ("economic_census", lambda con, w: build_economic_census(settings, con, w, naics["types"])),
             ("susb", lambda con, w: build_susb(settings, con, w, naics["types"])),
             ("acs_profile", lambda con, w: build_acs_profile(settings, con, w))]
    wanted = {"zbp": naics["zbp"], "acs_income": [], "economic_census": naics["types"], "susb": naics["types"],
              "acs_profile": acs_profile_tables(settings)}
    con = duckdb.connect()
    for name, step in steps:
        path = market_file(settings, name)
        built_for = path.with_suffix(".naics.json")  # the industry codes the file was cut down to
        codes = sorted(set(wanted[name]))
        stale = not built_for.exists() or json.loads(built_for.read_text()) != codes
        if force or not path.exists() or stale:
            with tempfile.TemporaryDirectory() as tmp:
                print(f"  downloading {name}")
                step(con, Path(tmp))
            built_for.write_text(json.dumps(codes))
    return [market_file(settings, name) for name, _ in steps]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="download again even if the files exist")
    for path in ensure_market_data(load_settings(), parser.parse_args().force):
        print(path)


if __name__ == "__main__":
    main()

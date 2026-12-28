"""The strategic approval form (SAF): the decisions a client approves before the final report, and the file it makes.

The website page /approval shows `form()`; the visitor's browser turns the answers into a decisions file, which is
downloaded and never stored here. The team that builds the client's report then runs

    make approval FILE=~/Downloads/demo_foodhub-decisions.yaml

which checks the file and lists every setting to change. It changes nothing itself: the change goes through a reviewed
edit of the client's config, as any other (docs/build/step-04-config-and-deployment.md).
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import duckdb
import yaml

from pipelines.common.config import Settings, client_segments, gold_export_dir, load_clients, load_settings


def exported(settings: Settings, client: dict[str, Any], view: str, columns: str, where: str = "true") -> list[tuple]:
    """Rows of an exported gold view, or none before `make gold`."""
    file = gold_export_dir(settings, client) / f"{view}.parquet"
    return duckdb.execute(f"SELECT {columns} FROM read_parquet(?) WHERE {where}", [str(file)]).fetchall() if file.exists() else []


def form(settings: Settings, client: dict[str, Any]) -> dict[str, Any]:
    """The plan as it stands now: each decision's present value, the choices, and what each city is worth."""
    plan, config = client["expansion"], f"config/clients/{client['client_id']}.yaml"
    miles = float(plan["compare_at"]["miles"])
    worth: dict[str, dict[str, float]] = {}
    for level, city, revenue in exported(settings, client, "vw_expansion_city", "level, city, five_year_revenue",
                                         f"miles = {miles:g} AND NOT is_today"):
        worth.setdefault(level, {})[city] = round(revenue)
    labels = {s["segment"]: s["label"] for s in client_segments(client)}
    radii = exported(settings, client, "vw_operating_radius_setting", "location_name, radius_miles")
    return {
        "client_id": client["client_id"], "client_name": client["display_name"], "city_miles": miles, "worth": worth,
        "years": plan["years"], "levels": [level["level"] for level in client["market"]["benchmark"]["levels"]],
        "cities": [c["city"] for c in plan["cities"]],
        "target_market": [{"segment": labels.get(segment, segment), "types": list(dict.fromkeys(t["type"] for t in types))}
                          for segment, types in client["market"]["target_market"].items()],
        "decisions": {
            **{f"operating_radius: {name}": {"value": radius, "setting":
                                             f"config/clients/{client['client_id']}_operating_radius.csv: {name}"}
               for name, radius in radii},
            "target_market": {"value": "as proposed", "setting": f"{config}: market.target_market"},
            "level": {"value": plan["recommended"]["level"], "setting": f"{config}: expansion.recommended.level"},
            "cities": {"value": [c["city"] for c in plan["cities"] if c.get("chosen")],
                       "setting": f"{config}: expansion.cities (chosen: true)"},
            "goal_revenue": {"value": plan["goal_revenue"], "setting": f"{config}: expansion.goal_revenue"},
        },
    }


def problems(answer: Any, current: dict[str, Any]) -> list[str]:
    """What is wrong with a decisions file. It comes from outside, so nothing in it is taken for granted."""
    if not isinstance(answer, dict) or not isinstance(answer.get("decisions"), dict):
        return ["this is not a decisions file from the strategic approval form"]
    out = [f"{name} is missing" for name in ("approved_by", "approved_on") if not str(answer.get(name) or "").strip()]
    if answer.get("client_id") != current["client_id"]:
        out.append(f"the file is for {answer.get('client_id')!r}, not {current['client_id']!r}")
    given, known = answer["decisions"], current["decisions"]
    out += [f"unknown decision {name!r}" for name in given if name not in known]
    out += [f"{name} has no decision" for name in known if name not in given]
    for name in given.keys() & known.keys():
        item = given[name] if isinstance(given[name], dict) else {}
        value = item.get("value")
        number = isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
        fits = {"target_market": isinstance(value, str) and bool(value.strip()), "level": value in current["levels"],
                "cities": isinstance(value, list) and bool(value) and all(c in current["cities"] for c in value)}
        if not fits.get(name, number):
            out.append(f"{name}: {value!r} is not a possible value")
        elif value != known[name]["value"] and not str(item.get("reason") or "").strip():
            out.append(f"{name}: a change needs a reason")
    return sorted(out)


def changes(answer: dict[str, Any], current: dict[str, Any]) -> list[str]:
    """One line per setting the team has to change."""
    return [f"{known['setting']}\n    now {known['value']} -> approved {answer['decisions'][name]['value']}"
            f"\n    reason: {answer['decisions'][name]['reason']}"
            for name, known in current["decisions"].items() if answer["decisions"][name]["value"] != known["value"]]


def main() -> None:
    parser = argparse.ArgumentParser(description="Check a strategic approval form and list the settings to change.")
    parser.add_argument("file", type=Path)
    try:
        answer = yaml.safe_load(parser.parse_args().file.expanduser().read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise SystemExit(f"The file could not be read ({type(exc).__name__}).") from None
    settings = load_settings()
    wanted = answer.get("client_id") if isinstance(answer, dict) else None
    client = next((c for c in load_clients(settings) if c["client_id"] == wanted), None)
    if client is None or "expansion" not in client:
        raise SystemExit(f"No client {wanted!r} with an expansion plan in config/clients.")
    current = form(settings, client)
    if wrong := problems(answer, current):
        raise SystemExit("Not accepted:\n  " + "\n  ".join(wrong))
    todo = changes(answer, current)
    print(f"{client['display_name']}: approved by {answer['approved_by']} on {answer['approved_on']}")
    print("\n".join([f"{len(todo)} setting(s) to change, then `make gold`:", *(f"  {t}" for t in todo)]) if todo
          else "No changes: the plan was approved as it is.")
    if answer.get("note"):
        print(f"Note from the client: {answer['note']}")


if __name__ == "__main__":
    main()

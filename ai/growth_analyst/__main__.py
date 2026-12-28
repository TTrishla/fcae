"""Ask from the command line: python -m ai.growth_analyst "Where should I grow next?" (add --json for the raw answer)."""
from __future__ import annotations

import argparse
import json

from ai.growth_analyst.agent import ask, explain


def as_text(r: dict) -> str:
    lines = [r["answer"], ""]
    for a in r["actions"]:
        lines += [f"{a['rank']}. {a['title']}", f"   {a['why']}", f"   This week: {a['first_step']}"]
        lines += [f"   - {f['label']}: {f['value']}  [{f['source']}, {f['lookup']} row {f['row']}]" for f in a["figures"]]
        lines.append("")
    lines += [f"Reviewer's open concern: {c}" for c in r["concerns"]] or [
        "The Reviewer approved this plan." if r["reviewed"] else "Not reviewed: the Reviewer did not finish."]
    lines += [f"Caution: {r['caution']}", *r["notes"], "", "Looked up:"]
    lines += [f"  {s['lookup']} {s['agent']}: {s['source']} ({s['detail']}): {s['rows']} rows" for s in r["steps"]]
    u = r["usage"]
    lines.append(f"{r['model']}: {u['input']:,} input, {u['cached']:,} cached, {u['output']:,} output tokens; "
                 f"{u['sent_back']} draft(s) failed the number check; {r['reviews']} review(s)")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = ask(args.question)
    except Exception as exc:  # noqa: BLE001 - a readable message, not a stack trace
        raise SystemExit(explain(exc)) from None
    print(json.dumps(result, indent=2) if args.json else as_text(result))


if __name__ == "__main__":
    main()

"""What the agents hand over, and the check it must pass before anyone sees it.

1. A figure is a pointer (lookup, row, column). The value shown is read from that cell, not typed by the model.
2. Every number in the wording must appear in the data the agent looked up, as the same kind of number: dollars, a
   percentage or a count. A number that is only in the question does not count, nor do words such as "double".
The second check cannot tell whether a real number sits in the wrong sentence; the figures beside it can.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ai.growth_analyst.data import GrowthData, Lookup


MOST_ACTIONS, MOST_FIGURES = 3, 3


class Figure(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(description="What the number is, in 2 to 6 plain words, without the number itself")
    lookup: str = Field(description="The lookup it comes from, e.g. Q2")
    row: int = Field(description="Row number in that lookup, starting at 1")
    column: str


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(description="What you found and why it matters, in one sentence of at most 25 words")
    figures: list[Figure] = Field(description="The one or two figures that support it best")


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(description="The action in at most 8 words, starting with a verb and naming the place, product or customer group")
    why: str = Field(description="Why this comes at this rank, in one sentence of at most 25 words")
    first_step: str = Field(description="One specific thing the owner can do this week, in at most 15 words")
    figures: list[Figure] = Field(description="The one or two figures that support it best")


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(description="The direct answer to the question, in one or two short sentences, at most 35 words")
    actions: list[Action] = Field(description="Ranked, most valuable first; empty if the data cannot answer")
    caution: str = Field(description="The main reason this could be wrong or fall short, in at most 20 words")


CURRENCY = r"US\$|USD|EUR|GBP|[$€£]"
UNITS = {"%": ("%", 1), "percent": ("%", 1), "per cent": ("%", 1), "percentage point": ("%", 1),
         "percentage points": ("%", 1), "pct": ("%", 1), "times": ("x", 1), "x": ("x", 1), "fold": ("x", 1),
         "k": ("", 1e3), "thousand": ("", 1e3), "m": ("", 1e6), "mm": ("", 1e6), "mln": ("", 1e6), "million": ("", 1e6),
         "b": ("", 1e9), "bn": ("", 1e9), "billion": ("", 1e9), "trillion": ("", 1e12)}
UNIT = "|".join(re.escape(u) for u in sorted(UNITS, key=len, reverse=True))
NUMBER = re.compile(rf"(?<![\w.])(?P<currency>{CURRENCY})?\s?(?P<digits>\d[\d,]*(?:\.\d+)?|\.\d+)(?P<power>e\d+)?"
                    rf"(?:[\s-]?(?P<unit>{UNIT})(?!\w))?(?P<after>\s+(?:dollars|euros|out of)\b)?", re.IGNORECASE)
RANGE = re.compile(r"\s*(?:-|–|to|and)\s*", re.IGNORECASE)
# Amounts in words. They cannot be compared with the data, so they pass only when a table says them too.
TEENS = "thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen"
WORDS = re.compile(rf"""\b(?:(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)[\s-](?:times|fold|percent|per\ cent)
    |(?:doubl|tripl|quadrupl|halv)\w*|twice|half|(?:{TEENS}|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)
    |(?:hundred|thousand|million|billion|trillion)s?)\b""", re.IGNORECASE | re.VERBOSE)
SMALL = 12  # plain counts up to this ("the first 3 zip codes", "12 months") need no source


@dataclass(frozen=True)
class Number:
    written: str
    value: float
    tolerance: float   # half a unit of the last digit written: $4.4M may be 4,431,045
    kind: str          # $ | % | x (times) | n (a count or anything else)
    free: bool         # a small plain count, which needs no source


@dataclass
class Known:
    """What the agents have read: every number with its kind, and the amounts tables put in words."""
    numbers: list[tuple[float, str]]
    words: set[str]


def numbers(text: str) -> list[Number]:
    out: list[Number] = []
    matches = list(NUMBER.finditer(text))
    for m, following in zip(matches, [*matches[1:], None]):
        unit, currency = (m["unit"] or "").lower(), m["currency"]
        if following and not unit and following["unit"] and RANGE.fullmatch(text[m.end():following.start()]):
            unit = following["unit"].lower()     # "5 to 9%", "$4-5M": the unit belongs to both
            currency = currency or following["currency"]
        kind, scale = UNITS.get(unit, ("", 1))
        after = (m["after"] or "").lower()
        if currency or "dollars" in after or "euros" in after:
            kind = "$"
        digits = m["digits"].rstrip(",").replace(",", "")
        scale *= float("1" + (m["power"] or "e0"))
        value = float(digits) * scale
        decimals = len(digits.partition(".")[2])
        free = not (kind or unit or after or m["power"] or decimals) and value <= SMALL
        out.append(Number(m[0].strip(), value, 0.5 * 10 ** -decimals * scale, kind or "n", free))
    return out


def in_words(text: str) -> list[str]:
    """Amounts written as words; "4.4 million" is a number, not a word."""
    return [m[0].lower() for m in WORDS.finditer(NUMBER.sub(" ", text))]


def known_values(lookups: list[Lookup], money: set[str]) -> Known:
    known = Known([], set())
    for lookup in lookups:
        for row in lookup.rows:
            for column, cell in zip(lookup.columns, row):
                if isinstance(cell, bool) or cell is None:
                    continue
                if isinstance(cell, (int, float)):
                    known.numbers.append((abs(float(cell)), "$" if column in money else "%" if column.endswith("_pct") else "n"))
                else:
                    known.numbers += [(n.value, n.kind) for n in numbers(str(cell))]
                    known.words |= set(in_words(str(cell)))
    return known


def unsupported(text: str, known: Known) -> list[str]:
    """The numbers in a text that no table supports. A bare number may be a count or dollars, never a percentage."""
    def found(n: Number) -> bool:
        kinds = {"n", "$"} if n.kind == "n" else {n.kind}
        return any(kind in kinds and abs(n.value - value) <= n.tolerance * 1.0001 for value, kind in known.numbers)
    return [n.written for n in numbers(text) if not (n.free or found(n))] + [
        word for word in in_words(text) if word not in known.words]


def show(value: Any, column: str, money: set[str]) -> str:
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if not isinstance(value, (int, float)):
        return str(value)
    if column in money:
        return f"${value:,.0f}"
    if column.endswith("_pct"):
        return f"{value:,.1f}%" if abs(value) >= 1 or value == 0 else f"{float(f'{value:.2g}'):f}".rstrip("0") + "%"
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.1f}"


def row_name(row: list[Any], value: Any) -> str:
    """What the row is about (its first text), so a reader can see that a label fits its figure."""
    return next((cell for cell in row if isinstance(cell, str) and cell != value and len(cell) <= 60), "")


def fill(where: str, figures: list[Figure], lookups: list[Lookup], money: set[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Each figure with the value of its cell, and the pointers that lead nowhere."""
    by_id, filled, problems = {x.id: x for x in lookups}, [], []
    for f in figures:
        source = by_id.get(f.lookup)
        if source is None or not 1 <= f.row <= len(source.rows) or f.column not in source.columns:
            problems.append(f"{where}: no cell {f.lookup} row {f.row} column {f.column}.")
            continue
        value = source.rows[f.row - 1][source.columns.index(f.column)]
        filled.append({"label": f.label, "value": show(value, f.column, money), "source": source.label,
                       "about": row_name(source.rows[f.row - 1], value), "lookup": f.lookup, "row": f.row, "column": f.column})
    if not 1 <= len(figures) <= MOST_FIGURES:
        problems.append(f"{where}: needs one to {MOST_FIGURES} figures.")
    return filled, problems


def cited(figures: list[Figure], lookups: list[Lookup]) -> list[Lookup]:
    """A point's wording may only use numbers from the lookups its own figures point to. The more tables count, the
    likelier it is that a wrong number happens to be in one of them."""
    return [x for x in lookups if x.id in {f.lookup for f in figures}]


def check_text(where: str, text: str, known: Known) -> list[str]:
    bad = unsupported(text, known)
    return [f"{where}: {', '.join(bad)} is not in the lookups you cite here. Use a number from them, with its own "
            "unit ($, %), or leave it out. Do not add up, compare as 'times' or work out numbers. If it is only in the "
            "owner's question, look it up or say it without the number, such as 'your goal'."] if bad else []


def resolve_findings(findings: list[Finding], lookups: list[Lookup], money: set[str]) -> tuple[list[dict[str, Any]], list[str]]:
    out, problems = [], []
    for n, finding in enumerate(findings, 1):
        known = known_values(cited(finding.figures, lookups), money)
        figures, bad = fill(f"Finding {n}", finding.figures, lookups, money)
        problems += bad + check_text(f"Finding {n}", " | ".join([finding.text, *(f.label for f in finding.figures)]), known)
        out.append({"text": finding.text, "figures": figures})
    return out, problems


def resolve_plan(plan: Plan, lookups: list[Lookup], money: set[str]) -> tuple[dict[str, Any], list[str]]:
    known, actions = known_values(lookups, money), []
    problems = check_text("Answer", plan.answer, known) + check_text("Caution", plan.caution, known)
    if not plan.answer.strip() or len(plan.actions) > MOST_ACTIONS:
        problems.append(f"The plan needs an answer and at most {MOST_ACTIONS} actions.")
    for rank, a in enumerate(plan.actions, 1):
        figures, bad = fill(f"Action {rank}", a.figures, lookups, money)
        known = known_values(cited(a.figures, lookups), money)
        problems += bad + check_text(f"Action {rank}", " | ".join([a.title, a.why, a.first_step,
                                                                  *(f.label for f in a.figures)]), known)
        actions.append({"rank": rank, "title": a.title, "why": a.why, "first_step": a.first_step, "figures": figures})
    return {"answer": plan.answer, "actions": actions, "caution": plan.caution}, problems

"""The strategic approval form: it shows the plan as it is, and only a complete file reaches the team."""
from __future__ import annotations

import copy
import json
import re

import pytest

from pipelines.approval import changes, form, problems
from website import server


@pytest.fixture()
def current(settings, foodhub, gold_run) -> dict:
    return form(settings, foodhub)


@pytest.fixture()
def answer(current) -> dict:
    return {"client_id": "demo_foodhub", "approved_by": "Ann", "approved_on": "2026-12-28", "note": "",
            "decisions": {name: {"value": copy.deepcopy(d["value"])} for name, d in current["decisions"].items()}}


def test_form_shows_the_plan_and_the_figures(current, db) -> None:
    assert current["decisions"]["cities"]["value"] == ["Chicago IL", "Detroit MI"]
    total = db("SELECT max(running_total) FROM gold_fcae_foodhub.vw_expansion_path")[0][0]
    worth = current["worth"][current["decisions"]["level"]["value"]]
    assert sum(worth[c] for c in ("Chicago IL", "Detroit MI")) == pytest.approx(float(total), abs=2)
    assert set(current["worth"]) == set(current["levels"]) and set(worth) == set(current["cities"])


def test_approved_as_planned_changes_nothing(answer, current) -> None:
    assert problems(answer, current) == [] and changes(answer, current) == []


def test_a_change_names_the_setting_and_needs_a_reason(answer, current) -> None:
    answer["decisions"]["goal_revenue"] = {"value": 7_000_000}
    assert problems(answer, current) == ["goal_revenue: a change needs a reason"]
    answer["decisions"]["goal_revenue"]["reason"] = "What the bank supports"
    assert problems(answer, current) == []
    line, = changes(answer, current)
    assert "expansion.goal_revenue" in line and "7000000" in line and "bank" in line


@pytest.mark.parametrize("name, value", [("cities", ["Paris"]), ("cities", []), ("level", "Superb"), ("goal_revenue", -1),
                                         ("goal_revenue", "ten"), ("target_market", " "), ("goal_revenue", True)])
def test_impossible_values_are_refused(answer, current, name, value) -> None:
    answer["decisions"][name] = {"value": value, "reason": "x"}
    assert len(problems(answer, current)) == 1


def test_other_files_are_refused(answer, current) -> None:
    for other in (None, [], "x", {"decisions": []}):
        assert problems(other, current)
    assert problems(answer | {"client_id": "demo_spa"}, current) and problems(answer | {"approved_by": " "}, current)
    del answer["decisions"]["level"]
    assert problems(answer, current) == ["level has no decision"]


def test_page_carries_the_plan_safely(monkeypatch) -> None:
    monkeypatch.setattr(server, "approval_form", lambda: {"client_name": "</script><b>x"})
    page = server.render_page("/approval", static=True)
    held = re.search(r'id="saf-data">(.*?)</script>', page, re.DOTALL).group(1)
    assert json.loads(held) == {"client_name": "</script><b>x"} and "check.js" not in page

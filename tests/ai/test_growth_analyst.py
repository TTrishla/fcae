"""Growth Analyst: lookups are read-only and limited, and no number reaches the reader unless it is in the data.
The Gemini API is replaced by scripted replies, so these tests check our code, not the model's judgment."""
from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from langchain_core.language_models import BaseChatModel

from ai.growth_analyst.agent import KEY, AnalystError, Team, api_key, ask, chat_model, explain
from ai.growth_analyst.data import Filter, GrowthData, LookupProblem, load_ai_config
from ai.growth_analyst.plan import Known, Plan, resolve_plan, show, unsupported

CITIES = {"table": "vw_expansion_city", "columns": ["city", "five_year_revenue"], "limit": 3,
          "sort_by": "five_year_revenue", "filters": [{"column": "is_comparison", "operator": "=", "value": "true"}]}


FINDING = {"text": "Chicago is worth the most.",
           "figures": [{"label": "Five-year revenue", "lookup": "Q1", "row": 1, "column": "five_year_revenue"}]}


@pytest.fixture()
def data(settings, gold_run) -> GrowthData:
    data = GrowthData(settings=settings)
    data.config = data.config | {"busy_wait_seconds": 0, "retry_seconds": 0}
    return data


def cities(data: GrowthData):
    return data.look_up(CITIES["table"], CITIES["columns"], [Filter(**f) for f in CITIES["filters"]],
                        CITIES["sort_by"], True, CITIES["limit"])


def plan(answer: str = "Start with Chicago.", column: str = "five_year_revenue", row: int = 1) -> dict[str, Any]:
    return {"answer": answer, "caution": "It is a projection.", "actions": [
        {"title": "Open in Chicago", "why": "It is worth the most.", "first_step": "Call two grocers.",
         "figures": [{"label": "Five-year revenue", "lookup": "Q1", "row": row, "column": column}]}]}


ROLES = {"local": "You are the Local Growth analyst", "expansion": "You are the Expansion analyst",
         "strategist": "You are the Strategist", "reviewer": "You are the Reviewer"}


@pytest.fixture(autouse=True)
def key(monkeypatch) -> None:
    monkeypatch.setenv(KEY, "test-key")


def scripted(**replies: list[list[dict[str, Any]]]) -> tuple[BaseChatModel, dict[str, list[dict]]]:
    """The real Gemini connector whose HTTP calls are answered from a script per agent (they can run at the same
    time); also returns the requests each agent made. An agent without a script submits nothing / approves."""
    seen: dict[str, list[dict]] = {role: [] for role in ROLES}
    default = {"local": [call("submit_findings", {"findings": []})], "reviewer": [call("submit_review", {"concerns": []})],
               "expansion": [call("look_up", CITIES), call("submit_findings", {"findings": [FINDING]})],
               "strategist": [call("submit_plan", plan())]}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = next(r for r, start in ROLES.items() if start in json.dumps(body["systemInstruction"]))
        seen[role].append(body)
        parts = (replies.get(role) or default[role])[len(seen[role]) - 1]
        if isinstance(parts, httpx.Response):
            return parts
        return gemini(parts)
    cfg = load_ai_config() | {"requests_per_minute": 60_000}
    return chat_model(cfg, client_args={"transport": httpx.MockTransport(handler)}), seen


def gemini(parts: list[dict[str, Any]], finish: str = "STOP") -> httpx.Response:
    return httpx.Response(200, json={
        "candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": finish}], "modelVersion": "test",
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "totalTokenCount": 15}})


def call(name: str, arguments: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"functionCall": {"name": name, "args": arguments}, "thoughtSignature": "c2lnbmVk"}]


def say(text: str) -> list[dict[str, Any]]:
    return [{"text": text}]


def returned(request: dict[str, Any]) -> str:
    """What the last tool call gave back to the agent."""
    return json.dumps(request["contents"][-1]["parts"][0]["functionResponse"]["response"])


def test_every_listed_table_can_be_read_and_names_are_hidden(data) -> None:
    for table in data.config["tables"]:
        found = data.look_up(table, [], [], limit=1)
        assert found.rows and not {"client_name", "customer_name"} & set(found.columns), table
    assert "customer_name" not in data.catalogue()


def test_customer_names_do_not_hide_in_other_columns(data, db) -> None:
    """Hiding the column is not enough if a name is repeated in a sentence, such as a persona or a takeaway."""
    names = [n for n, in db("SELECT DISTINCT customer_name FROM gold_fcae_foodhub.dim_customer")]
    assert names
    for table, columns in data.columns.items():
        shown = ", ".join(f'"{c}"' for c in columns)
        text = json.dumps(db(f"SELECT {shown} FROM gold_fcae_foodhub.{table}"), default=str, ensure_ascii=False)
        assert not [n for n in names if n in text], table


def test_lookup_matches_the_database(data, db) -> None:
    expected = db("SELECT city, five_year_revenue FROM gold_fcae_foodhub.vw_expansion_city WHERE is_comparison "
                  "ORDER BY five_year_revenue DESC LIMIT 3")
    assert [tuple(r) for r in cities(data).rows] == [(c, float(v)) for c, v in expected]


@pytest.mark.parametrize("table, columns, filters, sort_by", [
    ("dim_customer", [], [], None),
    ("vw_expansion_city; DROP TABLE x", [], [], None),
    ("vw_expansion_city", ["sum(five_year_revenue)"], [], None),
    ("vw_cross_selling_customer", ["customer_name"], [], None),
    ("vw_expansion_city", ["city"], [Filter(column="1=1 OR city", operator="=", value="x")], None),
    ("vw_expansion_city", ["city"], [], "city; DELETE"),
    ("vw_expansion_city", ["city"], [Filter(column="miles", operator="=", value="far")], None),
])
def test_anything_outside_the_list_is_refused(data, table, columns, filters, sort_by) -> None:
    with pytest.raises(LookupProblem):
        data.look_up(table, columns, filters, sort_by)
    assert data.lookups == []


def test_visitors_read_lookups_in_plain_words(data) -> None:
    assert cities(data).description == "cities compared on the same basis; sorted by five year revenue, highest first"
    filters = [Filter(column="is_today", operator="!=", value="true"), Filter(column="miles", operator="<=", value="30"),
               Filter(column="growth_pct", operator=">", value="1")]
    assert data.look_up("vw_expansion_city", ["city"], filters).description == \
        "not your area today; miles at most 30; growth (%) above 1"
    assert data.look_up("vw_revenue_per_customer", [], [Filter(column="segment_name", operator="=", value="b2b")]
                        ).description == "segment is business customers"
    yes_no = {c for cols in data.columns.values() for c, kind in cols.items() if kind == "BOOLEAN"}
    assert yes_no == set(data.config["yes_no"])


def test_filter_values_are_data_and_rows_are_capped(data) -> None:
    trick = Filter(column="city", operator="=", value="x' OR '1'='1")
    assert data.look_up("vw_expansion_city", ["city"], [trick]).rows == []
    assert len(data.look_up("vw_expansion_city", ["city"], [], limit=10_000).rows) == data.config["max_rows"]


KNOWN = Known([(4431044.81, "$"), (14596.9, "$"), (13.4, "%"), (44060.0, "n"), (0.87, "%"), (190.0, "n")], {"half"})


@pytest.mark.parametrize("text", [
    "$4.4M over five years", "$4,431,045", "$4.4MM", "4.4 million dollars", "$14.6K in 44060", "about 13%",
    "the first 3 zip codes", "13.4 percent", "13 per cent", "0.87%", "no numbers", "1 in 190 businesses",
    "half of them", "a five-year plan", "12 months"])
def test_numbers_in_the_data_are_accepted(text) -> None:
    assert unsupported(text, KNOWN) == []


@pytest.mark.parametrize("text", [
    "$4.5M", "5% more", "$9 each", "87 shops", "5 billion", "11 mln", "9e6", "10x more", "10 times the revenue", "9 pct",
    "12 percentage points", "3 out of 4", "5 to 13%", "double your sales", "ninety percent", "five million dollars",
    "five times what you earn", "USD99M", "EUR99", "$.5M", ".5M", "$44,060", "$13", "44,060%", "13 shops", "in 2031"])
def test_numbers_not_in_the_data_are_refused(text) -> None:
    assert unsupported(text, KNOWN), text


def test_figures_are_filled_in_from_the_cell(data) -> None:
    value = cities(data).rows[0][1]

    def resolve(draft: dict[str, Any]) -> tuple[dict, list[str]]:
        return resolve_plan(Plan(**draft), data.lookups, set(data.config["money_columns"]))
    result, problems = resolve(plan())
    figure = result["actions"][0]["figures"][0]
    assert problems == [] and figure["value"] == f"${value:,.0f}" and figure["about"] == "Chicago IL"
    crowded = plan()
    crowded["actions"] *= 4
    assert resolve(crowded)[1] and resolve(plan(answer=" "))[1]
    for bad in (plan(column="profit"), plan(row=99), plan(answer="You will make $123.4M.")):
        assert resolve(bad)[1]


def test_a_point_only_uses_numbers_from_the_lookups_it_cites(data) -> None:
    cities(data)
    goal = data.look_up("vw_expansion_path", ["goal_revenue"], [], limit=1)
    draft, money = plan(), set(data.config["money_columns"])
    draft["actions"][0]["why"] = "It helps to reach $10M."
    assert resolve_plan(Plan(**draft), data.lookups, money)[1]
    draft["actions"][0]["figures"].append({"label": "Goal", "lookup": goal.id, "row": 1, "column": "goal_revenue"})
    assert resolve_plan(Plan(**draft), data.lookups, money)[1] == []


def test_figure_formats() -> None:
    assert show(1234.5, "potential", {"potential"}) == "$1,234"
    assert show(42.51, "attach_rate_pct", set()) == "42.5%" and show(0.00101, "share_pct", set()) == "0.001%"
    assert show(None, "x", set()) == "none" and show(7.0, "customers", set()) == "7"


def test_team_hands_over_and_a_made_up_number_is_sent_back(data) -> None:
    model, seen = scripted(strategist=[call("submit_plan", plan("Chicago brings $99M.")), call("submit_plan", plan())])
    result = ask("Where should I grow next?", data, model)
    assert {role: len(r) for role, r in seen.items()} == {"local": 1, "expansion": 2, "strategist": 2, "reviewer": 1}
    assert "Chicago is worth the most." in json.dumps(seen["strategist"][0]["contents"])  # the finding was handed over
    assert "Problem" in returned(seen["strategist"][1]) and "$99M" in returned(seen["strategist"][1])
    assert seen["strategist"][1]["contents"][-2]["parts"][0]["thoughtSignature"] == "c2lnbmVk"  # Gemini needs it back
    assert result["answer"] == "Start with Chicago." and result["concerns"] == [] and result["usage"]["sent_back"] == 1
    assert [(s["lookup"], s["agent"]) for s in result["steps"]] == [("Q1", "Expansion analyst")]
    assert "36 months" in " ".join(result["notes"])


def test_specialists_only_read_their_own_tables(data) -> None:
    model, seen = scripted(local=[call("look_up", CITIES), call("submit_findings", {"findings": []})])
    ask("Where?", data, model)
    assert "Unknown table" in returned(seen["local"][1])
    assert "vw_expansion_city" not in json.dumps(seen["local"][0]["systemInstruction"])
    tables = {t for s in data.config["specialists"].values() for t in s["tables"]}
    assert tables == set(data.config["tables"])  # every table belongs to an analyst


def test_reviewer_sends_the_plan_back_once_then_concerns_are_shown(data) -> None:
    concern = call("submit_review", {"concerns": ["The goal is not reached; say so."]})
    model, seen = scripted(strategist=[call("submit_plan", plan())] * 2, reviewer=[concern, concern])
    result = ask("Where?", data, model)
    assert "The goal is not reached" in json.dumps(seen["strategist"][1]["contents"])
    assert result["reviews"] == 2 and result["concerns"] == ["The goal is not reached; say so."]


def test_reviewer_concerns_pass_the_number_check_too(data) -> None:
    model, seen = scripted(reviewer=[call("submit_review", {"concerns": ["It is only $77M."]}),
                                      call("submit_review", {"concerns": []})])
    assert ask("Where?", data, model)["concerns"] == [] and len(seen["reviewer"]) == 2


def test_one_analyst_failing_is_reported_and_both_failing_stops(data) -> None:
    chat = [say("Just trust me: $5M.")] * 2
    result = ask("Where?", data, scripted(local=chat)[0])
    assert "Local Growth analyst did not finish" in result["notes"][0]
    model, seen = scripted(local=chat, expansion=chat)
    with pytest.raises(AnalystError):
        ask("Where?", data, model)
    assert not seen["strategist"]


def test_unchecked_answers_and_bad_questions_are_refused(data) -> None:
    model, seen = scripted(strategist=[say("Just trust me: $5M.")] * 2)
    with pytest.raises(AnalystError):
        ask("Where?", data, model)
    for question in (" ", "x" * 501):
        with pytest.raises(AnalystError):
            ask(question, data, model)
    assert len(seen["strategist"]) == 2  # reminded once to use the tool, then stopped
    assert "submit_plan" in json.dumps(seen["strategist"][1]["contents"][-1])


def test_turn_limit_stops_an_agent(data) -> None:
    model, seen = scripted(strategist=[call("look_up", CITIES) for n in range(40)])
    with pytest.raises(AnalystError):
        ask("Where?", data, model)
    assert len(seen["strategist"]) == data.config["max_turns"]


def test_wrong_tool_input_and_unknown_tools_go_back_to_the_agent(data) -> None:
    model, seen = scripted(strategist=[call("submit_plan", {"answer": "Chicago."}), call("drop_table", {}),
                                       call("submit_plan", plan())])
    assert ask("Where?", data, model)["answer"] == "Start with Chicago."
    assert "Problem" in returned(seen["strategist"][1]) and "no tool called" in returned(seen["strategist"][2])


def test_a_cut_off_reply_runs_no_tools(data) -> None:
    model, _ = scripted(strategist=[gemini(call("submit_plan", plan()), finish="MAX_TOKENS")])
    with pytest.raises(AnalystError, match="cut off"):
        ask("Where?", data, model)


def test_key_comes_from_the_environment_or_env_file(monkeypatch, tmp_path) -> None:
    assert api_key() == "test-key"
    monkeypatch.delenv(KEY)
    monkeypatch.setattr("ai.growth_analyst.agent.REPO_ROOT", tmp_path)
    with pytest.raises(AnalystError, match="not connected"):
        api_key()
    (tmp_path / ".env").write_text(f"# local\n{KEY}='abc'\n")
    assert api_key() == "abc"


@pytest.mark.parametrize("status, name, expected", [
    (429, "RESOURCE_EXHAUSTED", "quota"), (403, "PERMISSION_DENIED", "refused the key"),
    (404, "NOT_FOUND", "not available"), (400, "INVALID_ARGUMENT", "did not accept")])
def test_api_errors_are_readable_and_hide_details(data, status, name, expected) -> None:
    refused = httpx.Response(status, json={"error": {"code": status, "message": "private detail", "status": name}})
    model, _ = scripted(local=[refused] * 9, expansion=[refused] * 9)
    with pytest.raises(Exception) as caught:
        ask("Where?", data, model)
    assert isinstance(caught.value, AnalystError) is (status == 429)  # the hosted page shows AnalystError as it is
    assert expected in explain(caught.value) and "private detail" not in explain(caught.value)


def error(status: int) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": status, "message": "x", "status": "UNAVAILABLE"}})


def test_a_number_from_the_question_is_not_a_fact(data) -> None:
    made_up = call("submit_plan", plan("Yes, you will make $99M in Chicago."))
    result = ask("Will I make $99M?", data, scripted(strategist=[made_up, call("submit_plan", plan())])[0])
    assert result["answer"] == "Start with Chicago." and result["usage"]["sent_back"] == 1


def test_a_busy_model_or_a_garbled_reply_gets_another_try(data) -> None:
    garbled = gemini([], finish="MALFORMED_FUNCTION_CALL")
    model, seen = scripted(strategist=[error(503), call("submit_plan", plan())],
                           reviewer=[garbled, call("submit_review", {"concerns": []})])
    result = ask("Where?", data, model)
    assert result["reviewed"] and len(seen["strategist"]) == len(seen["reviewer"]) == 2


def test_a_hiccup_halfway_does_not_lose_the_work(data) -> None:
    model, seen = scripted(expansion=[call("look_up", CITIES), error(503), call("submit_findings", {"findings": [FINDING]})])
    result = ask("Where?", data, model)
    assert len(seen["expansion"]) == 3 and len(result["steps"]) == 1   # it did not look everything up again


def test_backup_models_take_over_and_are_named(data) -> None:
    busy, _ = scripted(**{role: [error(503)] * 9 for role in ROLES})
    working, _ = scripted()
    team = Team(data, {"first": busy, "second": working})
    state = team.graph().invoke({"question": "Where?"})
    assert state["reviewed"] and {entry["model"] for entry in state["log"]} == {"second"}


def test_a_plan_survives_when_the_review_or_revision_fails(data) -> None:
    result = ask("Where?", data, scripted(reviewer=[error(503)] * 9)[0])
    assert result["answer"] == "Start with Chicago." and result["reviewed"] is False
    concern = call("submit_review", {"concerns": ["Say that the goal is not reached."]})
    result = ask("Where?", data, scripted(strategist=[call("submit_plan", plan()), *[error(503)] * 9], reviewer=[concern])[0])
    assert result["answer"] == "Start with Chicago." and result["concerns"] == ["Say that the goal is not reached."]


def test_everything_busy_or_out_of_time_says_so(data) -> None:
    with pytest.raises(AnalystError, match="overloaded"):
        ask("Where?", data, scripted(local=[error(503)] * 9, expansion=[error(503)] * 9)[0])
    data.config["question_minutes"] = 0
    with pytest.raises(AnalystError, match="out of time"):
        ask("Where?", data, scripted()[0])


def test_errors_shown_to_people_hide_details() -> None:
    assert "secret" not in explain(RuntimeError("secret path"))

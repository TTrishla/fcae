"""Home page story: every fact comes from the gold views, and the page shows those numbers."""
from __future__ import annotations

import json
import re

from pipelines.common.config import home_story_file
from website.story.home import PAGES, render

G = "gold_fcae_foodhub"
NUMBERS = ["lines_received", "sources", "clean_lines", "customers", "categories", "years", "revenue_12m",
           "half_miles", "reach_miles", "b2b_customers", "b2c_customers", "current_customers", "new_customers",
           "previous_customers", "competitors", "market_dollars", "median_food_hub", "times_smaller",
           "home_potential", "goal", "goal_share_pct", "five_year_total", "city_1", "city_2",
           *(f"year_{k}" for k in range(1, 6)), *(f"{s}_ideal_{x}" for s in ("b2b", "b2c") for x in ("miles", "times"))]
TEXTS = ["city_1_name", "city_2_name", "strategic_1", "acquisition_1",
         *(f"{s}_ideal_{x}" for s in ("b2b", "b2c") for x in ("month", "category", "type"))]


def story(settings, foodhub) -> dict:
    return json.loads(home_story_file(settings, foodhub).read_text())


def test_every_fact_is_there(gold_run, settings, foodhub) -> None:
    facts = story(settings, foodhub)["facts"]
    for key in NUMBERS:
        assert isinstance(facts.get(key), (int, float)), key
    for key in TEXTS:
        assert isinstance(facts.get(key), str) and facts[key], key


def test_facts_match_their_views(gold_run, settings, foodhub, db) -> None:
    facts = story(settings, foodhub)["facts"]
    status = dict(db(f"SELECT customer_status, count(*) FROM {G}.vw_customer_new_vs_repeat GROUP BY 1"))
    assert (facts["current_customers"], facts["new_customers"], facts["previous_customers"]) == \
        (status["Current"], status["New"], status["Previous"])
    assert facts["current_customers"] + facts["new_customers"] + facts["previous_customers"] == facts["customers"]
    assert facts["b2b_customers"] + facts["b2c_customers"] == facts["customers"]
    path = db(f"SELECT max(running_total), max(goal_reached_year) FROM {G}.vw_expansion_path")[0]
    assert abs(facts["five_year_total"] - path[0]) < 0.01 and facts.get("goal_year") == path[1]
    assert facts["year_5"] == facts["five_year_total"]
    assert len(story(settings, foodhub)["points"]) == facts["customers"]


def test_home_page_shows_the_facts(gold_run, settings, foodhub) -> None:
    data = story(settings, foodhub)
    facts, page = data["facts"], whole(data, "https://example.com/book")
    assert page.count('class="scene') == 10 and "{" + "{" not in page
    for key in ("customers", "lines_received", "competitors", "previous_customers"):
        assert f'data-to="{facts[key]:g}"' in page or f"{int(facts[key])}" in page, key
    assert f"${facts['home_potential']:,.0f}" in page and data["client_name"] in page
    assert 'href="/check"' in page and 'href="/data-foundation"' in page
    assert page.count("https://example.com/book") == 1  # Book a call: the Data Foundation step
    assert "Book a call" not in whole(data, "")  # hidden while no booking page is set
    assert "javascript" not in whole(data, "javascript:alert(1)")


def whole(data: dict, book_url: str = "") -> str:
    """Every story page, one after the other."""
    return "".join(render(data, book_url, key) for key, *_ in PAGES)


def test_one_page_per_product_with_back_and_next(gold_run, settings, foodhub) -> None:
    data = story(settings, foodhub)
    scenes = {key: re.findall(r'<section class="scene[^"]*" id="(\w+)"', render(data, "", key)) for key, *_ in PAGES}
    assert scenes == {"home": ["s1", "s2", "s3"], "data-foundation": ["s4"], "customer-atlas": ["s5", "s5b"],
                      "industry": ["s6"], "expansion": ["s7", "s8"], "your-turn": ["s9"]}
    home = render(data, "", "home")
    assert 'href="/story/data-foundation">Data Foundation solves this →' in home and "← Back" not in home
    atlas = render(data, "", "customer-atlas")
    assert '<a class="prev" href="/story/data-foundation">← Back</a>' in atlas
    assert '<a class="next" href="/story/industry">Next: Industry Analysis →</a>' in atlas
    assert 'href="/story/customer-atlas" class="cur done" aria-current="page"' in atlas
    end = render(data, "", "your-turn")
    assert 'class="next"' not in end and '<a class="prev" href="/story/expansion">' in end
    assert "Pause" not in home and "position:sticky" not in home  # no scroll-driven animation


def test_chapters_two_and_three_link_to_their_charts(gold_run, settings, foodhub) -> None:
    from website.story.home import CHARTS
    page = whole(story(settings, foodhub))
    assert "Then we build your ideal customer persona." in page
    assert "A persona of who they are, so you know exactly who to look for next." in page
    for sid, (back, links) in CHARTS.items():
        section = page.split(f'id="{sid}"', 1)[1].split('class="scene', 1)[0]
        for _, path in links:
            assert f'href="{path}?story={back}"' in section, (sid, path)
        assert f'id="{back}"' in page  # the scene the report returns to exists
    end = page.split('id="s9"', 1)[1]
    assert 'href="/data-foundation">See the full report</a>' in end


def test_last_page_asks_for_an_email(gold_run, settings, foodhub) -> None:
    data = story(settings, foodhub)
    end = render(data, "https://example.com/book", "your-turn", "thakurta@mail.uc.edu")
    assert 'href="mailto:thakurta@mail.uc.edu?subject=FCAE%3A%20my%20use%20case">thakurta@mail.uc.edu</a>' in end
    assert "send us an email with your use case" in end and "Book a call" not in end
    assert "mailto" not in render(data, "", "your-turn", "")  # no address set: nothing shown
    assert "mailto" not in render(data, "", "your-turn", "x@y\"><script>")  # only a real address
    assert settings.contact["email"] == "thakurta@mail.uc.edu"


def test_rabbit_shows_the_approval_form_only_at_the_end(gold_run, settings, foodhub) -> None:
    """The small rabbit in the corner of the last scene says the plan is agreed on a form before the final
    reports; no other page carries it."""
    data = story(settings, foodhub)
    end = render(data, "", "your-turn")
    assert end.count('data-role="helper"') == 1
    assert "Strategic approval form" in end
    assert "Before we build your final reports, we agree the plan together on this form." in end
    for key, *_ in PAGES[:-1]:
        assert 'data-role="helper"' not in render(data, "", key)

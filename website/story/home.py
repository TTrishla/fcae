"""The story told in an illustrated town, one page per step: Home (the problem), then one page for each product
(Data Foundation, Customer Atlas, Industry Analysis, Expansion Blueprint), then Your turn. Each scene fades in
once as it comes into view and then stays still; the visitor moves on with Back / Next.

Every number comes from the gold export home_story.json (sql/gold/story_views.sql, written by make gold);
this module only formats and draws. render(story, book_url) returns the whole page.
"""
from __future__ import annotations

import html
import math
import random
import re
from typing import Any

from website.story import rabbit
from website.story.town import (BLUE, GROUND, H, RED, W, boxes, cloud, cold_truck, house, link, road, school, shop,
                                sky, small_wholesaler, tag, tree, truck, park, warehouse)

GOLD, GREEN = "#B45309", "#15803D"
WORDS = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven", 8: "Eight", 9: "Nine"}


class Facts:
    """The story's numbers and words (home_story.json), with the formats the story uses."""

    def __init__(self, story: dict[str, Any], book_url: str = "", email: str = "") -> None:
        self.facts, self.points = story["facts"], story["points"]
        self.name, self.city = story["client_name"], story.get("city", "")
        self.radius = story.get("radius_miles")
        self.book_url = book_url if book_url.startswith("https://") else ""  # only a real booking page
        self.email = email if re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", email or "") else ""  # only a real address

    def n(self, key: str) -> float:
        return float(self.facts[key])

    def i(self, key: str) -> int:
        return int(round(self.n(key)))

    def t(self, key: str) -> str:
        return html.escape(str(self.facts[key]))

    def money(self, key: str) -> str:
        return f"${self.n(key):,.0f}"

    def millions(self, key: str, digits: int = 2) -> float:
        return round(self.n(key) / 1e6, digits)

    def city_name(self, k: int) -> str:
        return html.escape(str(self.facts[f"city_{k}_name"]).rsplit(" ", 1)[0])  # "Chicago IL" -> "Chicago"

    def write_to_us(self) -> str:
        """The last page's ask: email us your use case, or nothing while no address is set (contact.email)."""
        if not self.email:
            return ""
        e = html.escape(self.email)
        return (f'<p class="mail">Tell us what you want to solve: send us an email with your use case at '
                f'<a href="mailto:{e}?subject=FCAE%3A%20my%20use%20case">{e}</a></p>')

    def book(self, cls: str = "btn line") -> str:
        """The Book a call button, or nothing while no booking page is set (contact.booking_url)."""
        if not self.book_url:
            return ""
        return (f'<a class="{cls}" href="{html.escape(self.book_url)}" target="_blank" rel="noopener noreferrer">Book a call'
                '<span class="visually-hidden"> (opens in a new tab)</span></a>')


def A(inner: str, at: float, kind: str = "rise", off: float | None = None, style: str = "") -> str:
    """Wrap an SVG piece so it animates in when the scene's scroll progress passes `at`."""
    o = f' data-off="{off}"' if off is not None else ""
    s = f' style="{style}"' if style else ""
    return f'<g class="a {kind}" data-at="{at}"{o}{s}>{inner}</g>'


def H_(tag_: str, inner: str, at: float, kind: str = "up", extra: str = "") -> str:
    return f'<{tag_} class="a {kind}" data-at="{at}" {extra}>{inner}</{tag_}>'


def count(to: float, pre: str = "", suf: str = "", dec: int = 0) -> str:
    return f'<span class="count" data-to="{to}" data-pre="{pre}" data-suf="{suf}" data-dec="{dec}">{pre}0{suf}</span>'


def art(body: str, label: str, top="#BFE3F5", bottom="#FDF2F8", extra_defs="") -> str:
    return (f'<svg class="art" viewBox="0 0 {W} {H}" role="img" aria-label="{label}" preserveAspectRatio="xMidYMax meet">'
            f'{extra_defs}{sky(top, bottom)}{body}</svg>')


def num(n: str, label: str, at: float, colour="") -> str:
    c = f' style="color:{colour}"' if colour else ""
    return H_("div", f'<div class="num"{c}>{n}</div><div class="numlab">{label}</div>', at)


def text(kicker: str, title: str, lede: str = "", at=(0.0, 0.0, 0.05), dark=False) -> str:
    d = " dark" if dark else ""
    out = H_("div", kicker, at[0], "up", f'class-x="1"').replace('class="a up"', f'class="a up kicker{d}"')
    out += H_("h2", title, at[1], "up").replace('class="a up"', f'class="a up mid{d}"')
    if lede:
        out += H_("p", lede, at[2], "up").replace('class="a up"', f'class="a up lede{d}"')
    return out


# Chapters 2 and 3: each scene links to its charts in the report, and the report links back to the scene
# after it (website/layout.html shows "Back to the story" when it is opened with ?story=<scene id>).
CHARTS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "s5": ("s5b", [("Where your customers are", "/customer-atlas/where"), ("How far they are", "/customer-atlas/radius"),
                   ("Who keeps buying", "/customer-atlas")]),
    "s5b": ("s6", [("Your ideal customers", "/customer-atlas/personas")]),
    "s6": ("s7", [("Your competitors", "/industry"), ("Your share of the market", "/industry/share"),
                  ("Industry standard", "/industry/standard"), ("Room to grow at home", "/industry/penetration")]),
}
# The story page (and scene) a report returns to, and how "Back to the story" names it. Paths have no leading
# slash: website/layout.html puts the site address in front.
STORY_BACK = {"s5b": ("story/customer-atlas#s5b", "your ideal customers"), "s6": ("story/industry#s6", "the industry"),
              "s7": ("story/expansion#s7", "expansion")}


def charts(sid: str, dark: bool = False) -> str:
    """The scene's "See the chart" links; each opens the report page and remembers which scene comes next."""
    back, links = CHARTS[sid]
    items = "".join(f'<a class="chartlink" data-story="{back}" href="{path}?story={back}">{label} →</a>' for label, path in links)
    d = " dark" if dark else ""
    return H_("div", f'<span>See the {"chart" if len(links) == 1 else "charts"}:</span>{items}', .04, "up").replace(
        'class="a up"', f'class="a up charts{d}"')


def scene(sid: str, vh: int, inner: str, bg: str = "#fff", cls: str = "") -> str:
    """One scene: a full-screen panel (vh is kept from the scroll version and no longer used)."""
    return (f'<section class="scene {cls}" id="{sid}" style="background:{bg}">'
            f'<div class="pin">{inner}</div></section>')


# ---------------------------------------------------------------- scenes
def s1(f: Facts) -> str:
    distant = f'<g transform="translate(372,262) scale(.38)">{road()}{warehouse(260)}{house(40)}{house(140, "#BFDBFE", "#2563EB")}' \
              f'{shop(500, "GREEN BASKET", "#BBF7D0")}{shop(640, "TRATTORIA", "#FED7AA", awning="#16A34A")}{school(780)}{park(960)}</g>'
    hills = f'<path d="M0,{GROUND+20} Q300,{GROUND-50} 600,{GROUND} T{W},{GROUND-10} V{H} H0 Z" fill="#BBF7D0"/>'
    left = f'<g style="transform:translateX(calc(var(--p) * -760px))">{cloud(300, 250, 3.2)}{cloud(120, 120, 1.6)}</g>'
    right = f'<g style="transform:translateX(calc(var(--p) * 760px))">{cloud(640, 230, 3.4)}{cloud(900, 110, 1.5)}</g>'
    far = f'<g style="transform:translateY(calc(var(--p) * 30px))">{hills}</g>'
    body = far + A(distant, 0.25, "fade") + left + right
    t = (H_("div", "For small businesses", 0, "up").replace('class="a up"', 'class="a up kicker"')
         + H_("h1", "You know your customers by name.", 0, "up").replace('class="a up"', 'class="a up big"')
         + H_("h1", "Do you know where the next thousand are?", 0.35, "up").replace('class="a up"', 'class="a up big blue"')
         + H_("p", "Follow one small business, from a messy spreadsheet to a growth plan with dollar figures.", 0.5, "up").replace('class="a up"', 'class="a up lede"'))
    cue = '<div class="cue-truck a fade" data-at="0" data-off="0.6">' \
          '<svg width="70" height="40" viewBox="0 0 110 60">' + truck(0).replace(f"translate(0,{GROUND+44})", "translate(4,48)") + '</svg><span>scroll</span></div>'
    return scene("s1", 220, f'<div class="txt">{t}</div>' + art(body, "Clouds part to show a small town in the distance", "#A5DBF0", "#FCE7F3") + cue,
                 "linear-gradient(180deg,#E0F2FE,#fff)")


def s2(f: Facts) -> str:
    b = cloud(120, 70) + cloud(520, 50, 1.2) + cloud(950, 90, .9)
    b += A(road(), 0.02, "draw")
    b += A(warehouse(260), 0.18, "rise")
    b += A(house(40, tag="household"), 0.34, "pop") + A(house(140, "#BFDBFE", "#2563EB", tag="household"), 0.40, "pop")
    b += A(shop(500, "GREEN BASKET", "#BBF7D0"), 0.52, "pop") + A(shop(640, "TRATTORIA", "#FED7AA", awning="#16A34A"), 0.58, "pop")
    b += A(school(780), 0.64, "pop") + A(park(960), 0.70, "pop")
    b += A(f'<text x="560" y="{GROUND+22}" text-anchor="middle" font-size="12" fill="#fff">grocer · restaurant · school (business customers)</text>', 0.66, "fade")
    b += f'<g style="transform:translateX(calc(min(1, max(0, (var(--p) - .72) * 4)) * 1000px - 1000px))">{truck(1040)}</g>'
    t = text("Meet the business", f"This is {html.escape(f.name)}, in {html.escape(f.city)}.",
             "It buys from local farms and delivers to grocers, restaurants and schools, and to families at home.", (0, 0, .05))
    t += '<div class="nums">' + num(count(f.i("customers")), "customers", .2) + num(count(f.i("years")), "years of sales", .6) + num(count(f.i("revenue_12m"), "$"), "revenue, last 12 months", .86) + "</div>"
    t += H_("div", "A demo business.", .2, "fade").replace('class="a fade"', 'class="a fade small"')
    return scene("s2", 320, f'<div class="txt">{t}</div>' + art(b, "The town builds itself: road, warehouse, houses, shops, school, park, truck"))


def town_static(lit=False, truck_x=None, wh=None) -> str:
    b = road() + (wh or warehouse(260))
    b += house(40, lit=lit, tag="household") + house(140, "#BFDBFE", "#2563EB", tag="household")
    b += shop(500, "GREEN BASKET", "#BBF7D0", lit=lit) + shop(640, "TRATTORIA", "#FED7AA", lit=lit, awning="#16A34A")
    b += school(780, lit=lit) + park(960)
    if truck_x is not None:
        b += truck(truck_x)
    return b


PAPERS = [(-150, -200, -20, False), (-60, -250, 15, True), (40, -190, -10, False), (130, -260, 25, False), (220, -200, -30, True),
          (-230, -270, 10, False), (300, -250, -12, False), (-10, -300, 35, False), (380, -190, 18, False), (-300, -190, -25, False),
          (160, -320, -8, False), (460, -280, 22, False)]


def paper(x, y, r, red) -> str:
    c = RED if red else "#0F172A"
    return (f'<g transform="translate({x},{y}) rotate({r})"><rect x="-13" y="-17" width="26" height="34" fill="#fff" stroke="{c}" stroke-width="2"/>'
            + "".join(f'<line x1="-8" y1="{-9+i*6}" x2="8" y2="{-9+i*6}" stroke="{c}" stroke-width="1.2"/>' for i in range(4)) + "</g>")


def s3(f: Facts) -> str:
    b = cloud(120, 70) + cloud(520, 50, 1.2) + cloud(950, 90, .9)
    b += town_static()
    b += f'<rect width="{W}" height="{H}" fill="#64748B" style="opacity:calc(min(1, var(--p) * 2) * .35)"/>'
    wx, wy = 355, GROUND - 120
    for i, (dx, dy, r, red) in enumerate(PAPERS):
        x, y = wx + dx, wy + dy + 130
        b += A(paper(x, y, r, red), round(.12 + i * .045, 3), "fly", style=f"--fx:{-dx}px;--fy:{-dy - 130}px")
    b += A(tag(wx - 60 + 10, wy - 60, "duplicate", RED), .74, "pop") + A(tag(wx + 220, wy - 40, "no street address", RED), .8, "pop")
    t = text("The starting point", f"{f.i('lines_received'):,} invoice lines. {WORDS.get(f.i('sources'), f.i('sources'))} systems. Nobody has time.",
             "Names typed two ways, addresses half filled in, a refund that looks like a sale. This is where most plans stop.", (0, 0, .5))
    t += '<div class="nums">' + num(count(f.i("lines_received")), "invoice lines", .3) + num(str(f.i("sources")), "systems", .55) + "</div>"
    return scene("s3", 260, f'<div class="txt">{t}</div>' + art(b, "Invoices fly out of the warehouse; two turn red", "#CBD5E1", "#F1F5F9"), "#F8FAFC")


def s4(f: Facts) -> str:
    rows = [("Green Basket Grocers", "44113", "B2B", "Produce"), ("Lakeview School", "44107", "B2B", "Dairy & Eggs"),
            ("J. Patel", "44107", "B2C", "Bakery"), ("Trattoria Roma", "44102", "B2B", "Meat & Poultry"),
            ("M. Okafor", "44120", "B2C", "Pantry"), ("Eastside Food Bank", "44103", "B2B", "Prepared Foods")]
    cols = [0, 130, 182, 250]
    sh = ('<g transform="translate(40,40)"><rect width="384" height="250" rx="10" fill="#fff" stroke="#0F172A" stroke-width="2"/>'
          '<rect width="384" height="34" rx="10" fill="#1D4ED8"/><rect y="20" width="384" height="14" fill="#1D4ED8"/>'
          + "".join(f'<text x="{14+cx}" y="22" font-size="11" font-weight="700" fill="#fff">{n}</text>' for n, cx in zip(["Customer", "Zip", "Segment", "Category"], cols)))
    for i, r in enumerate(rows):
        ry = 34 + i * 36
        row = (f'<rect y="{ry}" width="384" height="36" fill="{"#EFF6FF" if i % 2 else "#fff"}"/>'
               + "".join(f'<text x="{14+cx}" y="{ry+23}" font-size="11" fill="#0F172A">{v}</text>' for v, cx in zip(r, cols))
               + f'<circle cx="362" cy="{ry+18}" r="9" fill="#16A34A"/><text x="362" y="{ry+22}" text-anchor="middle" font-size="11" fill="#fff" font-weight="800">✓</text>')
        sh += A(row, round(.08 + i * .07, 3), "slide")
    sh += "</g>"
    crates = boxes(690)
    parts = re.findall(r'<g transform="translate\([^"]*\)">.*?</g>', crates)
    b = cloud(700, 60) + cloud(1030, 90, .8) + road() + A(sh, 0, "fade") + warehouse(470)
    for i, p in enumerate(parts):
        b += A(p, round(.55 + i * .05, 3), "drop")
    b += A(f'<text x="830" y="{GROUND+22}" text-anchor="middle" font-size="12" fill="#fff">{f.i("categories")} product categories, sorted</text>', .8, "fade")
    t = text("Chapter 1 · Data Foundation", "First, we make the data something you can trust.",
             "Every line checked, every customer counted once, every product in its place.", (0, 0, .05))
    t += '<div class="nums">' + num(count(f.i("clean_lines")), "clean lines", .3) + num(count(f.i("customers")), "customers, counted once", .45) + num(count(f.i("categories")), "product categories", .8) + "</div>"
    t += H_("div", '<b>Is your data ready? Find out in seconds.</b><span class="btns"><a class="btn solid" href="/check">Check your data</a>'
            + f.book() + '</span>', .88, "up").replace('class="a up"', 'class="a up ctabox"')
    return scene("s4", 280, f'<div class="txt">{t}</div>' + art(b, "Rows fill a tidy sheet with ticks; six crates drop beside the warehouse"))


def s5(f: Facts) -> str:
    pts = [list(p) for p in f.points]
    half, reach = f.n("half_miles"), f.n("reach_miles")
    clat, clon = pts[0][2], pts[0][3]
    S, cx, cy, w, h = 5.2, 250, 150, 500, 430
    mx = lambda lon: cx + (lon - clon) * 69 * math.cos(math.radians(clat)) * S
    my = lambda lat: cy - (lat - clat) * 69 * S
    base = cy - 22
    shore = " ".join(f"{x},{base - 6 + 6*math.sin(x/45):.0f}" for x in range(0, w + 1, 20))
    m = (f'<svg class="map" viewBox="0 0 {w} {h}" role="img" aria-label="Customers around the warehouse">'
         f'<rect width="{w}" height="{h}" fill="#ECFCCB"/><polygon points="0,0 {w},0 {" ".join(reversed(shore.split()))}" fill="#93C5FD"/>'
         '<text x="30" y="34" font-size="15" font-style="italic" font-weight="600" fill="#1E3A8A">Lake Erie</text>'
         f'<path d="M0,{cy+70} C150,{cy+40} 300,{cy+120} {w},{cy+80}" stroke="#fff" stroke-width="7" fill="none"/>'
         f'<path d="M{cx-60},{h} C{cx-40},{cy+80} {cx+10},{cy+40} {cx},{cy}" stroke="#fff" stroke-width="7" fill="none"/>')
    m += A(f'<circle cx="{cx}" cy="{cy}" r="{reach*S}" fill="#1D4ED8" fill-opacity=".07" stroke="#1D4ED8" stroke-width="2" stroke-dasharray="7 6"/>'
           f'<rect x="{cx+reach*S*.71-30}" y="{cy+reach*S*.71-30}" width="62" height="20" rx="10" fill="#fff"/><text x="{cx+reach*S*.71+1}" y="{cy+reach*S*.71-16}" text-anchor="middle" font-size="12" font-weight="700" fill="#1E3A8A">{reach:g} mi</text>', .58, "ring")
    m += A(f'<circle cx="{cx}" cy="{cy}" r="{half*S}" fill="#1D4ED8" fill-opacity=".12" stroke="#1D4ED8" stroke-width="2.5"/>'
           f'<rect x="{cx+half*S*.71-4}" y="{cy+half*S*.71-2}" width="62" height="20" rx="10" fill="#fff"/><text x="{cx+half*S*.71+27}" y="{cy+half*S*.71+12}" text-anchor="middle" font-size="12" font-weight="700" fill="#1E3A8A">{half:g} mi</text>', .46, "ring")
    dots = ""
    random.shuffle(pts)
    for i, (lat, lon, *_, seg, status) in enumerate(pts):
        x, y = mx(lon) + random.uniform(-4, 4), my(lat) + random.uniform(-4, 4)
        if not (6 < x < w - 6 and 6 < y < h - 6):
            continue
        shape = (f'<rect x="{x-5}" y="{y-5}" width="10" height="10"/>' if seg == "b2b" else f'<circle cx="{x}" cy="{y}" r="4.5"/>')
        pulse = f'<circle class="pulse" cx="{x}" cy="{y}" r="5"/>'
        dots += A(f'<g class="cust {seg} {status}">{pulse}{shape}</g>', round(.08 + (i / len(pts)) * .3, 3), "pop")
    m += f'<g class="dots a fade stat" data-at=".74" data-mode="class">{dots}</g>'
    m += (f'<g transform="translate({cx},{cy})"><rect x="-13" y="-11" width="26" height="20" fill="{RED}" stroke="#fff" stroke-width="2"/>'
          '<polygon points="-16,-11 0,-22 16,-11" fill="#7F1D1D" stroke="#fff" stroke-width="2"/></g></svg>')
    legend1 = '<div class="legend a fade" data-at=".1" data-off=".74"><i class="sq"></i>business <i class="dt"></i>household</div>'
    legend2 = '<div class="legend a fade" data-at=".74"><i class="dt" style="background:#1E3A8A"></i>keeps buying <i class="dt" style="background:#38BDF8"></i>new <i class="dt" style="background:#991B1B"></i>gone quiet</div>'
    t = text("Chapter 2 · Customer Atlas", "Then we get to know every customer.", "Where they are, how often they buy, and who your best ones are.", (0, 0, .03))
    t += charts("s5")
    t += '<div class="nums">' + num(count(half, suf=" mi", dec=1), "half your customers are within", .46) + num(count(reach, suf=" mi", dec=1), "85% are within", .58) + "</div>"
    b2b, b2c = f.i("b2b_customers"), f.i("b2c_customers")
    share = round(100 * b2b / max(1, b2b + b2c))
    t += ('<div class="tiles">' + H_("div", f'<b>{count(b2b)}</b> businesses<div class="bar"><i style="width:{share}%"></i></div>', .2, "up").replace('class="a up"', 'class="a up tile"')
          + H_("div", f'<b>{count(b2c)}</b> households<div class="bar"><i style="width:{100 - share}%;background:#60A5FA"></i></div>', .28, "up").replace('class="a up"', 'class="a up tile"') + "</div>")
    t += ('<div class="tiles">' + "".join(H_("div", f'<b style="color:{c}">{count(n)}</b> {lab}', .76 + k * .04, "up").replace('class="a up"', 'class="a up tile"')
                                         for k, (n, lab, c) in enumerate([(f.i("current_customers"), "keep buying", "#1E3A8A"), (f.i("new_customers"), "are new this year", "#0284C7"), (f.i("previous_customers"), "have gone quiet", "#991B1B")])) + "</div>")
    return scene("s5", 320, f'<div class="two"><div class="txt">{t}</div><div class="mapwrap">{m}{legend1}{legend2}</div></div>')


def s5b(f: Facts) -> str:
    """Meet your ideal customers: two persona cards deal in, traits pop one by one, then lookalikes appear."""
    def icon(kind: str) -> str:
        inner = (shop(0, sign, "#BBF7D0", awning="#16A34A") if kind == "b2b" else house(0)).replace(f"translate(0,{GROUND})", "translate(14,132)")
        return f'<svg class="picon" viewBox="0 0 150 140" aria-hidden="true">{inner}</svg>'

    def card(kind: str, who: str, name: str, traits: list[str], at: float) -> str:
        chips = "".join(H_("span", tr, round(at + .07 + k * .05, 3), "pop").replace('class="a pop"', 'class="a pop trait"')
                        for k, tr in enumerate(traits))
        return H_("div", f'{icon(kind)}<div><div class="who">{who}</div><h3>{name}</h3><div>{chips}</div></div>', at, "up").replace('class="a up"', 'class="a up pcard"')

    t = text("Chapter 2 · Customer Atlas", "Then we build your ideal customer persona.",
             "Not a list of names. A persona of who they are, so you know exactly who to look for next.", (0, 0, .03))
    t += charts("s5b")
    def traits(seg: str) -> list[str]:
        return [f"buys {f.t(seg + '_ideal_category')} again and again", f"about {f.i(seg + '_ideal_miles')} miles away",
                f"spends {f.n(seg + '_ideal_times'):g}× the average", f"busiest in {f.t(seg + '_ideal_month')}"]
    kind = f.t("b2b_ideal_type")
    sign = kind.upper()[:14]
    t += '<div class="pcards">' + card("b2b", "Your best business customer", f"The neighbourhood {kind}", traits("b2b"), .08)
    t += card("b2c", "Your best household", "The fresh-food family",
              traits("b2c"), .3) + "</div>"
    b = cloud(160, 50) + cloud(720, 30, 1.1) + road() + warehouse(20)
    b += tree(250, .8) + shop(300, sign, "#BBF7D0", lit=False, awning="#16A34A") + house(450)
    b += A(shop(300, sign, "#BBF7D0", lit=True, awning="#16A34A") + house(450, lit=True), .12, "fade")
    ghosts = [(shop, 620), (house, 770), (shop, 880), (house, 1030), (house, 1115)]
    for k, (fn, x) in enumerate(ghosts):
        g = fn(x, sign, "#BBF7D0", awning="#16A34A") if fn is shop else fn(x, wall="#FEF3C7", roof="#FDBA74")
        b += A(f'<g class="ghost">{g}</g>', round(.6 + k * .04, 3), "pop")
    b += A(tag(870, 60, "More like them, close by: who to reach next", BLUE), .8, "pop")
    return scene("s5b", 280, f'<div class="txt">{t}</div>' + art(b, "Two persona cards; the best customers light up, then lookalike shops and houses appear"))


def s6(f: Facts) -> str:
    b = f'<rect x="0" y="{GROUND}" width="{W}" height="64" fill="#334155"/>'
    stars = "".join(f'<circle cx="{random.randint(0, W)}" cy="{random.randint(10, 200)}" r="{random.choice([1, 1.5, 2])}" fill="#fff" opacity=".7"/>' for _ in range(50))
    b += stars
    spots = [30, 110, 190, 270, 350, 760, 840, 920, 1000, 1080]
    order = list(range(len(spots)))
    random.shuffle(order)
    for k, i in enumerate(order):
        xx = spots[i]
        comp = (f'<g transform="translate({xx},{GROUND}) scale(.5)"><rect x="0" y="-110" width="150" height="110" fill="#CBD5E1" stroke="#0F172A" stroke-width="2"/>'
                f'<polygon points="-10,-110 75,-150 160,-110" fill="#94A3B8" stroke="#0F172A" stroke-width="2"/>'
                f'<rect x="20" y="-70" width="30" height="24" fill="#FDE68A"/><rect x="95" y="-70" width="30" height="24" fill="#FDE68A"/></g>')
        b += A(comp, round(.08 + k * .025, 3), "pop")
    b += f'<g transform="translate(470,{GROUND}) scale(.75)">' + warehouse(0, label="YOU").replace(f"translate(0,{GROUND})", "translate(0,0)") + "</g>"
    moon = ('<g transform="translate(600,150)"><circle r="95" fill="#1E3A8A"/><path d="M0,0 L0,-95 A95,95 0 0,1 5,-95 Z" fill="#FBBF24"/>'
            f'<text y="8" text-anchor="middle" font-size="18" font-weight="800" fill="#fff">${f.millions("market_dollars", 1):g}M</text>'
            '<text y="30" text-anchor="middle" font-size="12" fill="#BFDBFE">market a year</text>'
            '<text x="30" y="-104" font-size="12" font-weight="700" fill="#FBBF24">← you are here</text></g>')
    b += A(moon, .38, "moon", off=.62)
    glow = (f'<g><circle cx="585" cy="{GROUND-50}" r="200" fill="#FBBF24" opacity=".16"/><circle cx="585" cy="{GROUND-50}" r="120" fill="#FBBF24" opacity=".2"/>'
            f'<text x="585" y="120" text-anchor="middle" font-size="40" font-weight="800" fill="#FDE68A">+{f.money("home_potential")} a year</text>'
            f'<text x="585" y="150" text-anchor="middle" font-size="15" fill="#FEF3C7">possible right in your own area</text></g>')
    b += A(glow, .82, "fade")
    t = text("Chapter 3 · Industry Analysis", "Now zoom out. You are not alone out here.", "", dark=True)
    t += charts("s6", dark=True)
    t += '<div class="nums">' + num(count(f.i("competitors")), f"competitors within {f.radius} miles" if f.radius else "competitors near you", .12, "#93C5FD") + num(count(f.millions("market_dollars", 1), "$", "M", 1), "fresh produce wholesale market a year", .4, "#93C5FD") + "</div>"
    ours = 100 * f.n("revenue_12m") / max(1.0, f.n("median_food_hub"))
    peer = (f'<div class="peer a up" data-at=".64"><div class="pc"><i style="height:100%"></i><span>{f.money("median_food_hub")}</span><em>a typical food hub</em></div>'
            f'<div class="pc"><i style="height:{ours:.1f}%;background:#FBBF24"></i><span>{f.money("revenue_12m")}</span><em>{html.escape(f.name)}</em></div>'
            f'<p>About {f.i("times_smaller")} times bigger. There is room to grow, and the first room is right at home.</p></div>')
    return scene("s6", 320, f'<div class="txt">{t}{peer}</div>' + art(b, "Night: competitor warehouses light up, the market rises as a moon", "#0B1120", "#1E293B"), "#0F172A", "dark")


def s7(f: Facts) -> str:
    b = cloud(110, 60) + cloud(640, 40, 1.1) + cloud(1010, 80, .9) + road() + house(20) + warehouse(110)
    b += A(shop(340, "SUNRISE BAKERY", "#FBCFE8", awning="#DB2777"), .08, "pop")
    b += A(shop(480, "PLATE CATERING", "#DDD6FE", awning="#7C3AED"), .16, "pop")
    b += A(cold_truck(980), .24, "right")
    b += tree(820, .9) + school(860)
    b += A(link(205, 400, GREEN) + link(205, 540, GREEN, 130) + link(205, 1040, GREEN, 210), .34, "fade")
    b += A(tag(470, 72, "Strategic partners: same customers, different products", GREEN), .4, "pop")
    b += A(small_wholesaler(660), .55, "rise")
    b += A(link(205, 721, GOLD, 170), .62, "fade") + A(tag(780, 128, "Acquisition partner: a business you could buy", GOLD), .66, "pop")
    t = text("Chapter 4 · Expansion Blueprint", "You do not have to grow alone.",
             "Some businesses sell to your customers with things you do not make. Some smaller ones you could buy, customers included.", (0, 0, .05))
    def cand(key: str) -> tuple[str, str]:
        where, types = str(f.facts[key]).split("|", 1)
        first = re.sub(r"\s*\(\d+\)$", "", types.split("), ")[0] + ")") if "), " in types else re.sub(r"\s*\(\d+\)$", "", types)
        return html.escape(first), html.escape(where)
    picks = [("Strategic", "strategic_1", GREEN, .9), ("Acquisition", "acquisition_1", GOLD, .94), ("Strategic", "strategic_2", GREEN, 2)]
    cards = '<div class="cands">' + "".join(
        f'<div class="cand a up" data-at="{.76 + k*.04}"><b style="color:{c}">{kind}</b><span>{cand(key)[0]}</span><span class="small">{cand(key)[1]}</span>'
        f'<i class="tick a pop" data-at="{tick}">✓ worth a call</i></div>'
        for k, (kind, key, c, tick) in enumerate(p for p in picks if p[1] in f.facts)) + "</div>"
    t += cards
    return scene("s7", 280, f'<div class="txt">{t}</div>' + art(b, "Partners slide in and link to the warehouse"))


def s8(f: Facts) -> str:
    def skyline(x, name, amount, tall):
        bars = "".join(f'<rect x="{x+i*26}" y="{GROUND-hh*tall}" width="22" height="{hh*tall}" fill="{c}" stroke="#0F172A"/>'
                       for i, (hh, c) in enumerate([(90, "#93C5FD"), (150, "#60A5FA"), (110, "#3B82F6"), (190, BLUE), (120, "#60A5FA"), (80, "#93C5FD")]))
        return (bars + f'<rect x="{x-6}" y="{GROUND-190*tall-58}" width="168" height="44" rx="8" fill="#fff" stroke="#0F172A"/>'
                f'<text x="{x+78}" y="{GROUND-190*tall-38}" text-anchor="middle" font-size="14" font-weight="800">{name}</text>'
                f'<text x="{x+78}" y="{GROUND-190*tall-21}" text-anchor="middle" font-size="12" fill="{BLUE}" font-weight="700">{amount} over 5 years</text>')
    b = cloud(300, 60) + cloud(760, 40, 1.1) + road()
    b += f'<g transform="translate(40,{GROUND}) scale(.7)">' + warehouse(0).replace(f"translate(0,{GROUND})", "translate(0,0)") + "</g>"
    b += f'<text x="105" y="{GROUND+22}" text-anchor="middle" font-size="12" fill="#fff">{html.escape(f.city)}, today</text>'
    c1, c2 = f.city_name(1), f.city_name(2)  # smaller first
    b += A(skyline(520, c1, f"${f.millions('city_1'):g}M", .8), .14, "rise") + A(small_wholesaler(380, f"{c1.upper()[:10]} FRESH") + tag(441, GROUND - 120, "buy one to start", GOLD), .22, "pop")
    b += A(skyline(880, c2, f"${f.millions('city_2'):g}M", 1.05), .3, "rise") + A(small_wholesaler(1050, f"{c2.upper()[:10]} FRESH").replace("scale(.72)", "scale(.6)") + tag(1100, GROUND - 100, "buy one to start", GOLD), .38, "pop")
    b += f'<g style="transform:translateX(calc(min(1, var(--p) * 2.4) * 700px))">{truck(250, "NEW ROUTE")}</g>'
    years = [f.millions(f"year_{k}") for k in range(1, 6) if f"year_{k}" in f.facts]
    top, goal = max(years), f.millions("goal", 1)
    cols = f'<div class="cols" style="--goal:{goal / top:.4f}">' + f'<div class="goal"><span>Goal ${goal:g}M</span></div>' + "".join(
        f'<div class="col a grow" data-at="{.46 + k*.06}"><i style="height:{v/top*100:.1f}%;background:{"#1D4ED8" if v >= goal else "#93C5FD"}"><b>${v:g}M</b></i><em>Year {k+1}</em></div>'
        for k, v in enumerate(years)) + "</div>"
    acts = '<div class="acts">' + "".join(
        f'<div class="act a up" data-at="{.8 + k*.04}" style="border-top-color:{c}"><b style="color:{c}">{kk}</b>{tt}</div>'
        for k, (kk, tt, c) in enumerate([("Buy", f"a smaller wholesaler in {c1}", GOLD), ("Partner", f"with a caterer in {c2}", GREEN),
                                         ("Win back", f"the {f.i('previous_customers')} customers who have gone quiet", RED), ("Sell more", "products your customers buy together", BLUE)])) + "</div>"
    t = text("Chapter 4 · Expansion Blueprint", "Then we show where to grow, and what it is worth.", "", (0, 0, 0))
    t += '<div class="row8"><div class="nums">' + num(count(f.millions("five_year_total"), "$", "M", 2), "over 5 years, two new cities", .5) + (num(f"Year {f.i('goal_year')}", f"the ${goal:g}M goal is passed", .7) if f.facts.get("goal_year") is not None
       else num(f"{f.i('goal_share_pct')}%", f"of the ${goal:g}M goal in 5 years, with a gradual start", .7)) + "</div>" + cols + "</div>" + acts
    return scene("s8", 320, f'<div class="txt">{t}</div>' + art(b, f"The road runs to {c1} and {c2}; skylines rise", "#BFE3F5", "#FEF3C7"))


def s9(f: Facts) -> str:
    b = cloud(120, 70) + cloud(520, 50, 1.2) + town_static(lit=True, truck_x=1000)
    badges = '<div class="badges">' + "".join(f'<span class="a pop" data-at="{.05 + k*.08}">✓ {n}</span>' for k, n in enumerate(["Foundation", "Customer Atlas", "Industry", "Expansion"])) + "</div>"
    t = badges + text("Your turn", "That was their story. What is yours?", "Check your data for free, or email us about your growth plan.", (.3, .35, .45))
    t += H_("div", '<a class="btn solid" href="/check">Check your data</a><a class="btn line" href="/data-foundation">See the full report</a>'
            '<span class="small">Free check. Your file never leaves your computer.</span>', .55, "up").replace('class="a up"', 'class="a up btns"')
    t += H_("div", f.write_to_us(), .6, "up", 'id="write-to-us"') if f.email else ""
    t += H_("div", "<span><b>1</b> Check your data</span><span><b>2</b> We talk, you approve the plan</span><span><b>3</b> You get your growth plan</span>", .65, "up").replace('class="a up"', 'class="a up steps"')
    t += H_("p", "The full report: every chart and number for this demo business, from Data Foundation to Expansion.", .75, "up").replace('class="a up"', 'class="a up lede"')
    return scene("s9", 180, f'<div class="txt center">{t}</div>' + art(b, "Sunset over the town", "#FDBA74", "#FDE68A") + rabbit.helper(), "linear-gradient(180deg,#FFF7ED,#fff)")


CSS = """
*{box-sizing:border-box}body{margin:0;font-family:Inter,system-ui,sans-serif;color:#0F172A;background:#fff}
header{position:fixed;top:0;left:0;right:0;z-index:10;background:rgba(255,255,255,.94);border-bottom:1px solid #E3E6EB;display:flex;align-items:center;gap:24px;padding:12px 28px}
header .logo{font-weight:800;font-size:20px;letter-spacing:.04em;color:#1D4ED8;text-decoration:none}
header nav{display:flex;gap:8px;flex:1}header nav a{flex:1;display:flex;flex-direction:column;gap:6px;font-size:12px;font-weight:600;color:#5B6270;text-decoration:none}
header nav a i{height:4px;border-radius:2px;background:#E3E6EB;overflow:hidden;display:block}header nav a i b{display:block;height:100%;background:#1D4ED8;width:0}
header nav a.done i b{width:100%}
.storynav{position:fixed;right:16px;bottom:14px;z-index:20;display:flex;gap:8px}
.storynav a{display:inline-flex;align-items:center;min-height:42px;padding:0 18px;border-radius:999px;font-size:15px;font-weight:700;text-decoration:none;box-shadow:0 4px 12px rgba(15,23,42,.14)}
.storynav .prev{background:#fff;color:#1E3A8A;border:1px solid #C9CED6}.storynav .next{background:#1D4ED8;color:#fff}
html{scroll-behavior:auto}header nav a.cur{color:#991B1B}header .skip{font-size:14px;font-weight:700;color:#1D4ED8;text-decoration:none;white-space:nowrap}
.btn{display:inline-flex;align-items:center;min-height:46px;padding:0 22px;border-radius:999px;font-size:16px;font-weight:700;text-decoration:none}
.btn.solid{background:#1D4ED8;color:#fff}.btn.line{background:#fff;color:#1D4ED8;border:2px solid #1D4ED8}
.scene{position:relative;--p:1}.pin{position:relative;height:100vh;padding:84px 6vw 2vh;display:flex;flex-direction:column;gap:1.4vh;overflow:hidden}
.txt{display:flex;flex-direction:column;gap:1.2vh;max-width:1100px}.txt.center{align-items:center;text-align:center;margin:0 auto}
.art{width:100%;flex:1;min-height:0;display:block;border-radius:22px;overflow:hidden}
.kicker{font-size:13px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:#991B1B}.kicker.dark{color:#FCA5A5}
.big{margin:0;font-size:clamp(36px,5.4vw,68px);line-height:1.03;font-weight:800;letter-spacing:-.03em}.big.blue{color:#1D4ED8}
.mid{margin:0;font-size:clamp(28px,3.4vw,44px);line-height:1.08;font-weight:800;letter-spacing:-.02em}.mid.dark{color:#fff}
.lede{margin:0;font-size:clamp(16px,1.4vw,19px);line-height:1.5;color:#475467;max-width:760px}.lede.dark{color:#CBD5E1}
.nums{display:flex;gap:48px;flex-wrap:wrap}.num{font-size:clamp(32px,3.6vw,50px);font-weight:800;letter-spacing:-.03em;color:#1D4ED8;line-height:1}.numlab{font-size:14px;color:#475467;margin-top:4px}
.dark .numlab{color:#CBD5E1}.small{font-size:13px;color:#98A2B3}
/* animation states */
.a{opacity:0;transition:opacity .3s ease,transform .4s cubic-bezier(.2,.9,.3,1.25);transform-box:fill-box;transform-origin:50% 100%}
.a.a.on{opacity:1;transform:none}
.a.up{transform:translateY(24px)}.a.rise{transform:translateY(120px)}.a.pop{transform:scale(.1)}.a.drop{transform:translateY(-260px)}
.a.right{transform:translateX(320px)}.a.slide{transform:translateX(-60px)}.a.draw{transform:scaleX(0);transform-origin:0 50%;opacity:1}
.a.fly{transform:translate(var(--fx),var(--fy)) scale(.15) rotate(-90deg);transform-origin:50% 50%}.a.ring{transform:scale(0);transform-origin:50% 50%}
.a.moon{transform:translateY(200px)}.a.grow{opacity:1}.a.grow i{transform:scaleY(0);transform-origin:bottom;transition:transform .45s cubic-bezier(.2,.9,.3,1.1)}.a.grow.on i{transform:none}.a.grow.on{opacity:1}
.a.fade{transform:none}
.cue-truck{position:absolute;bottom:3vh;left:50%;translate:-50% 0;display:flex;flex-direction:column;align-items:center;font-size:12px;font-weight:700;color:#475467;animation:bob 1.4s ease-in-out infinite}
@keyframes bob{50%{transform:translateY(-6px)}}
.ctabox{background:#EFF6FF;border-radius:16px;padding:14px 20px;display:flex;gap:18px;align-items:center;flex-wrap:wrap;max-width:860px}.btns{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.two{display:grid;grid-template-columns:1fr min(44vw,520px);gap:4vw;align-items:center;height:100%}
.mapwrap{position:relative}.map{width:100%;height:auto;max-height:76vh;border:2px solid #0F172A;border-radius:18px;display:block}
.legend{position:absolute;left:12px;bottom:12px;background:#fff;border-radius:12px;padding:5px 12px;font-size:12px;display:flex;gap:8px;align-items:center}
.legend i{display:inline-block;width:10px;height:10px;background:#1E3A8A}.legend i.dt{border-radius:50%;background:#60A5FA}
.cust.b2b rect{fill:#1E3A8A}.cust.b2c circle:not(.pulse){fill:#60A5FA}.cust rect,.cust circle{stroke:#fff;stroke-width:1.5;transition:fill .6s}
.pulse{fill:none!important;stroke:#1D4ED8!important;stroke-width:2;transform-box:fill-box;transform-origin:center;animation:pulse 2.2s ease-out infinite;opacity:0}
.pulse{display:none}@keyframes pulse{0%{transform:scale(1);opacity:.7}100%{transform:scale(3.4);opacity:0}}
.stat.on .cust.Current rect,.stat.on .cust.Current circle:not(.pulse){fill:#1E3A8A}.stat.on .cust.New rect,.stat.on .cust.New circle:not(.pulse){fill:#38BDF8}
.stat.on .cust.Previous rect,.stat.on .cust.Previous circle:not(.pulse){fill:#991B1B}.stat{opacity:1}
.tiles{display:flex;gap:12px;flex-wrap:wrap}.tile{flex:1;min-width:150px;background:#fff;border:1px solid #DBEAFE;border-radius:14px;padding:10px 14px;font-size:14px;color:#344054}
.tile b{font-size:28px;color:#1E3A8A;margin-right:4px}.bar{height:6px;border-radius:3px;background:#E3E6EB;margin-top:6px}.bar i{display:block;height:6px;border-radius:3px;background:#1E3A8A}
.pcards{display:flex;gap:16px;flex-wrap:wrap;margin-top:6px}.pcard{flex:1;min-width:300px;display:flex;gap:12px;align-items:flex-start;background:#fff;border:1px solid #DBEAFE;border-radius:16px;padding:12px 16px;box-shadow:0 6px 18px rgba(30,58,138,.08)}
.picon{width:84px;flex:none}.pcard .who{font-size:11px;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:#5B6270}.pcard h3{margin:2px 0 4px;color:#991B1B;font-size:21px}
.trait{display:inline-block;margin:6px 6px 0 0;padding:4px 10px;border-radius:999px;background:#EFF6FF;color:#1E3A8A;font-size:14px;font-weight:600}
.charts{display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:13px;font-weight:700;color:#5B6270}
.chartlink{display:inline-flex;align-items:center;min-height:32px;padding:0 12px;border-radius:999px;border:1.5px solid #1D4ED8;background:#fff;color:#1D4ED8;font-size:13px;font-weight:700;text-decoration:none}
.chartlink:hover,.chartlink:focus-visible{background:#1D4ED8;color:#fff}.charts.dark{color:#CBD5E1}.charts.dark .chartlink{background:transparent;border-color:#93C5FD;color:#BFDBFE}
.charts.dark .chartlink:hover{background:#93C5FD;color:#0F172A}
.ghost{opacity:.55}.ghost rect,.ghost polygon{stroke-dasharray:5 4}
.persona{font-size:15px;color:#344054;background:#F8FAFC;border:1px dashed #94A3B8;border-radius:12px;padding:10px 14px}.persona em{color:#92400E;font-style:normal;font-size:12px}
.peer{display:flex;gap:18px;align-items:flex-end;color:#CBD5E1}.peer p{max-width:360px;margin:0;font-size:15px}
.pc{width:110px;height:120px;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;font-size:12px}.pc i{display:block;width:60px;background:#93C5FD;border-radius:6px 6px 0 0}
.pc span{font-weight:800;color:#fff;margin-top:4px}.pc em{font-style:normal}
.cands{display:flex;gap:12px;flex-wrap:wrap}.cand{border:1px solid #E3E6EB;border-radius:12px;padding:10px 14px;display:flex;flex-direction:column;gap:4px;min-width:210px;font-size:14px}
.cand b{font-size:12px;letter-spacing:.08em;text-transform:uppercase}.tick{font-style:normal;font-size:12px;font-weight:800;color:#fff;background:#16A34A;border-radius:999px;padding:2px 10px;align-self:flex-start;transform-origin:0 50%}
.ph{font-size:12px;font-weight:700;color:#92400E;background:#FEF3C7;border:1px dashed #F59E0B;border-radius:6px;padding:3px 8px;align-self:flex-start}
.row8{display:flex;gap:40px;align-items:flex-end;flex-wrap:wrap}.cols{position:relative;display:flex;gap:10px;height:150px;align-items:flex-end;padding-top:20px}
.col{width:62px;height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;font-size:12px;color:#475467}.col i{display:block;width:100%;border-radius:5px 5px 0 0;position:relative}
.col i b{position:absolute;top:-17px;left:0;right:0;text-align:center;font-size:11px;color:#1E3A8A}.col em{font-style:normal;margin-top:4px}
.goal{position:absolute;left:0;right:0;bottom:calc(18px + (100% - 38px) * var(--goal));border-top:2px dashed #991B1B}.goal{z-index:2}.goal span{position:absolute;left:-4px;top:-20px;font-size:12px;font-weight:700;color:#991B1B;background:#fff;border-radius:6px;padding:0 4px}
.acts{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}.act{border:1px solid #E3E6EB;border-top:4px solid;border-radius:12px;padding:10px 14px;font-size:14px;display:flex;flex-direction:column;gap:2px}
.act b{font-size:12px;letter-spacing:.08em;text-transform:uppercase}
.badges{display:flex;gap:10px}.badges span{background:#DCFCE7;color:#166534;font-weight:800;font-size:13px;border-radius:999px;padding:6px 12px}
.mail{margin:0;font-size:17px;color:#344054}.mail a{color:#1D4ED8;font-weight:700}
.steps{display:flex;gap:26px;font-size:15px;color:#344054}.steps b{color:#1D4ED8}.more{font-size:17px;font-weight:700;color:#1D4ED8;text-decoration:none}
.note{position:fixed;right:16px;bottom:14px;z-index:20;cursor:pointer;font-family:inherit;background:#fff;color:#1E3A8A;border:1px solid #C9CED6;border-radius:999px;padding:8px 14px;font-size:13px;font-weight:700;box-shadow:0 4px 12px rgba(15,23,42,.12)}
.visually-hidden{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
@media (max-width: 700px){
header{gap:10px;padding:10px 12px}header .skip{display:none}header nav a{font-size:0;gap:0}header nav{min-width:0}
.col i b{font-size:9px;top:-14px}.col em{font-size:11px}
header .btn{min-height:34px!important;font-size:13px!important;padding:0 12px;white-space:nowrap}
main{padding-top:52px}.scene{height:auto!important}.pin{position:relative;height:auto;padding:28px 5vw 36px;overflow:visible;gap:14px}
.two{grid-template-columns:1fr;gap:18px}.map{max-height:none}.art{flex:none;height:auto;border-radius:14px}
.nums{gap:22px}.acts{grid-template-columns:1fr 1fr}.col{width:auto;flex:1}.peer{flex-wrap:wrap}
.steps{flex-direction:column;gap:8px}.badges{flex-wrap:wrap}.cue-truck{display:none}.pcards{flex-direction:column}.pcard{min-width:0;flex:none}.picon{width:64px}
.ctabox{padding:12px 14px}.storynav{left:12px;right:12px;justify-content:space-between}.storynav a{font-size:14px;padding:0 14px}.legend{position:static;margin-top:8px;flex-wrap:wrap}
}
@media (prefers-reduced-motion: reduce){.a{opacity:1!important;transform:none!important;transition:none}.pulse,.cue-truck{animation:none}}
"""

JS = r"""
// Each scene fades in once as it comes into view (its pieces in their order), then stays still.
function fmt(v,el){const d=+el.dataset.dec;return el.dataset.pre+v.toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d})+el.dataset.suf}
function run(el,now){if(el.dataset.done)return;el.dataset.done=1;const to=+el.dataset.to,t0=performance.now(),dur=now?0:650;
 (function f(t){const k=dur?Math.min(1,(t-t0)/dur):1,e=1-Math.pow(1-k,3);el.textContent=fmt(to*e,el);if(k<1)requestAnimationFrame(f)})(t0)}
const still=matchMedia('(prefers-reduced-motion: reduce)').matches;
function show(s){s.querySelectorAll('[data-at]').forEach(el=>{if(el.dataset.off!==undefined)return;  // pieces that only led into the next one
 const go=()=>{el.classList.add('on');el.querySelectorAll('.count').forEach(c=>run(c,still))};still?go():setTimeout(go,+el.dataset.at*1400)})}
const scenes=[...document.querySelectorAll('.scene')];
if('IntersectionObserver' in window){const io=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){io.unobserve(e.target);show(e.target)}}),{threshold:.2});
 scenes.forEach(s=>io.observe(s))}else scenes.forEach(show);
try{sessionStorage.removeItem('fcaeStory')}catch(e){}  // back in the story: forget the report it came from
document.querySelectorAll('.chartlink').forEach(a=>a.addEventListener('click',()=>{try{sessionStorage.setItem('fcaeStory',a.dataset.story)}catch(e){}}));
"""


# The story pages, in order: (key, path, page title, header chapter, Next button, scenes).
PAGES = [
    ("home", "/", "FCAE: Foundation, Customer Atlas, Expansion", None, "Data Foundation solves this", (s1, s2, s3)),
    ("data-foundation", "/story/data-foundation", "Data Foundation: the story", "1 · Foundation", "Next: Customer Atlas", (s4,)),
    ("customer-atlas", "/story/customer-atlas", "Customer Atlas: the story", "2 · Customer Atlas", "Next: Industry Analysis", (s5, s5b)),
    ("industry", "/story/industry", "Industry Analysis: the story", "3 · Industry", "Next: Expansion Blueprint", (s6,)),
    ("expansion", "/story/expansion", "Expansion Blueprint: the story", "4 · Expansion", "Next: your turn", (s7, s8)),
    ("your-turn", "/story/your-turn", "Your turn: what is your story?", None, None, (s9,)),
]
PATHS = {key: path for key, path, *_ in PAGES}


def render(story: dict[str, Any], book_url: str = "", part: str = "home", email: str = "") -> str:
    """One story page: header with the four chapters, its scenes, and Back / Next."""
    random.seed(4)  # the same scatter and stars on every build
    f = Facts(story, book_url, email)
    keys = [k for k, *_ in PAGES]
    i = keys.index(part)
    _, _, title, _, next_label, scenes = PAGES[i]
    chapters = [(k, p, ch) for k, p, _, ch, _, _ in PAGES if ch]
    nav = "".join(f'<a href="{p}"{" class=\"cur done\" aria-current=\"page\"" if k == part else (" class=\"done\"" if keys.index(k) < i else "")}>{ch}<i><b></b></i></a>'
                  for k, p, ch in chapters)
    header = ('<header><a class="logo" href="/">FCAE</a><nav aria-label="Story chapters">' + nav + '</nav>'
              '<a class="skip" href="/story/your-turn">Skip to the end →</a><a class="skip" href="/data-foundation">Demo report</a>'
              '<a class="btn solid" href="/check" style="min-height:40px;font-size:15px">Check your data</a></header>')
    # random scatter (map, stars) is drawn in story order, so every page draws the scenes before it too
    drawn = {}
    for k, *_, sc in PAGES[:i + 1]:
        for fn in sc:
            drawn[fn] = fn(f)
    body = "".join(drawn[fn] for fn in scenes)
    prev = f'<a class="prev" href="{PAGES[i - 1][1]}">← Back</a>' if i > 0 else ""
    nxt = f'<a class="next" href="{PAGES[i + 1][1]}">{next_label} →</a>' if next_label else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)}</title><link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">'
            f'<style>{CSS}{rabbit.CSS}</style></head><body>{header}<main>{body}</main>'
            f'<footer style="padding:28px 6vw 80px;font-size:13px;color:#98A2B3">FCAE · Foundation, Customer Atlas, Expansion. Demo data: {html.escape(f.name)} is a fictional business.</footer>'
            f'<nav class="storynav" aria-label="Story">{prev}{nxt}</nav>'
            f'<script>{JS}</script></body></html>')

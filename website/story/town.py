"""Flat drawings for the Home page story (SVG strings): the town, its buildings and the trucks.

Every drawing sits on the ground line (GROUND) of a W x H scene. No data here: the story
(website/story/home.py) passes in the numbers."""
from __future__ import annotations

W, H = 1200, 440

GROUND = 340

BLUE, DEEP, RED = "#1D4ED8", "#1E3A8A", "#991B1B"

def cloud(x, y, s=1.0, o=0.95):
    return (f'<g transform="translate({x},{y}) scale({s})" fill="#fff" opacity="{o}">'
            '<ellipse cx="0" cy="0" rx="46" ry="20"/><ellipse cx="34" cy="-12" rx="34" ry="24"/>'
            '<ellipse cx="72" cy="0" rx="40" ry="18"/><ellipse cx="18" cy="8" rx="60" ry="14"/></g>')

def tree(x, s=1.0, c="#22A06B"):
    return (f'<g transform="translate({x},{GROUND}) scale({s})"><rect x="-4" y="-34" width="8" height="34" fill="#8B5E3C"/>'
            f'<circle cx="0" cy="-48" r="22" fill="{c}"/><circle cx="-14" cy="-36" r="14" fill="{c}"/>'
            f'<circle cx="14" cy="-36" r="14" fill="{c}"/></g>')

def house(x, wall="#FDE68A", roof="#F97316", lit=False, tag=None, w=70, h=56):
    glow = f'<circle cx="{w/2}" cy="{-h-38}" r="13" fill="{BLUE}"/><text x="{w/2}" y="{-h-33}" text-anchor="middle" font-size="13" fill="#fff" font-weight="700">✓</text>' if lit else ""
    label = f'<text x="{w/2}" y="22" text-anchor="middle" font-size="12" fill="#475467">{tag}</text>' if tag else ""
    return (f'<g transform="translate({x},{GROUND})">{glow}'
            f'<rect x="0" y="{-h}" width="{w}" height="{h}" fill="{wall}" stroke="#0F172A" stroke-width="2"/>'
            f'<polygon points="-8,{-h} {w/2},{-h-34} {w+8},{-h}" fill="{roof}" stroke="#0F172A" stroke-width="2"/>'
            f'<rect x="{w/2-9}" y="{-26}" width="18" height="26" fill="#7C4A2D"/>'
            f'<rect x="8" y="{-h+12}" width="14" height="14" fill="#BAE6FD" stroke="#0F172A"/>'
            f'<rect x="{w-22}" y="{-h+12}" width="14" height="14" fill="#BAE6FD" stroke="#0F172A"/>{label}</g>')

def shop(x, name, colour, lit=False, w=120, h=84, awning="#F43F5E"):
    stripes = "".join(f'<rect x="{i*w/6}" y="{-h+18}" width="{w/12}" height="14" fill="#fff"/>' for i in range(6))
    glow = f'<circle cx="{w/2}" cy="{-h-18}" r="13" fill="{BLUE}"/><text x="{w/2}" y="{-h-13}" text-anchor="middle" font-size="13" fill="#fff" font-weight="700">✓</text>' if lit else ""
    return (f'<g transform="translate({x},{GROUND})">{glow}'
            f'<rect x="0" y="{-h}" width="{w}" height="{h}" fill="{colour}" stroke="#0F172A" stroke-width="2"/>'
            f'<rect x="0" y="{-h+18}" width="{w}" height="14" fill="{awning}"/>{stripes}'
            f'<rect x="6" y="{-h+2}" width="{w-12}" height="14" fill="#fff" stroke="#0F172A"/>'
            f'<text x="{w/2}" y="{-h+13}" text-anchor="middle" font-size="10" font-weight="700" fill="#0F172A">{name}</text>'
            f'<rect x="12" y="{-h+40}" width="{w/2-20}" height="30" fill="#BAE6FD" stroke="#0F172A"/>'
            f'<rect x="{w/2+8}" y="{-44}" width="24" height="44" fill="#7C4A2D"/></g>')

def school(x, lit=False):
    glow = f'<circle cx="80" cy="-150" r="13" fill="{BLUE}"/><text x="80" y="-145" text-anchor="middle" font-size="13" fill="#fff" font-weight="700">✓</text>' if lit else ""
    return (f'<g transform="translate({x},{GROUND})">{glow}<rect x="0" y="-90" width="160" height="90" fill="#FCA5A5" stroke="#0F172A" stroke-width="2"/>'
            '<polygon points="50,-90 80,-125 110,-90" fill="#B91C1C" stroke="#0F172A" stroke-width="2"/>'
            '<circle cx="80" cy="-102" r="7" fill="#fff" stroke="#0F172A"/>'
            + "".join(f'<rect x="{14+i*36}" y="-70" width="22" height="20" fill="#BAE6FD" stroke="#0F172A"/>' for i in range(4))
            + '<rect x="68" y="-36" width="24" height="36" fill="#7C4A2D"/>'
            '<text x="80" y="-78" text-anchor="middle" font-size="10" font-weight="700">SCHOOL</text></g>')

def warehouse(x, mess=False, neat=False, label="LAKESHORE HARVEST"):
    papers = ""
    if mess:
        papers = "".join(f'<rect x="{60+dx}" y="{-150+dy}" width="22" height="28" fill="#fff" stroke="{c}" stroke-width="2" transform="rotate({r} {71+dx} {-136+dy})"/>'
                         for dx, dy, r, c in [(-40, -30, -20, "#0F172A"), (10, -60, 15, RED), (60, -20, -10, "#0F172A"),
                                              (110, -70, 25, "#0F172A"), (150, -10, -30, RED), (-80, -80, 10, "#0F172A"),
                                              (190, -60, -12, "#0F172A"), (30, -110, 35, RED)])
    if neat:
        papers = "".join(f'<rect x="{200+i*26}" y="{-26*(j+1)}" width="24" height="24" fill="#D6A15E" stroke="#0F172A"/>'
                         for i in range(3) for j in range(3 - i))
    return (f'<g transform="translate({x},{GROUND})">'
            '<rect x="0" y="-110" width="190" height="110" fill="#E2E8F0" stroke="#0F172A" stroke-width="2"/>'
            '<polygon points="-10,-110 95,-150 200,-110" fill="#64748B" stroke="#0F172A" stroke-width="2"/>'
            f'<rect x="10" y="-100" width="170" height="18" fill="{RED}"/>'
            f'<text x="95" y="-87" text-anchor="middle" font-size="11" font-weight="800" fill="#fff">{label}</text>'
            '<rect x="20" y="-64" width="60" height="64" fill="#94A3B8" stroke="#0F172A"/>'
            + "".join(f'<line x1="20" y1="{-64+k*10}" x2="80" y2="{-64+k*10}" stroke="#0F172A" stroke-width="1"/>' for k in range(1, 7))
            + '<rect x="110" y="-60" width="50" height="26" fill="#BAE6FD" stroke="#0F172A"/>'
            f'{papers}</g>')

def truck(x, label="FRESH"):
    return (f'<g transform="translate({x},{GROUND+44})"><rect x="0" y="-34" width="70" height="34" fill="#fff" stroke="#0F172A" stroke-width="2"/>'
            f'<text x="35" y="-13" text-anchor="middle" font-size="10" font-weight="800" fill="{BLUE}">{label}</text>'
            '<path d="M70,-24 h18 l10,12 v12 h-28 z" fill="#93C5FD" stroke="#0F172A" stroke-width="2"/>'
            '<circle cx="16" cy="2" r="8" fill="#0F172A"/><circle cx="82" cy="2" r="8" fill="#0F172A"/></g>')

def park(x):
    return (f'<g><rect x="{x}" y="{GROUND-6}" width="190" height="10" fill="#86EFAC"/>'
            + tree(x + 30, 0.9) + tree(x + 95, 1.1, "#16A34A") + tree(x + 160, 0.85)
            + f'<rect x="{x+60}" y="{GROUND-16}" width="40" height="5" fill="#8B5E3C"/><rect x="{x+64}" y="{GROUND-11}" width="4" height="11" fill="#8B5E3C"/>'
            f'<rect x="{x+92}" y="{GROUND-11}" width="4" height="11" fill="#8B5E3C"/>'
            f'<text x="{x+95}" y="{GROUND+24}" text-anchor="middle" font-size="12" fill="#475467">park</text></g>')

def road(miles=False):
    out = (f'<rect x="0" y="{GROUND}" width="{W}" height="64" fill="#475569"/>'
           + "".join(f'<rect x="{i*80+10}" y="{GROUND+30}" width="44" height="5" fill="#FDE68A"/>' for i in range(15)))
    if miles:
        for xx, lab in [(520, "5 mi"), (760, "10 mi"), (960, "15 mi"), (1140, "30 mi")]:
            out += (f'<g transform="translate({xx},{GROUND-2})"><rect x="-2" y="-40" width="4" height="40" fill="#0F172A"/>'
                    f'<rect x="-26" y="-60" width="52" height="22" rx="4" fill="#16A34A" stroke="#0F172A"/>'
                    f'<text x="0" y="-44" text-anchor="middle" font-size="11" font-weight="700" fill="#fff">{lab}</text></g>')
    return out

def sky(top="#BFE3F5", bottom="#FDF2F8"):
    return (f'<defs><linearGradient id="s{top[1:]}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/>'
            f'<stop offset="1" stop-color="{bottom}"/></linearGradient></defs>'
            f'<rect width="{W}" height="{H}" fill="url(#s{top[1:]})"/>'
            f'<path d="M0,{GROUND} Q300,{GROUND-60} 600,{GROUND-20} T{W},{GROUND-30} V{H} H0 Z" fill="#BBF7D0"/>')

GOLD, GREEN = "#B45309", "#15803D"

def tag(x, y, text, colour):
    w = 9 + 7.2 * len(text)
    return (f'<g transform="translate({x},{y})"><rect x="{-w/2}" y="-14" width="{w}" height="24" rx="12" fill="{colour}"/>'
            f'<text y="3" text-anchor="middle" font-size="12" font-weight="700" fill="#fff">{text}</text></g>')

def link(x1, x2, colour, lift=90):
    """A dashed arc between two buildings: they work together."""
    mid = (x1 + x2) / 2
    return (f'<path d="M{x1},{GROUND-150} Q{mid},{GROUND-150-lift} {x2},{GROUND-130}" fill="none" stroke="{colour}" '
            f'stroke-width="3" stroke-dasharray="8 7"/><circle cx="{x2}" cy="{GROUND-130}" r="5" fill="{colour}"/>')

def cold_truck(x):
    return (f'<g transform="translate({x},{GROUND+44})"><rect x="0" y="-40" width="96" height="40" fill="#E0F2FE" stroke="#0F172A" stroke-width="2"/>'
            '<text x="48" y="-22" text-anchor="middle" font-size="10" font-weight="800" fill="#0369A1">COLD CHAIN</text>'
            '<text x="48" y="-9" text-anchor="middle" font-size="12" fill="#0369A1">❄</text>'
            '<path d="M96,-28 h20 l10,14 v14 h-30 z" fill="#38BDF8" stroke="#0F172A" stroke-width="2"/>'
            '<circle cx="20" cy="2" r="8" fill="#0F172A"/><circle cx="106" cy="2" r="8" fill="#0F172A"/></g>')

def small_wholesaler(x, label="VALLEY PRODUCE"):
    return (f'<g transform="translate({x},{GROUND}) scale(.72)">'
            '<rect x="0" y="-110" width="170" height="110" fill="#FEF3C7" stroke="#0F172A" stroke-width="2"/>'
            '<polygon points="-10,-110 85,-145 180,-110" fill="#D97706" stroke="#0F172A" stroke-width="2"/>'
            f'<rect x="10" y="-100" width="150" height="18" fill="#92400E"/><text x="85" y="-87" text-anchor="middle" font-size="11" font-weight="800" fill="#fff">{label}</text>'
            '<rect x="20" y="-62" width="56" height="62" fill="#FCD34D" stroke="#0F172A"/><rect x="100" y="-56" width="46" height="24" fill="#BAE6FD" stroke="#0F172A"/></g>')

CATS = [("Produce", "#16A34A"), ("Pantry", "#D97706"), ("Meat & Poultry", "#DC2626"),
        ("Dairy & Eggs", "#0EA5E9"), ("Bakery", "#A16207"), ("Prepared Foods", "#7C3AED")]

def boxes(x):
    """Six crates, one per product category, stacked 3-2-1 beside the warehouse."""
    out, k = "", 0
    for row, n in enumerate([3, 2, 1]):
        for i in range(n):
            name, col = CATS[k]; k += 1
            bx, by = x + i * 92 + row * 46, GROUND - (row + 1) * 62
            out += (f'<g transform="translate({bx},{by})"><rect width="88" height="60" fill="#E7C08A" stroke="#0F172A" stroke-width="2"/>'
                    '<line x1="0" y1="12" x2="88" y2="12" stroke="#0F172A" stroke-width="1"/>'
                    f'<rect x="8" y="22" width="72" height="26" rx="4" fill="{col}"/>'
                    f'<text x="44" y="39" text-anchor="middle" font-size="{10 if len(name) < 12 else 8.5}" font-weight="800" fill="#fff">{name}</text></g>')
    return out


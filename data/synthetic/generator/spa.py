"""demo_spa: a two-location day spa in Seattle. Very messy data, ~2,000 POS lines.

Sources: pos_old (first year), pos_new (after migration, different schema),
bookings (appointment system), gift_cards (hand-kept Excel log).

The generator first builds the true events (people, tickets, lines), then
renders each source in its own format and injects problems. Every row carries
the set of problems it has, so the manifest is exact.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from faker import Faker

from .common import (
    SEATTLE_ZIPS,
    Manifest,
    csv_bytes,
    land_file,
    make_faker,
    make_rng,
    money,
    money_text,
    parse_date,
    raw_path,
    sha256_bytes,
    xlsx_bytes,
)

# ---------------------------------------------------------------- catalog

# key: (canonical name, old dept, new category, list price, variants). {staff} = staff name.
SERVICES: dict[str, tuple[str, str, str, float, list[str]]] = {
    "massage60": ("60 Min Massage", "SVC", "Massage", 110.0,
                  ["60 Min Massage", "Massage-60", "Swedish 60min", "SWEDISH MASSAGE 60", "Massage 60 - {staff}"]),
    "massage90": ("90 Min Massage", "SVC", "Massage", 155.0,
                  ["90 Min Massage", "Massage-90", "Swedish 90min", "90min massage"]),
    "deep60": ("Deep Tissue 60", "SVC", "Massage", 130.0,
               ["Deep Tissue 60", "Deep tissue - {staff}", "DT60", "Deep Tissue Massage 60 min"]),
    "hotstone": ("Hot Stone 75", "SVC", "Massage", 145.0, ["Hot Stone 75", "Hot Stone Massage", "HOT STONE - {staff}"]),
    "facial60": ("Signature Facial", "SVC", "Facial", 120.0,
                 ["Signature Facial", "Facial-60", "Facial 60 min", "Sig. Facial - {staff}"]),
    "facial30": ("Express Facial", "SVC", "Facial", 70.0, ["Express Facial", "Facial-30", "mini facial"]),
    "wrap": ("Body Wrap", "SVC", "Body", 135.0, ["Body Wrap", "Detox Wrap", "BODY WRAP 60"]),
    "scrub": ("Body Scrub", "SVC", "Body", 95.0, ["Body Scrub", "Salt Scrub", "scrub - {staff}"]),
    "mani": ("Manicure", "SVC", "Nails", 35.0, ["Manicure", "Mani", "Classic Mani"]),
    "pedi": ("Pedicure", "SVC", "Nails", 55.0, ["Pedicure", "Pedi", "Spa Pedicure"]),
    "gelmani": ("Gel Manicure", "SVC", "Nails", 50.0, ["Gel Manicure", "Gel Mani", "GEL MANI"]),
    "couples": ("Couples Massage 60", "SVC", "Massage", 115.0, ["Couples Massage 60", "Couples 60", "COUPLES MASSAGE"]),
}
SERVICE_WEIGHTS = {"massage60": 24, "massage90": 10, "deep60": 12, "hotstone": 5, "facial60": 12, "facial30": 6,
                   "wrap": 4, "scrub": 4, "mani": 9, "pedi": 9, "gelmani": 5}
ADDONS = {"Aromatherapy": 15.0, "Hot Stones Add-On": 20.0, "Scalp Treatment": 20.0, "CBD Upgrade": 25.0}
RETAIL = {"Lavender Body Oil": 28.0, "Face Serum": 52.0, "Bath Salts": 22.0, "Moisturizer": 38.0}
PACKAGES = {"5 x 60 Min Massage Package": (500.0, 5), "10 x 60 Min Massage Package": (1050.0, 10)}
MEMBERSHIP_PRICE = 89.0
GIFT_AMOUNTS = [50.0, 75.0, 100.0, 150.0, 200.0]

STAFF = {"FRE-01": ["Maria", "Jen", "Tony"], "BAL-02": ["Aisha", "Kim", "Luis"]}
LOCATION_LABELS = {
    "pos_old": {"FRE-01": ["Fremont", "Fremont", "FREMONT"], "BAL-02": ["Ballard", "Ballard", "BALLARD"]},
    "pos_new": {"FRE-01": ["FRE-01", "FRE-01", "Fremont"], "BAL-02": ["BAL-02", "BAL-02", "Ballard "]},
    "bookings": {"FRE-01": ["Stillwater Fremont", "FREMONT SPA", "fremont"],
                 "BAL-02": ["Stillwater Ballard", "BALLARD SPA", "ballard"]},
    "gift_cards": {"FRE-01": ["Fremont", "Frmt", "F"], "BAL-02": ["Ballard", "Bllrd", "B"]},
}
PARTNER_FIRST_NAMES = ["Mike", "Alex", "Sam", "Chris", "Jordan", "Taylor", "Pat", "Dana", "Robin", "Casey"]
WALKIN_NAMES = ["", "Walk-in", "WALK IN", "Guest", "cash", "walk in"]
SEGMENT_LABELS = {"VIP": ["VIP", "vip", "V.I.P."], "Member": ["Member", "member ", "MEMBERSHIP"],
                  "Regular": ["Regular", "reg", "Regular client"]}
SEASON = {1: 0.85, 2: 1.15, 3: 0.95, 4: 0.95, 5: 1.15, 6: 1.0, 7: 0.95, 8: 0.95, 9: 0.95, 10: 1.0, 11: 1.05, 12: 1.3}

# Rates (shares of lines or tickets, see each use).
WALKIN_TICKET_RATE = 0.70
PHONE_ONLY_WALKIN_RATE = 0.18
VARIANT_PRONE_RATE = 0.25
ADDRESS_RATE = 0.20
PARTIAL_ZIP_RATE = 0.30
BOOKED_RATE = 0.65
NO_SHOW_SHARE = 0.12
REFUND_RATE = 0.03
VOID_RATE = 0.01
EXACT_DUP_RATE = 0.02
NEAR_DUP_RATE = 0.02
DISCOUNT_LINE_RATE = 0.08
DISCOUNT_BAKED_RATE = 0.08
TIP_RATE = 0.65
TIP_FOLDED = {"pos_old": 0.35, "pos_new": 0.15}
COUPLES_RATE = 0.03
TEST_LINES = 10
NOTE_FACT_RATE = 0.06
SEGMENT_FILLED_RATE = 0.15
N_PEOPLE = 450
N_PACKAGES = 14
N_MEMBERS = 8
N_GIFT_CARDS = 150

OLD_HEADER = ["Ticket #", "Line", "Date", "Time", "client_location", "Client ID", "Client", "Phone", "Item",
              "Dept", "Qty", "Price", "Disc", "Total", "Tip", "Pay Type", "Staff", "Status", "Notes"]
NEW_HEADER = ["transaction_id", "line_seq", "txn_ts", "client_location", "customer_id", "customer_full_name",
              "customer_phone", "customer_email", "street_address", "city", "state", "zip", "cust_type",
              "service_desc", "category", "quantity", "unit_price", "discount", "amount_charged", "tip_amount",
              "payment_method", "gift_card_no", "employee", "txn_status", "memo"]
BOOKING_HEADER = ["booking_id", "booked_at", "appt_date", "appt_time", "client_location", "client_name", "phone",
                  "email", "service_requested", "therapist", "client_tag", "zip", "status", "ticket_ref", "notes"]
GIFT_HEADER = ["Card #", "Date Sold", "Sold To", "Buyer Phone", "Amount", "client_location", "Redeemed Date",
               "Redeemed By", "Balance", "Notes"]
SAME_MEANING = [["Ticket #", "transaction_id"], ["Line", "line_seq"], ["Date + Time", "txn_ts"],
                ["Client ID", "customer_id"], ["Client", "customer_full_name"], ["Phone", "customer_phone"],
                ["Item", "service_desc"], ["Dept", "category"], ["Qty", "quantity"], ["Price", "unit_price"],
                ["Disc", "discount"], ["Total", "amount_charged"], ["Tip", "tip_amount"],
                ["Pay Type", "payment_method"], ["Staff", "employee"], ["Status", "txn_status"], ["Notes", "memo"]]

PROBLEMS = {
    "walk_in_no_customer_id": "Line has no customer ID; name blank or a walk-in placeholder",
    "phone_only_identifier": "No customer ID and no real name: the phone number is the only identifier",
    "name_variants": "Known customer's name written differently from their usual form",
    "address_missing": "Identified customer row with no street address and no zip",
    "partial_zip": "Zip is 4 digits, ZIP+4, or sits in the city field",
    "mixed_phone_formats": "Phone not in (206) 555-0123 form",
    "booking_no_checkout": "Booking with no matching checkout (no-show, cancelled, never closed)",
    "checkout_no_booking": "Checkout line whose ticket has no booking",
    "date_format_mmddyyyy": "Date written MM/DD/YYYY",
    "date_format_ddmmyy": "Date written DD-MM-YY",
    "date_format_iso": "Date written ISO YYYY-MM-DD",
    "time_12_hour": "Time written in 12-hour form with AM/PM",
    "excel_serial_date": "Date stored as an Excel serial number",
    "refund_positive_with_note": "Refund recorded as a positive amount with a note (refund, RFND)",
    "void_transaction": "Voided line still present in the export",
    "exact_duplicate": "Exact copy of another row (re-export)",
    "near_duplicate": "Near copy of another row: whitespace, amount format or time changed",
    "tip_folded_into_amount": "Tip included in the amount, tip column blank",
    "tip_separate_column": "Tip recorded in its own column",
    "discount_separate_line": "Discount recorded as its own negative line",
    "discount_baked_into_price": "Discount baked into a lower unit price, no discount recorded",
    "inconsistent_service_name": "Service name differs from the canonical name",
    "staff_name_in_service": "Staff name written inside the service name",
    "package_sold_upfront": "Package sold upfront for its full price",
    "package_redeemed_zero": "Package session redeemed as a $0 line",
    "membership_sold": "Monthly membership charge",
    "membership_redeemed_zero": "Member service redeemed as a $0 line",
    "gift_card_buyer_not_user": "Gift card redeemed by someone other than the buyer",
    "couples_one_invoice_two_people": "Couples treatment: one ticket, two people",
    "test_transaction": "Test or training transaction",
    "amount_text_with_symbols": "Amount stored as text with $ or thousands commas",
    "useful_facts_in_notes": "Free-text note holds a useful fact (zip, referral)",
    "segment_missing": "Customer segment blank",
    "segment_inconsistent_label": "Segment label not in a consistent form",
    "client_location_label_variants": "client_location value differs from the configured location name",
    "schema_drift": "pos_old and pos_new use different column names and formats for the same data",
}


# ---------------------------------------------------------------- true events

@dataclass
class Person:
    pid: int
    first: str
    last: str
    phone: str
    email: str
    street: str
    zip: str
    city: str
    has_address: bool
    partial_zip: str | None
    segment: str
    home_loc: str
    variant_prone: bool
    weight: float

    @property
    def customer_id(self) -> str:
        return f"C{self.pid:04d}"

    @property
    def name(self) -> str:
        return f"{self.first} {self.last}"


@dataclass
class SpaLine:
    desc: str
    dept: str
    category: str
    price: float
    list_price: float
    qty: int = 1
    tip: float = 0.0
    tip_folded: bool = False
    void: bool = False
    notes: str = ""
    payment: str = ""
    gift_card_no: str = ""
    staff: str = ""
    guest_name: str = ""
    tags: set[str] = field(default_factory=set)

    def total(self) -> float:
        return round(self.qty * self.price + (self.tip if self.tip_folded else 0.0), 2)


@dataclass
class Ticket:
    dt: datetime
    loc: str
    person: Person | None
    walkin: str | None  # None, "generic", "phone"
    kind: str
    lines: list[SpaLine] = field(default_factory=list)
    booking: bool = False
    number: str = ""


@dataclass
class Row:
    values: dict[str, Any]
    tags: set[str] = field(default_factory=set)
    extra: dict[str, Any] = field(default_factory=dict)


def build_people(fake: Faker, rng: random.Random) -> list[Person]:
    zips = sorted(SEATTLE_ZIPS)
    near = {"98103", "98107", "98117", "98115", "98105", "98109", "98119", "98199"}
    zip_weights = [6 if z in near else 1 for z in zips]
    phones = rng.sample([f"{a}555{n:04d}" for a in ("206", "425", "253", "360", "564") for n in range(100, 200)],
                        N_PEOPLE)
    people = []
    for i in range(1, N_PEOPLE + 1):
        first, last = fake.first_name(), fake.last_name()
        z = rng.choices(zips, weights=zip_weights, k=1)[0]
        has_addr = rng.random() < ADDRESS_RATE
        partial = rng.choice(["4digit", "zip4", "in_city"]) if has_addr and rng.random() < PARTIAL_ZIP_RATE else None
        people.append(Person(
            pid=i, first=first, last=last, phone=phones[i - 1],
            email=f"{first.lower()}.{last.lower()}{i}@example.com", street=fake.street_address(), zip=z,
            city=SEATTLE_ZIPS[z], has_address=has_addr, partial_zip=partial,
            segment=rng.choices(["Regular", "VIP", "Member"], weights=[8, 1, 1], k=1)[0],
            home_loc="FRE-01" if z in {"98103", "98105", "98115", "98109", "98102", "98112"} or rng.random() < 0.4
            else "BAL-02",
            variant_prone=rng.random() < VARIANT_PRONE_RATE, weight=rng.paretovariate(1.3),
        ))
    return people


def _visit_time(rng: random.Random, day: date) -> datetime:
    return datetime.combine(day, time(rng.randint(9, 19), rng.choice([0, 15, 30, 45])))


def _pick_loc(rng: random.Random, person: Person | None) -> str:
    if person is None:
        return rng.choice(["FRE-01", "BAL-02"])
    return person.home_loc if rng.random() < 0.85 else ("BAL-02" if person.home_loc == "FRE-01" else "FRE-01")


def _service_line(rng: random.Random, key: str, loc: str, price: float | None = None) -> SpaLine:
    name, dept, cat, list_price, _ = SERVICES[key]
    line = SpaLine(name, dept, cat, list_price if price is None else price, list_price, staff=rng.choice(STAFF[loc]))
    line.tags.add(f"svc:{key}")
    return line


def regular_ticket(rng: random.Random, people: list[Person], weights: list[float], day: date) -> Ticket:
    walk = rng.random() < WALKIN_TICKET_RATE
    if walk:
        phone = rng.random() < PHONE_ONLY_WALKIN_RATE
        person = rng.choices(people, weights=weights, k=1)[0] if phone else None
        t = Ticket(_visit_time(rng, day), _pick_loc(rng, person), person, "phone" if phone else "generic", "regular")
    else:
        person = rng.choices(people, weights=weights, k=1)[0]
        t = Ticket(_visit_time(rng, day), _pick_loc(rng, person), person, None, "regular")
    couples = not walk and rng.random() < COUPLES_RATE
    key = "couples" if couples else rng.choices(list(SERVICE_WEIGHTS), weights=list(SERVICE_WEIGHTS.values()))[0]
    lines = [_service_line(rng, key, t.loc)]
    if couples:
        second = _service_line(rng, key, t.loc)
        second.guest_name = f"{rng.choice(PARTNER_FIRST_NAMES)} {person.last}"
        lines.append(second)
        for line in lines:
            line.tags.add("couples_one_invoice_two_people")
    if rng.random() < 0.25:
        name = rng.choice(list(ADDONS))
        lines.append(SpaLine(name, "ADDON", "Add-On", ADDONS[name], ADDONS[name], staff=lines[0].staff))
    if rng.random() < 0.15:
        name = rng.choice(list(RETAIL))
        lines.append(SpaLine(name, "RETAIL", "Retail", RETAIL[name], RETAIL[name]))
    t.lines = lines
    return t


def regular_tickets(rng: random.Random, people: list[Person], start: date, end: date,
                    per_day: float) -> list[Ticket]:
    weights = [p.weight for p in people]
    tickets = []
    day = start
    while day <= end:
        expected = per_day * SEASON[day.month]
        n = int(expected) + (1 if rng.random() < expected - int(expected) else 0)
        tickets.extend(regular_ticket(rng, people, weights, day) for _ in range(n))
        day += timedelta(days=1)
    return tickets


def package_tickets(rng: random.Random, people: list[Person], start: date, end: date) -> list[Ticket]:
    tickets = []
    for person in rng.sample(people, N_PACKAGES):
        name = rng.choice(list(PACKAGES))
        price, sessions = PACKAGES[name]
        day = start + timedelta(days=rng.randint(0, (end - start).days - 120))
        loc = person.home_loc
        sale = SpaLine(name, "PKG", "Package", price, price, tags={"package_sold_upfront"})
        tickets.append(Ticket(_visit_time(rng, day), loc, person, None, "pkg_sale", [sale]))
        for _ in range(rng.randint(2, min(sessions, 5))):
            day += timedelta(days=rng.randint(10, 30))
            if day > end:
                break
            line = _service_line(rng, "massage60", loc, price=0.0)
            line.desc, line.payment = "Pkg Redeem - 60 Min Massage", "Pkg"
            line.tags.add("package_redeemed_zero")
            tickets.append(Ticket(_visit_time(rng, day), loc, person, None, "pkg_redeem", [line]))
    return tickets


def membership_tickets(rng: random.Random, people: list[Person], start: date, end: date) -> list[Ticket]:
    tickets = []
    for person in rng.sample(people, N_MEMBERS):
        loc = person.home_loc
        day = start + timedelta(days=rng.randint(0, (end - start).days - 180))
        for _ in range(rng.randint(5, 10)):
            if day > end:
                break
            charge = SpaLine("Monthly Membership", "MEMB", "Membership", MEMBERSHIP_PRICE, MEMBERSHIP_PRICE,
                             payment="VISA", tags={"membership_sold"})
            tickets.append(Ticket(_visit_time(rng, day), loc, person, None, "memb_charge", [charge]))
            visit = day + timedelta(days=rng.randint(2, 25))
            if visit <= end:
                line = _service_line(rng, rng.choice(["massage60", "facial60"]), loc, price=0.0)
                line.desc, line.payment = f"Member - {line.desc}", "Member"
                line.tags.add("membership_redeemed_zero")
                tickets.append(Ticket(_visit_time(rng, visit), loc, person, None, "memb_redeem", [line]))
            day += timedelta(days=30)
    return tickets


@dataclass
class GiftCard:
    number: str
    sold: date
    buyer: Person
    amount: float
    loc: str
    redeemed: date | None = None
    redeemer: Person | None = None


def gift_cards(rng: random.Random, people: list[Person], start: date, end: date) -> list[GiftCard]:
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    day_weights = [SEASON[d.month] ** 3 for d in days]
    cards = []
    for i in range(N_GIFT_CARDS):
        buyer = rng.choice(people)
        card = GiftCard(f"GC-{1001 + i}", rng.choices(days, weights=day_weights, k=1)[0], buyer,
                        rng.choice(GIFT_AMOUNTS), buyer.home_loc)
        redeem_day = card.sold + timedelta(days=rng.randint(7, 240))
        if rng.random() < 0.75 and redeem_day <= end:
            card.redeemed = redeem_day
            card.redeemer = buyer if rng.random() < 0.40 else rng.choice([p for p in people if p is not buyer])
        cards.append(card)
    return cards


def gift_card_tickets(rng: random.Random, cards: list[GiftCard]) -> list[Ticket]:
    tickets = []
    for card in cards:
        walk = "generic" if rng.random() < 0.4 else None
        sale = SpaLine(f"Gift Card ${card.amount:.0f}", "GC", "Gift Card", card.amount, card.amount)
        tickets.append(Ticket(_visit_time(rng, card.sold), card.loc, None if walk else card.buyer, walk, "gc_sale",
                              [sale]))
        if card.redeemed and card.redeemer:
            key = rng.choice(["massage60", "facial60", "massage90", "pedi"])
            line = _service_line(rng, key, card.loc)
            line.payment, line.gift_card_no = "Gift Card", card.number
            if card.redeemer is not card.buyer:
                line.tags.add("gift_card_buyer_not_user")
            tickets.append(Ticket(_visit_time(rng, card.redeemed), card.loc, card.redeemer, None, "gc_redeem",
                                  [line]))
    return tickets


def refund_tickets(rng: random.Random, tickets: list[Ticket], n: int, end: date) -> list[Ticket]:
    """Refunds recorded as positive amounts with a note, on a later ticket."""
    candidates = [t for t in tickets if t.kind == "regular" and t.dt.date() < end - timedelta(days=10)]
    out = []
    for orig in rng.sample(candidates, n):
        src = orig.lines[0]
        line = SpaLine(src.desc, src.dept, src.category, src.price, src.list_price, staff=src.staff,
                       notes=rng.choice(["refund", "RFND", "Refund - client unhappy", "rfnd per mgr", "REFUND"]),
                       tags=set(t for t in src.tags if t.startswith("svc:")) | {"refund_positive_with_note"})
        out.append(Ticket(orig.dt + timedelta(days=rng.randint(1, 10)), orig.loc, orig.person, orig.walkin,
                          "refund", [line]))
    return out


def test_tickets(rng: random.Random, start: date, end: date) -> list[Ticket]:
    out = []
    for _ in range(TEST_LINES):
        day = start + timedelta(days=rng.randint(0, (end - start).days))
        desc = rng.choice(["TEST", "Training - Massage 60", "test item", "TEST - do not use"])
        line = SpaLine(desc, "SVC", "Massage", rng.choice([0.01, 0.0, 0.01]), 0.0, tags={"test_transaction"})
        t = Ticket(_visit_time(rng, day), rng.choice(["FRE-01", "BAL-02"]), None, "test", "test", [line])
        out.append(t)
    return out


def decorate_lines(rng: random.Random, fake: Faker, tickets: list[Ticket], migration: date) -> None:
    """Tips, discounts, voids, notes: applied per line on the true events."""
    for t in tickets:
        source = "pos_old" if t.dt.date() < migration else "pos_new"
        extra: list[SpaLine] = []
        for line in t.lines:
            is_service = line.dept == "SVC" and line.price > 0 and t.kind not in ("test", "refund")
            if not is_service:
                continue
            roll = rng.random()
            if roll < DISCOUNT_BAKED_RATE:
                line.price = round(line.list_price * rng.choice([0.85, 0.9]), 2)
                line.tags.add("discount_baked_into_price")
            elif roll < DISCOUNT_BAKED_RATE + DISCOUNT_LINE_RATE:
                amt = rng.choice([round(line.list_price * 0.1, 2), 15.0, 20.0])
                extra.append(SpaLine(rng.choice(["DISCOUNT", "Disc 10%", "Promo", "discount"]), "DISC", "Discount",
                                     -amt, -amt, tags={"discount_separate_line"}))
            if rng.random() < TIP_RATE:
                line.tip = round(line.price * rng.uniform(0.15, 0.22), 2)
                if rng.random() < TIP_FOLDED[source]:
                    line.tip_folded = True
                    line.tags.add("tip_folded_into_amount")
                else:
                    line.tags.add("tip_separate_column")
            if t.person and t.walkin is None and rng.random() < NOTE_FACT_RATE:
                line.notes = rng.choice([f"lives in {t.person.zip}", f"referred by {fake.first_name()} "
                                         f"{fake.last_name()[0]}.", f"works near {t.person.zip}",
                                         f"moved, now in {t.person.zip}"])
                line.tags.add("useful_facts_in_notes")
            if rng.random() < VOID_RATE:
                line.void = True
                line.tags.add("void_transaction")
            if not line.payment:
                line.payment = rng.choice(["VISA", "VISA", "MC", "AMEX", "CASH"])
        t.lines.extend(extra)
        for line in t.lines:
            if not line.payment:
                line.payment = t.lines[0].payment or rng.choice(["VISA", "MC", "CASH"])


# ---------------------------------------------------------------- rendering helpers

def phone_text(rng: random.Random, digits: str) -> tuple[str, bool]:
    a, b, c = digits[:3], digits[3:6], digits[6:]
    fmt = rng.choices(["({a}) {b}-{c}", "{a}.{b}.{c}", "{a}{b}{c}", "+1 {a}-{b}-{c}", "{a}-{b}-{c}"],
                      weights=[4, 2, 2, 1, 2], k=1)[0]
    return fmt.format(a=a, b=b, c=c), fmt != "({a}) {b}-{c}"


def name_text(rng: random.Random, p: Person) -> str:
    if not p.variant_prone or rng.random() < 0.4:
        return p.name
    return rng.choice([f"{p.first[0]}. {p.last}", f" {p.first.lower()} {p.last.lower()}", f"{p.last}, {p.first}",
                       p.name.upper(), f"{p.first}  {p.last}"])


def service_desc(rng: random.Random, line: SpaLine) -> str:
    key = next((t[4:] for t in line.tags if t.startswith("svc:")), None)
    if key is None or line.price == 0 and line.desc.startswith(("Pkg", "Member")):
        return line.desc
    variant = rng.choice(SERVICES[key][4])
    if "{staff}" in variant:
        line.tags.add("staff_name_in_service")
        variant = variant.format(staff=line.staff)
    if variant != SERVICES[key][0]:
        line.tags.add("inconsistent_service_name")
    return variant


def location_text(rng: random.Random, source: str, loc: str) -> str:
    return rng.choice(LOCATION_LABELS[source][loc])


def segment_text(rng: random.Random, p: Person | None) -> str:
    if p is None or rng.random() > SEGMENT_FILLED_RATE:
        return ""
    return rng.choice(SEGMENT_LABELS[p.segment])


def zip_fields(p: Person | None) -> tuple[str, str, str, str]:
    """street, city, state, zip as the new POS shows them."""
    if p is None or not p.has_address:
        return "", "", "", ""
    if p.partial_zip == "4digit":
        return p.street, p.city, "WA", p.zip[:4]
    if p.partial_zip == "zip4":
        return p.street, p.city, "WA", f"{p.zip}-{sum(map(ord, p.street)) % 9000 + 1000}"
    if p.partial_zip == "in_city":
        return p.street, f"{p.city} {p.zip}", "WA", ""
    return p.street, p.city, "WA", p.zip


def customer_fields(rng: random.Random, t: Ticket, line: SpaLine, row: Row) -> tuple[str, str, str]:
    """customer_id, name, phone for one line, with problem tags."""
    if t.kind == "test":
        return "", rng.choice(["TEST", "training", "Test Customer"]), ""
    if t.walkin is not None or t.person is None:
        row.tags.add("walk_in_no_customer_id")
        name = rng.choice(WALKIN_NAMES)
        if t.walkin == "phone" and t.person:
            phone, odd = phone_text(rng, t.person.phone)
            row.tags.add("phone_only_identifier")
            row.extra["true_person"] = t.person.customer_id
            if odd:
                row.tags.add("mixed_phone_formats")
            return "", name, phone
        return "", name, ""
    p = t.person
    if line.guest_name:  # second person of a couples ticket
        row.tags.add("walk_in_no_customer_id")
        return "", rng.choice([line.guest_name, line.guest_name, "guest of " + p.first, ""]), ""
    name = name_text(rng, p)
    if name != p.name:
        row.tags.add("name_variants")
        row.extra["true_person"] = p.customer_id
    phone, odd = phone_text(rng, p.phone) if rng.random() < 0.8 else ("", False)
    if odd:
        row.tags.add("mixed_phone_formats")
    return p.customer_id, name, phone


# ---------------------------------------------------------------- source renderers

def render_pos_old(rng: random.Random, tickets: list[Ticket]) -> list[Row]:
    rows = []
    for t in tickets:
        for n, line in enumerate(t.lines, start=1):
            row = Row({})
            cid, name, phone = customer_fields(rng, t, line, row)
            desc = service_desc(rng, line)
            notes = line.notes
            if line.gift_card_no:
                notes = (notes + " " if notes else "") + f"GC #{line.gift_card_no[3:]}"
            if line.guest_name:
                notes = notes or f"couples w/ {t.person.first if t.person else ''}"
            total = line.total()
            row.values = {
                "Ticket #": t.number, "Line": str(n), "Date": t.dt.strftime("%m/%d/%Y"),
                "Time": t.dt.strftime("%I:%M %p").lstrip("0"), "client_location": location_text(rng, "pos_old", t.loc),
                "Client ID": cid, "Client": name, "Phone": phone, "Item": desc, "Dept": line.dept,
                "Qty": str(line.qty), "Price": money_text(line.price), "Disc": "", "Total": money_text(total),
                "Tip": money_text(line.tip) if line.tip and not line.tip_folded else "",
                "Pay Type": line.payment, "Staff": line.staff, "Status": "VOID" if line.void else "Complete",
                "Notes": notes,
            }
            row.tags |= {"date_format_mmddyyyy", "time_12_hour"}
            finish_row(row, line, t)
            rows.append(row)
    return rows


def _new_ts(rng: random.Random, dt: datetime, row: Row) -> str:
    style = rng.choices(["iso", "ddmmyy", "iso12"], weights=[60, 25, 15], k=1)[0]
    if style == "iso":
        row.tags.add("date_format_iso")
        return dt.strftime("%Y-%m-%dT%H:%M:%S")
    if style == "ddmmyy":
        row.tags.add("date_format_ddmmyy")
        return dt.strftime("%d-%m-%y %H:%M")
    row.tags |= {"date_format_iso", "time_12_hour"}
    return f"{dt:%Y-%m-%d} {dt.strftime('%I:%M %p').lstrip('0')}"


def render_pos_new(rng: random.Random, tickets: list[Ticket]) -> list[Row]:
    rows = []
    for t in tickets:
        for n, line in enumerate(t.lines, start=1):
            row = Row({})
            cid, name, phone = customer_fields(rng, t, line, row)
            known = t.person if cid else None
            street, city, state, zip_code = zip_fields(known)
            total = line.total()
            amount = money_text(total) if abs(total) >= 1000 or rng.random() < 0.2 else money(total)
            row.values = {
                "transaction_id": t.number, "line_seq": str(n), "txn_ts": _new_ts(rng, t.dt, row),
                "client_location": location_text(rng, "pos_new", t.loc), "customer_id": cid,
                "customer_full_name": name, "customer_phone": phone,
                "customer_email": known.email if known and rng.random() < 0.6 else "",
                "street_address": street, "city": city, "state": state, "zip": zip_code,
                "cust_type": segment_text(rng, known), "service_desc": service_desc(rng, line),
                "category": line.category, "quantity": str(line.qty), "unit_price": money(line.price),
                "discount": "0.00", "amount_charged": amount,
                "tip_amount": money(line.tip) if line.tip and not line.tip_folded else "",
                "payment_method": line.payment, "gift_card_no": line.gift_card_no, "employee": line.staff,
                "txn_status": "voided" if line.void else "completed",
                "memo": line.notes or (f"couples w/ {t.person.first}" if line.guest_name and t.person else ""),
            }
            if known:
                if not known.has_address:
                    row.tags.add("address_missing")
                elif known.partial_zip:
                    row.tags.add("partial_zip")
            finish_row(row, line, t)
            rows.append(row)
    return rows


def finish_row(row: Row, line: SpaLine, t: Ticket) -> None:
    row.tags |= {tag for tag in line.tags if not tag.startswith("svc:")}
    if not t.booking:
        row.tags.add("checkout_no_booking")
    row.extra["ticket"] = t.number


def tag_from_values(rows: list[Row], source: str, amount_col: str, segment_col: str | None,
                    location_names: dict[str, str]) -> None:
    """Problems that can be read straight off the rendered text."""
    names = set(location_names.values())
    for row in rows:
        v = row.values
        if "$" in v[amount_col] or "," in v[amount_col]:
            row.tags.add("amount_text_with_symbols")
        else:
            row.tags.discard("amount_text_with_symbols")
        if segment_col is not None:
            label = v[segment_col]
            row.tags.discard("segment_missing")
            row.tags.discard("segment_inconsistent_label")
            if label == "":
                row.tags.add("segment_missing")
            elif label not in ("VIP", "Member", "Regular"):
                row.tags.add("segment_inconsistent_label")
        if v["client_location"] not in names:
            row.tags.add("client_location_label_variants")
        else:
            row.tags.discard("client_location_label_variants")


def add_duplicates(rng: random.Random, rows: list[Row], time_col: str, amount_col: str, name_col: str) -> list[Row]:
    """Insert exact and near copies a few rows after the original (re-exports)."""
    n = len(rows)
    picks = rng.sample(range(n), round(n * (EXACT_DUP_RATE + NEAR_DUP_RATE)))
    n_exact = round(n * EXACT_DUP_RATE)
    inserts: dict[int, list[Row]] = {}
    for k, idx in enumerate(picks):
        orig = rows[idx]
        copy = Row(dict(orig.values), set(orig.tags), dict(orig.extra))
        copy.tags.discard("exact_duplicate")
        copy.tags.discard("near_duplicate")
        if k < n_exact:
            copy.tags.add("exact_duplicate")
        else:
            copy.tags.add("near_duplicate")
            _perturb(rng, copy, time_col, amount_col, name_col)
        copy.extra["duplicate_of"] = orig
        inserts.setdefault(min(n - 1, idx + rng.randint(0, 4)), []).append(copy)
    out = []
    for i, row in enumerate(rows):
        out.append(row)
        out.extend(inserts.get(i, []))
    return out


def _perturb(rng: random.Random, row: Row, time_col: str, amount_col: str, name_col: str) -> None:
    v = row.values
    choice = rng.choice(["space", "amount", "time"])
    if choice == "space" or (choice == "amount" and not v[amount_col]):
        v[name_col] = v[name_col] + " "
    elif choice == "amount":
        amt = v[amount_col]
        v[amount_col] = amt.replace("$", "").replace(",", "") if "$" in amt else "$" + amt
    else:
        v[time_col] = v[time_col] + " "


# ---------------------------------------------------------------- bookings and gift cards

def render_bookings(rng: random.Random, tickets: list[Ticket], people: list[Person], start: date,
                    end: date) -> list[Row]:
    booked = [t for t in tickets if t.booking]
    n_noshow = round(len(booked) * NO_SHOW_SHARE / (1 - NO_SHOW_SHARE))
    weights = [p.weight for p in people]
    entries: list[tuple[datetime, str, Person, str, Ticket | None]] = []
    for t in booked:
        key = next((x[4:] for line in t.lines for x in line.tags if x.startswith("svc:")), "massage60")
        entries.append((t.dt, t.loc, t.person, key, t))  # type: ignore[arg-type]
    for _ in range(n_noshow):
        p = rng.choices(people, weights=weights, k=1)[0]
        day = start + timedelta(days=rng.randint(0, (end - start).days))
        key = rng.choices(list(SERVICE_WEIGHTS), weights=list(SERVICE_WEIGHTS.values()))[0]
        entries.append((_visit_time(rng, day), _pick_loc(rng, p), p, key, None))
    entries.sort(key=lambda e: (e[0], e[2].pid))
    rows = []
    for n, (dt, loc, p, key, ticket) in enumerate(entries, start=1):
        row = Row({})
        booked_at = dt - timedelta(days=rng.randint(1, 20), hours=rng.randint(0, 8), minutes=rng.randint(0, 59))
        appt_date, appt_time = _booking_date(rng, dt, row)
        phone, odd = phone_text(rng, p.phone)
        if odd:
            row.tags.add("mixed_phone_formats")
        name = name_text(rng, p)
        if name != p.name:
            row.tags.add("name_variants")
            row.extra["true_person"] = p.customer_id
        _, _, _, zip_code = zip_fields(p)
        if not p.has_address:
            row.tags.add("address_missing")
        elif p.partial_zip:
            row.tags.add("partial_zip")
        variant = rng.choice(SERVICES[key][4])
        staff = rng.choice(STAFF[loc])
        if "{staff}" in variant:
            row.tags.add("staff_name_in_service")
            variant = variant.format(staff=staff)
        if variant != SERVICES[key][0]:
            row.tags.add("inconsistent_service_name")
        note = ""
        if rng.random() < NOTE_FACT_RATE:
            note = rng.choice([f"lives in {p.zip}", f"referred by {p.first[0]}. friend", "first visit"])
            if "first visit" not in note:
                row.tags.add("useful_facts_in_notes")
        if ticket is None:
            status = rng.choice(["No Show", "No Show", "Cancelled", "Booked"])
            row.tags.add("booking_no_checkout")
        else:
            status = rng.choice(["Completed", "Completed", "Checked In", "Confirmed"])
        row.values = {
            "booking_id": f"BK-{n:05d}", "booked_at": booked_at.strftime("%Y-%m-%d %H:%M"),
            "appt_date": appt_date, "appt_time": appt_time,
            "client_location": location_text(rng, "bookings", loc), "client_name": name, "phone": phone,
            "email": p.email if rng.random() < 0.7 else "", "service_requested": variant,
            "therapist": staff if ticket is None else (ticket.lines[0].staff or staff),
            "client_tag": segment_text(rng, p), "zip": zip_code if p.partial_zip != "in_city" else "",
            "status": status, "ticket_ref": ticket.number if ticket and rng.random() < 0.5 else "", "notes": note,
        }
        if p.partial_zip == "in_city" and p.has_address:
            row.values["zip"] = ""
            row.values["notes"] = (note + "; " if note else "") + f"{p.city} {p.zip}"
        row.extra["ticket"] = ticket.number if ticket else ""
        rows.append(row)
    return rows


def _booking_date(rng: random.Random, dt: datetime, row: Row) -> tuple[str, str]:
    style = rng.choices(["mdy", "iso", "dmy"], weights=[50, 30, 20], k=1)[0]
    if style == "mdy":
        row.tags.add("date_format_mmddyyyy")
        d = dt.strftime("%m/%d/%Y")
    elif style == "iso":
        row.tags.add("date_format_iso")
        d = dt.strftime("%Y-%m-%d")
    else:
        row.tags.add("date_format_ddmmyy")
        d = dt.strftime("%d-%m-%y")
    if rng.random() < 0.7:
        row.tags.add("time_12_hour")
        return d, dt.strftime("%I:%M %p").lstrip("0")
    return d, dt.strftime("%H:%M")


def excel_serial(d: date) -> int:
    return (d - date(1899, 12, 30)).days


def render_gift_cards(rng: random.Random, cards: list[GiftCard]) -> list[Row]:
    rows = []
    for card in sorted(cards, key=lambda c: (c.sold, c.number)):
        row = Row({}, {"excel_serial_date"})
        buyer = name_text(rng, card.buyer)
        if buyer != card.buyer.name:
            row.tags.add("name_variants")
        phone, odd = phone_text(rng, card.buyer.phone) if rng.random() < 0.7 else ("", False)
        if odd:
            row.tags.add("mixed_phone_formats")
        redeemer = name_text(rng, card.redeemer) if card.redeemer else None
        if card.redeemer and card.redeemer is not card.buyer:
            row.tags.add("gift_card_buyer_not_user")
        amount: Any = card.amount if rng.random() < 0.8 else f"${card.amount:.0f}"
        if isinstance(amount, str):
            row.tags.add("amount_text_with_symbols")
        loc_label = location_text(rng, "gift_cards", card.loc)
        row.tags.add("client_location_label_variants")
        row.values = {
            "Card #": card.number[3:], "Date Sold": excel_serial(card.sold), "Sold To": buyer,
            "Buyer Phone": phone or None, "Amount": amount, "client_location": loc_label,
            "Redeemed Date": excel_serial(card.redeemed) if card.redeemed else None,
            "Redeemed By": redeemer, "Balance": 0 if card.redeemed else card.amount,
            "Notes": rng.choice([None, None, None, "bday gift", "for mom", "xmas", "corporate order"]),
        }
        rows.append(row)
    return rows


# ---------------------------------------------------------------- main

def build_tickets(rng: random.Random, fake: Faker, people: list[Person], gen: dict[str, Any]) -> list[Ticket]:
    start, end = parse_date(gen["start_date"]), parse_date(gen["end_date"])
    migration = parse_date(gen["migration_date"])
    target = gen["row_target"]
    base_target = round(target / (1 + EXACT_DUP_RATE + NEAR_DUP_RATE))

    special = package_tickets(rng, people, start, end) + membership_tickets(rng, people, start, end)
    cards = gift_cards(rng, people, start, end)
    special += gift_card_tickets(rng, cards) + test_tickets(rng, start, end)
    regular = regular_tickets(rng, people, start, end, per_day=1.6)

    # Decide bookings and refunds, then thin regular tickets to the line target.
    n_refunds = round(target * REFUND_RATE)
    def lines_now() -> int:
        return sum(len(t.lines) for t in regular + special) + n_refunds + _expected_discount_lines(regular)
    while lines_now() > base_target:
        regular.pop(rng.randrange(len(regular)))
    refunds = refund_tickets(rng, regular, n_refunds, end)
    tickets = sorted(regular + special + refunds, key=lambda t: (t.dt, t.kind))
    for t in tickets:
        if t.kind in ("regular", "pkg_redeem", "memb_redeem", "gc_redeem") and t.walkin is None:
            t.booking = rng.random() < BOOKED_RATE
    decorate_lines(rng, fake, tickets, migration)
    _number(tickets, migration)
    gen["_cards"] = cards
    return tickets


def _expected_discount_lines(tickets: list[Ticket]) -> int:
    return round(sum(1 for t in tickets for l in t.lines if l.dept == "SVC") * DISCOUNT_LINE_RATE)


def _number(tickets: list[Ticket], migration: date) -> None:
    old = new = 0
    for t in tickets:
        if t.dt.date() < migration:
            old += 1
            t.number = str(10000 + old)
        else:
            new += 1
            t.number = f"TXN{new:06d}"


def generate(client: dict[str, Any], raw_root: Path) -> dict[str, Any]:
    gen = dict(client["generator"])
    rng, fake = make_rng(gen["seed"]), make_faker(gen["seed"])
    start, end = parse_date(gen["start_date"]), parse_date(gen["end_date"])
    migration = parse_date(gen["migration_date"])
    loc_names = {l["client_location_id"]: l["location_name"] for l in client["client_locations"]}

    people = build_people(fake, rng)
    tickets = build_tickets(rng, fake, people, gen)
    old_t = [t for t in tickets if t.dt.date() < migration]
    new_t = [t for t in tickets if t.dt.date() >= migration]

    pos_old = render_pos_old(rng, old_t)
    tag_from_values(pos_old, "pos_old", "Total", None, loc_names)
    pos_old = add_duplicates(rng, pos_old, "Time", "Total", "Client")
    tag_from_values(pos_old, "pos_old", "Total", None, loc_names)

    pos_new = render_pos_new(rng, new_t)
    tag_from_values(pos_new, "pos_new", "amount_charged", "cust_type", loc_names)
    pos_new = add_duplicates(rng, pos_new, "txn_ts", "amount_charged", "customer_full_name")
    tag_from_values(pos_new, "pos_new", "amount_charged", "cust_type", loc_names)

    bookings = render_bookings(rng, tickets, people, start, end)
    tag_from_values(bookings, "bookings", "booking_id", "client_tag", loc_names)
    cards = render_gift_cards(rng, gen["_cards"])

    sources = {
        "pos_old": (OLD_HEADER, pos_old, "csv"), "pos_new": (NEW_HEADER, pos_new, "csv"),
        "bookings": (BOOKING_HEADER, bookings, "csv"), "gift_cards": (GIFT_HEADER, cards, "xlsx"),
    }
    m = Manifest(client["client_id"], gen["seed"], gen["load_date"])
    for problem, desc in PROBLEMS.items():
        m.describe(problem, desc)
    for source, (_, rows, _) in sources.items():
        record_rows(m, source, rows)
    m.set_count("schema_drift", len(SAME_MEANING),
                {"pos_old_columns": OLD_HEADER, "pos_new_columns": NEW_HEADER, "same_meaning": SAME_MEANING,
                 "pos_new_only": ["customer_email", "street_address", "city", "state", "zip", "cust_type",
                                  "gift_card_no"]})
    return write_all(client, raw_root, m, sources)


def record_rows(m: Manifest, source: str, rows: list[Row]) -> None:
    index = {id(r): n for n, r in enumerate(rows, start=1)}
    for n, row in enumerate(rows, start=1):
        for tag in sorted(row.tags):
            extra: dict[str, Any] = {}
            if tag in ("exact_duplicate", "near_duplicate"):
                extra["duplicate_of_row"] = index[id(row.extra["duplicate_of"])]
            if tag in ("name_variants", "phone_only_identifier") and "true_person" in row.extra:
                extra["true_customer_id"] = row.extra["true_person"]
            m.add_row(tag, source, n, **extra)


def write_all(client: dict[str, Any], raw_root: Path, m: Manifest,
              sources: dict[str, tuple[list[str], list[Row], str]]) -> dict[str, Any]:
    load_date = client["generator"]["load_date"]
    client_root = raw_root / client["client_id"]
    sheets = {s["source_system"]: s.get("sheet", "Sheet1") for s in client["sources"]}
    counts = {}
    for source, (header, rows, fmt) in sources.items():
        values = [[r.values[c] for c in header] for r in rows]
        data = xlsx_bytes(sheets[source], header, values) if fmt == "xlsx" else csv_bytes(header, values)
        path = raw_path(raw_root, client["client_id"], source, load_date, f"{source}_{load_date}.{fmt}")
        land_file(path, data)
        m.add_file(source, path, len(rows), sha256_bytes(data), client_root)
        counts[source] = len(rows)
    land_file(client_root / "_manifest.json", m.to_bytes())
    return counts

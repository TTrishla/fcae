"""demo_foodhub: a regional food hub in Northeast Ohio. Clean data, ~1,000 lines.

Sources: invoicing (B2B), online_orders (B2C households), customers, products.
A handful of minor issues are injected on purpose and listed in the manifest.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from faker import Faker

from .common import (
    NE_OHIO_ZIPS,
    Manifest,
    csv_bytes,
    land_file,
    make_faker,
    make_rng,
    money,
    parse_date,
    raw_path,
    sha256_bytes,
)

TXN_HEADER = [
    "invoice_id", "line_id", "invoice_date", "customer_id", "product_id", "quantity",
    "unit_price", "discount_amount", "amount", "client_location_id", "original_invoice_id",
]
CUSTOMER_HEADER = [
    "customer_id", "customer_name", "segment",
    "delivery_street", "delivery_city", "delivery_state", "delivery_zip",
    "billing_street", "billing_city", "billing_state", "billing_zip",
]
PRODUCT_HEADER = ["product_id", "product_name", "category", "sub_category", "unit"]

# Monthly demand index: produce peaks in summer and fall.
SEASON = {1: 0.6, 2: 0.6, 3: 0.7, 4: 0.8, 5: 0.95, 6: 1.2, 7: 1.4, 8: 1.5, 9: 1.45, 10: 1.3, 11: 0.95, 12: 0.7}

# name, category, sub_category, unit, price, summer/fall produce?
PRODUCTS: list[tuple[str, str, str, str, float, bool]] = [
    ("Heirloom Tomatoes", "Produce", "Vegetables", "case", 38.0, True),
    ("Sweet Corn", "Produce", "Vegetables", "case", 24.0, True),
    ("Zucchini", "Produce", "Vegetables", "case", 22.0, True),
    ("Green Beans", "Produce", "Vegetables", "case", 28.0, True),
    ("Bell Peppers", "Produce", "Vegetables", "case", 32.0, True),
    ("Butternut Squash", "Produce", "Vegetables", "case", 26.0, True),
    ("Russet Potatoes", "Produce", "Root Vegetables", "50 lb bag", 30.0, False),
    ("Yellow Onions", "Produce", "Root Vegetables", "50 lb bag", 27.0, False),
    ("Carrots", "Produce", "Root Vegetables", "25 lb bag", 21.0, False),
    ("Mixed Salad Greens", "Produce", "Leafy Greens", "case", 34.0, True),
    ("Kale", "Produce", "Leafy Greens", "case", 29.0, True),
    ("Romaine Lettuce", "Produce", "Leafy Greens", "case", 31.0, True),
    ("Honeycrisp Apples", "Produce", "Fruit", "case", 42.0, True),
    ("Strawberries", "Produce", "Fruit", "flat", 36.0, True),
    ("Blueberries", "Produce", "Fruit", "flat", 48.0, True),
    ("Peaches", "Produce", "Fruit", "case", 40.0, True),
    ("Pumpkins", "Produce", "Fruit", "bin", 55.0, True),
    ("Whole Milk", "Dairy & Eggs", "Milk", "case", 26.0, False),
    ("Greek Yogurt", "Dairy & Eggs", "Yogurt", "case", 33.0, False),
    ("Cheddar Cheese", "Dairy & Eggs", "Cheese", "5 lb block", 29.0, False),
    ("Free-Range Eggs", "Dairy & Eggs", "Eggs", "15 dozen", 45.0, False),
    ("Butter", "Dairy & Eggs", "Butter", "case", 52.0, False),
    ("Ground Beef", "Meat & Poultry", "Beef", "10 lb", 58.0, False),
    ("Whole Chickens", "Meat & Poultry", "Poultry", "case", 64.0, False),
    ("Pork Chops", "Meat & Poultry", "Pork", "10 lb", 54.0, False),
    ("Breakfast Sausage", "Meat & Poultry", "Pork", "10 lb", 47.0, False),
    ("Sourdough Bread", "Bakery", "Bread", "dozen", 36.0, False),
    ("Whole Wheat Rolls", "Bakery", "Bread", "4 dozen", 28.0, False),
    ("Apple Cider Donuts", "Bakery", "Pastry", "dozen", 18.0, True),
    ("Maple Syrup", "Pantry", "Sweeteners", "case", 72.0, False),
    ("Local Honey", "Pantry", "Sweeteners", "case", 66.0, False),
    ("Dry Black Beans", "Pantry", "Dry Goods", "25 lb bag", 39.0, False),
    ("Rolled Oats", "Pantry", "Dry Goods", "25 lb bag", 33.0, False),
    ("Tomato Sauce", "Pantry", "Canned Goods", "case", 31.0, False),
    ("Vegetable Soup", "Prepared Foods", "Soups", "case", 44.0, False),
    ("Farm Box Small", "Prepared Foods", "Produce Boxes", "box", 29.0, True),
    ("Farm Box Large", "Prepared Foods", "Produce Boxes", "box", 49.0, True),
]

SEGMENT_COUNTS = {"grocer": 7, "restaurant": 10, "school": 5, "food bank": 3}
HOUSEHOLD_COUNT = 120
CADENCE_DAYS = {"grocer": [7, 14], "restaurant": [7, 14, 28], "school": [14, 28], "food bank": [28, 56]}
REFUND_RATE = 0.02


@dataclass
class Line:
    invoice_id: str
    line_id: int
    invoice_date: date
    customer_id: str
    product_id: str
    quantity: int
    unit_price: float
    discount: float
    original_invoice_id: str = ""

    @property
    def amount(self) -> float:
        return round(self.quantity * self.unit_price - self.discount, 2)

    def as_row(self, location_id: str) -> list[Any]:
        return [
            self.invoice_id, str(self.line_id), self.invoice_date.isoformat(), self.customer_id,
            self.product_id, str(self.quantity), money(self.unit_price), money(self.discount),
            money(self.amount), location_id, self.original_invoice_id,
        ]


# ---------------------------------------------------------------- masters

def build_products() -> list[dict[str, Any]]:
    return [
        {"product_id": f"P-{i:03d}", "product_name": n, "category": c, "sub_category": s,
         "unit": u, "price": p, "seasonal": seas}
        for i, (n, c, s, u, p, seas) in enumerate(PRODUCTS, start=1)
    ]


def _address(fake: Faker, rng: random.Random, zips: list[str]) -> dict[str, str]:
    zip_code = rng.choice(zips)
    return {"street": fake.street_address(), "city": NE_OHIO_ZIPS[zip_code], "state": "OH", "zip": zip_code}


def _business_name(fake: Faker, rng: random.Random, segment: str, city: str) -> str:
    last = fake.last_name()
    if segment == "grocer":
        return rng.choice([f"{last} Family Market", f"{city} Fresh Grocer", f"{last}'s Corner Market"])
    if segment == "restaurant":
        return rng.choice([f"The {fake.word().title()} Table", f"{last}'s Kitchen", f"{city} Bistro", f"Cafe {last}"])
    if segment == "school":
        return rng.choice([f"{city} Elementary School", f"{city} Middle School", f"{last} Academy"])
    return f"{city} Community Food Pantry"


def build_customers(fake: Faker, rng: random.Random) -> list[dict[str, Any]]:
    zips = sorted(NE_OHIO_ZIPS)
    customers: list[dict[str, Any]] = []
    used_names: set[str] = set()
    seq = 1
    for segment, count in SEGMENT_COUNTS.items():
        for _ in range(count):
            delivery = _address(fake, rng, zips)
            # Schools bill to the district office; some grocers bill to a head office.
            separate_billing = segment == "school" or (segment == "grocer" and rng.random() < 0.3)
            billing = _address(fake, rng, zips) if separate_billing else delivery
            name = _business_name(fake, rng, segment, delivery["city"])
            while name in used_names:
                name = _business_name(fake, rng, segment, delivery["city"])
            used_names.add(name)
            customers.append({
                "customer_id": f"C-{seq:04d}",
                "customer_name": name,
                "segment": segment, "delivery": delivery, "billing": billing,
                "cadence": rng.choice(CADENCE_DAYS[segment]),
            })
            seq += 1
    for i in range(1, HOUSEHOLD_COUNT + 1):
        addr = _address(fake, rng, zips)
        name = fake.name()
        while name in used_names:
            name = fake.name()
        used_names.add(name)
        customers.append({
            "customer_id": f"H-{i:04d}", "customer_name": name, "segment": "household",
            "delivery": addr, "billing": addr, "cadence": None,
        })
    return customers


# ---------------------------------------------------------------- transactions

def _pick_product(rng: random.Random, products: list[dict[str, Any]], day: date) -> dict[str, Any]:
    weights = [(SEASON[day.month] if p["seasonal"] else 1.0) for p in products]
    return rng.choices(products, weights=weights, k=1)[0]


def _order_lines(rng: random.Random, products: list[dict[str, Any]], day: date,
                 n_lines: int, qty_range: tuple[int, int]) -> list[tuple[dict[str, Any], int]]:
    chosen: dict[str, tuple[dict[str, Any], int]] = {}
    while len(chosen) < n_lines:
        p = _pick_product(rng, products, day)
        chosen.setdefault(p["product_id"], (p, rng.randint(*qty_range)))
    return list(chosen.values())


def b2b_orders(rng: random.Random, customers: list[dict[str, Any]], start: date,
               end: date) -> list[tuple[date, str]]:
    """Standing orders on each customer's cadence, thinned by season."""
    orders: list[tuple[date, str]] = []
    peak = max(SEASON.values())
    for c in customers:
        if c["cadence"] is None:
            continue
        # Half the accounts have been buying since the start of the history.
        active_from = start if rng.random() < 0.5 else start + timedelta(days=rng.randint(30, 400))
        active_to = end if rng.random() < 0.6 else end - timedelta(days=rng.randint(30, 300))
        day = active_from + timedelta(days=rng.randint(0, c["cadence"] - 1))
        while day <= active_to:
            if rng.random() < SEASON[day.month] / peak:
                orders.append((day, c["customer_id"]))
            day += timedelta(days=c["cadence"])
    return orders


def household_orders(rng: random.Random, customers: list[dict[str, Any]], start: date,
                     end: date, n_orders: int) -> list[tuple[date, str]]:
    households = [c["customer_id"] for c in customers if c["segment"] == "household"]
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    weights = [SEASON[d.month] for d in days]
    # Some households order often, most a few times.
    hh_weights = [rng.paretovariate(1.5) for _ in households]
    return [(rng.choices(days, weights=weights, k=1)[0], rng.choices(households, weights=hh_weights, k=1)[0])
            for _ in range(n_orders)]


def build_lines(rng: random.Random, products: list[dict[str, Any]], orders: list[tuple[date, str]],
                prefix: str, first_id: int, lines_per_order: tuple[int, int],
                qty_range: tuple[int, int], target: int) -> list[Line]:
    orders = sorted(orders)
    raw: list[list[Line]] = []
    for day, cust in orders:
        n = rng.randint(*lines_per_order)
        inv_lines = []
        for idx, (p, qty) in enumerate(_order_lines(rng, products, day, n, qty_range), start=1):
            discount = round(qty * p["price"] * 0.05, 2) if rng.random() < 0.08 else 0.0
            inv_lines.append(Line("", idx, day, cust, p["product_id"], qty, p["price"], discount))
        raw.append(inv_lines)
    # Thin whole invoices at random until we are at the line target (minus room for refunds).
    n_refunds = round(target * REFUND_RATE)
    base_target = target - n_refunds
    while sum(len(i) for i in raw) > base_target:
        raw.pop(rng.randrange(len(raw)))
    lines: list[Line] = []
    for n, inv in enumerate(raw):
        inv_id = f"{prefix}-{first_id + n}"
        for line in inv:
            line.invoice_id = inv_id
            lines.append(line)
    return lines + _refunds(rng, lines, prefix, n_refunds)


def _refunds(rng: random.Random, lines: list[Line], prefix: str, n: int) -> list[Line]:
    """Credit memos: negative quantity and amount, pointing to the original invoice."""
    refunds = []
    for k, orig in enumerate(rng.sample(lines, n), start=1):
        qty = -rng.randint(1, max(1, orig.quantity))
        refunds.append(Line(f"CR-{prefix}-{k:04d}", 1, orig.invoice_date + timedelta(days=rng.randint(1, 7)),
                            orig.customer_id, orig.product_id, qty, orig.unit_price, 0.0, orig.invoice_id))
    return refunds


def sort_lines(lines: list[Line]) -> list[Line]:
    return sorted(lines, key=lambda l: (l.invoice_date, l.invoice_id, l.line_id))


# ---------------------------------------------------------------- minor issues

def describe_problems(m: Manifest) -> None:
    m.describe("refund_lines", "Not an error: refunds recorded as negative quantity and amount, with original_invoice_id")
    m.describe("customer_name_trailing_space", "Minor: one customer name has a trailing space")
    m.describe("duplicate_product_name", "Minor: two product IDs whose names differ only by case")
    m.describe("missing_street_address", "Minor: one household has no street address (zip, city, state present)")
    m.describe("exact_duplicate_line", "Minor: one online order line exported twice")


def inject_minor_issues(rng: random.Random, customers: list[dict[str, Any]],
                        products: list[dict[str, Any]], online: list[Line]) -> dict[str, Any]:
    """Apply the handful of minor issues. Returns ids needed to find their rows."""
    b2b = [c for c in customers if c["segment"] != "household"]
    trailing = rng.choice(b2b)
    trailing["customer_name"] += " "

    apples = next(p for p in products if p["product_name"] == "Honeycrisp Apples")
    dup = dict(apples, product_id=f"P-{len(products) + 1:03d}", product_name="Honeycrisp apples")
    products.append(dup)
    pool = [l for l in online if l.product_id == apples["product_id"] and not l.original_invoice_id]
    for line in rng.sample(pool, min(2, len(pool))):
        line.product_id = dup["product_id"]

    households = [c for c in customers if c["segment"] == "household"]
    no_street = rng.choice(households)
    no_street["delivery"] = dict(no_street["delivery"], street="")
    no_street["billing"] = no_street["delivery"]

    dup_line = rng.choice([l for l in online if l.quantity > 0])
    online.insert(online.index(dup_line) + 1, dup_line)
    return {"trailing": trailing["customer_id"], "dup_product": dup["product_id"],
            "no_street": no_street["customer_id"], "dup_line": dup_line}


# ---------------------------------------------------------------- main

def generate(client: dict[str, Any], raw_root: Path) -> dict[str, Any]:
    gen = client["generator"]
    rng, fake = make_rng(gen["seed"]), make_faker(gen["seed"])
    start, end = parse_date(gen["start_date"]), parse_date(gen["end_date"])
    location_id = client["client_locations"][0]["client_location_id"]
    b2b_target = round(gen["row_target"] * gen["b2b_share"])
    b2c_target = gen["row_target"] - b2b_target

    products = build_products()
    customers = build_customers(fake, rng)
    invoicing = sort_lines(build_lines(rng, products, b2b_orders(rng, customers, start, end),
                                       "INV", 100001, (1, 4), (2, 12), b2b_target))
    online = sort_lines(build_lines(rng, products, household_orders(rng, customers, start, end, b2c_target),
                                    "WEB", 500001, (1, 3), (1, 3), b2c_target))

    m = Manifest(client["client_id"], gen["seed"], gen["load_date"])
    describe_problems(m)
    ids = inject_minor_issues(rng, customers, products, online)

    files = {
        "invoicing": [l.as_row(location_id) for l in invoicing],
        "online_orders": [l.as_row(location_id) for l in online],
        "customers": [[c["customer_id"], c["customer_name"], c["segment"],
                       c["delivery"]["street"], c["delivery"]["city"], c["delivery"]["state"], c["delivery"]["zip"],
                       c["billing"]["street"], c["billing"]["city"], c["billing"]["state"], c["billing"]["zip"]]
                      for c in customers],
        "products": [[p["product_id"], p["product_name"], p["category"], p["sub_category"], p["unit"]]
                     for p in products],
    }
    headers = {"invoicing": TXN_HEADER, "online_orders": TXN_HEADER,
               "customers": CUSTOMER_HEADER, "products": PRODUCT_HEADER}

    _record_rows(m, files, invoicing, online, ids)
    return write_all(client, raw_root, m, files, headers)


def _record_rows(m: Manifest, files: dict[str, list[list[Any]]], invoicing: list[Line],
                 online: list[Line], ids: dict[str, Any]) -> None:
    for source, lines in (("invoicing", invoicing), ("online_orders", online)):
        for n, line in enumerate(lines, start=1):
            if line.original_invoice_id:
                m.add_row("refund_lines", source, n)
            if line.product_id == ids["dup_product"]:
                m.add_row("duplicate_product_name", source, n, note="line uses the duplicate product id")
    for n, row in enumerate(files["customers"], start=1):
        if row[0] == ids["trailing"]:
            m.add_row("customer_name_trailing_space", "customers", n)
        if row[0] == ids["no_street"]:
            m.add_row("missing_street_address", "customers", n)
    for n, row in enumerate(files["products"], start=1):
        if row[0] == ids["dup_product"]:
            m.add_row("duplicate_product_name", "products", n)
    second = [n for n, l in enumerate(online, start=1) if l is ids["dup_line"]][1]
    m.add_row("exact_duplicate_line", "online_orders", second, duplicate_of_row=second - 1)


def write_all(client: dict[str, Any], raw_root: Path, m: Manifest,
              files: dict[str, list[list[Any]]], headers: dict[str, list[str]]) -> dict[str, Any]:
    load_date = client["generator"]["load_date"]
    client_root = raw_root / client["client_id"]
    for source, rows in files.items():
        path = raw_path(raw_root, client["client_id"], source, load_date, f"{source}_{load_date}.csv")
        data = csv_bytes(headers[source], rows)
        land_file(path, data)
        m.add_file(source, path, len(rows), sha256_bytes(data), client_root)
    land_file(client_root / "_manifest.json", m.to_bytes())
    return {source: len(rows) for source, rows in files.items()}

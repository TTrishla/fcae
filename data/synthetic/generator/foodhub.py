"""demo_foodhub: three years of sales of a fictional food hub in Northeast Ohio, about 1,000 invoice lines.

What it sells, to whom and how often is in config/synthetic/foodhub.yaml; dates, size and seed are in the client
config. `FoodHub` plays the business forward: customers sign up, order through two channels and sometimes return
things. A few flaws are then planted, as real exports have them, and written down in the manifest.

The seed makes it repeatable, but only while the random draws keep their order: a draw added, removed or moved changes
all the data after it.
"""
from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml
from faker import Faker

from data.synthetic.generator.landing import Landing, Row
from pipelines.common.config import REPO_ROOT

WORLD = REPO_ROOT / "config" / "synthetic" / "foodhub.yaml"
FLAWS = {
    "refund_lines": "Not an error: refunds recorded as negative quantity and amount, with original_invoice_id",
    "customer_name_trailing_space": "Minor: one customer name has a trailing space",
    "duplicate_product_name": "Minor: two product IDs whose names differ only by case",
    "missing_street_address": "Minor: one household has no street address (zip, city, state present)",
    "exact_duplicate_line": "Minor: one online order line exported twice",
}


@dataclass(frozen=True)
class Address:
    street: str
    city: str
    state: str
    zip: str

    def columns(self, use: str) -> Row:
        return {f"{use}_{part}": value for part, value in vars(self).items()}


@dataclass
class Customer:
    id: str
    name: str
    type: str
    delivery: Address
    billing: Address
    orders_every: int | None = None    # days between standing orders; households order when they like

    def row(self) -> Row:
        return {"customer_id": self.id, "customer_name": self.name, "segment": self.type,
                **self.delivery.columns("delivery"), **self.billing.columns("billing")}


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    category: str
    sub_category: str
    unit: str
    price: float
    in_season: bool = False

    def row(self) -> Row:
        return {"product_id": self.id, "product_name": self.name, "category": self.category,
                "sub_category": self.sub_category, "unit": self.unit}


@dataclass
class Sale:
    """One invoice line. A refund is a sale with a negative quantity that names the original invoice."""
    invoice: str
    line: int
    day: date
    customer: str
    product: str
    quantity: int
    price: float
    discount: float = 0.0
    refund_of: str = ""

    def row(self, place: str) -> Row:
        return {"invoice_id": self.invoice, "line_id": self.line, "invoice_date": self.day.isoformat(),
                "customer_id": self.customer, "product_id": self.product, "quantity": self.quantity,
                "unit_price": f"{self.price:.2f}", "discount_amount": f"{self.discount:.2f}",
                "amount": f"{round(self.quantity * self.price - self.discount, 2):.2f}",
                "client_location_id": place, "original_invoice_id": self.refund_of}


class FoodHub:
    def __init__(self, world: dict[str, Any], seed: int, first_day: date, last_day: date) -> None:
        self.world, self.first_day, self.last_day = world, first_day, last_day
        self.random, self.fake = random.Random(seed), Faker("en_US")
        self.fake.seed_instance(seed)
        self.city_of = dict(sorted((z, city) for city, zips in world["cities"].items() for z in zips))
        self.products = [Product(f"P-{n:03d}", **p) for n, p in enumerate(world["products"], 1)]
        self.customers = [*self._businesses(), *self._households()]

    def season(self, day: date) -> float:
        return self.world["season"][day.month - 1]

    # ------------------------------------------------------------ customers

    def _address(self) -> Address:
        zip_code = self.random.choice(list(self.city_of))
        return Address(self.fake.street_address(), self.city_of[zip_code], self.world["state"], zip_code)

    def _business_name(self, patterns: list[str], city: str) -> str:
        parts = {"city": city, "last": self.fake.last_name()}
        if any("{word}" in pattern for pattern in patterns):
            parts["word"] = self.fake.word().title()
        pattern = self.random.choice(patterns) if len(patterns) > 1 else patterns[0]
        return pattern.format_map(parts)

    def _businesses(self) -> Iterator[Customer]:
        taken: set[str] = set()
        for kind in self.world["business_customers"]:
            elsewhere = kind["billed_elsewhere"]
            for _ in range(kind["count"]):
                delivery = self._address()
                moved = self.random.random() < elsewhere if 0 < elsewhere < 1 else bool(elsewhere)
                billing = self._address() if moved else delivery
                while (name := self._business_name(kind["names"], delivery.city)) in taken:
                    pass
                taken.add(name)
                yield Customer(f"C-{len(taken):04d}", name, kind["type"], delivery, billing,
                               self.random.choice(kind["orders_every"]))

    def _households(self) -> Iterator[Customer]:
        taken: set[str] = set()
        while len(taken) < self.world["households"]:
            home = self._address()
            while (name := self.fake.name()) in taken:
                pass
            taken.add(name)
            yield Customer(f"H-{len(taken):04d}", name, "household", home, home)

    # ------------------------------------------------------------ orders: who buys on which day

    def standing_orders(self) -> Iterator[tuple[date, str]]:
        """Businesses order on a fixed rhythm and skip more orders in quiet months. About half were customers before
        the data starts, and about 4 in 10 stop before it ends."""
        busiest = max(self.world["season"])
        for customer in self.customers:
            if customer.orders_every is None:
                continue
            joined = 0 if self.random.random() < 0.5 else self.random.randint(30, 400)
            left = 0 if self.random.random() < 0.6 else self.random.randint(30, 300)
            day = self.first_day + timedelta(joined + self.random.randint(0, customer.orders_every - 1))
            while day <= self.last_day - timedelta(left):
                if self.random.random() < self.season(day) / busiest:
                    yield day, customer.id
                day += timedelta(customer.orders_every)

    def household_orders(self, count: int) -> Iterator[tuple[date, str]]:
        """Households order when the season tempts them; a few order often, most only a few times."""
        homes = [c.id for c in self.customers if c.orders_every is None]
        keenness = [self.random.paretovariate(1.5) for _ in homes]
        days = [self.first_day + timedelta(n) for n in range((self.last_day - self.first_day).days + 1)]
        appeal = [self.season(day) for day in days]
        for _ in range(count):
            day, = self.random.choices(days, appeal)
            home, = self.random.choices(homes, keenness)
            yield day, home

    # ------------------------------------------------------------ sales: what is on each invoice

    def _basket(self, day: date, size: int, quantity: list[int]) -> dict[Product, int]:
        appeal = [self.season(day) if p.in_season else 1.0 for p in self.products]
        basket: dict[Product, int] = {}
        while len(basket) < size:
            product, = self.random.choices(self.products, appeal)
            units = self.random.randint(*quantity)
            basket.setdefault(product, units)
        return basket

    def sales(self, channel: str, orders: Iterator[tuple[date, str]], lines: int) -> list[Sale]:
        """A channel's sales in date order: `lines` lines or just under, refunds included. Orders beyond that are
        dropped at random, so the whole period stays covered."""
        how, discount = self.world["channels"][channel], self.world["discount"]
        invoices: list[list[Sale]] = []
        for day, customer in sorted(orders):
            basket = self._basket(day, self.random.randint(*how["lines"]), how["quantity"])
            invoices.append([
                Sale("", n, day, customer, product.id, units, product.price,
                     round(units * product.price * discount["rate"], 2)
                     if self.random.random() < discount["share_of_lines"] else 0.0)
                for n, (product, units) in enumerate(basket.items(), 1)])
        refunds = round(lines * self.world["refund_share"])
        while sum(map(len, invoices)) > lines - refunds:
            del invoices[self.random.randrange(len(invoices))]
        for number, invoice in enumerate(invoices, how["first_number"]):
            for sale in invoice:
                sale.invoice = f"{how['prefix']}-{number}"
        sold = [sale for invoice in invoices for sale in invoice]
        returned = [self._refund(sale, f"CR-{how['prefix']}-{n:04d}")
                    for n, sale in enumerate(self.random.sample(sold, refunds), 1)]
        return sorted(sold + returned, key=lambda sale: (sale.day, sale.invoice, sale.line))

    def _refund(self, sale: Sale, invoice: str) -> Sale:
        units = self.random.randint(1, sale.quantity)
        return replace(sale, invoice=invoice, line=1, quantity=-units, discount=0.0, refund_of=sale.invoice,
                       day=sale.day + timedelta(self.random.randint(1, 7)))


def plant_flaws(hub: FoodHub, sales: dict[str, list[Sale]], landing: Landing) -> None:
    """Change the data the way real exports go wrong, and note every row it touches."""
    online = sales["online_orders"]

    untidy = hub.random.choice([c for c in hub.customers if c.orders_every])
    untidy.name += " "
    landing.plant("customer_name_trailing_space", "customers", hub.customers.index(untidy) + 1)

    apples = next(p for p in hub.products if p.name == "Honeycrisp Apples")
    twin = replace(apples, id=f"P-{len(hub.products) + 1:03d}", name=apples.name.capitalize())
    hub.products.append(twin)
    landing.plant("duplicate_product_name", "products", len(hub.products))
    apple_sales = [s for s in online if s.product == apples.id and not s.refund_of]
    for sale in hub.random.sample(apple_sales, min(2, len(apple_sales))):
        sale.product = twin.id

    unknown = hub.random.choice([c for c in hub.customers if not c.orders_every])
    unknown.delivery = unknown.billing = replace(unknown.delivery, street="")
    landing.plant("missing_street_address", "customers", hub.customers.index(unknown) + 1)

    twice = hub.random.choice([s for s in online if s.quantity > 0])
    row = online.index(twice) + 1
    online.insert(row, twice)
    landing.plant("exact_duplicate_line", "online_orders", row + 1, duplicate_of_row=row)

    for source, listed in sales.items():
        for n, sale in enumerate(listed, 1):
            if sale.refund_of:
                landing.plant("refund_lines", source, n)
            if sale.product == twin.id:
                landing.plant("duplicate_product_name", source, n, note="line uses the duplicate product id")


def generate(client: dict[str, Any], raw_root: Path) -> dict[str, int]:
    """Write the client's raw files. Returns the rows per source."""
    plan = client["generator"]
    hub = FoodHub(yaml.safe_load(WORLD.read_text(encoding="utf-8")), plan["seed"],
                  date.fromisoformat(plan["start_date"]), date.fromisoformat(plan["end_date"]))
    business_lines = round(plan["row_target"] * plan["b2b_share"])
    online_lines = plan["row_target"] - business_lines
    sales = {"invoicing": hub.sales("invoicing", hub.standing_orders(), business_lines),
             "online_orders": hub.sales("online_orders", hub.household_orders(online_lines), online_lines)}

    landing = Landing(client, raw_root, FLAWS)
    plant_flaws(hub, sales, landing)
    place = client["client_locations"][0]["client_location_id"]
    for source, listed in sales.items():
        landing.add(source, [sale.row(place) for sale in listed])
    landing.add("customers", [customer.row() for customer in hub.customers])
    landing.add("products", [product.row() for product in hub.products])
    return landing.write()

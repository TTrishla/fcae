"""A client with two locations (each with its own radius in the radius file, overlapping areas), three segments on
three value bases, and a customer who buys in two segments and from both locations. Synthetic lines written straight
into silver; gold is built by the real pipeline (pipelines.gold.build) against the public reference data.
The worked example of docs/build/step-03-segments-arc-penetration.md (section 9).

Lines (as of 2025-10-15, the latest date; the last 12 months start 2024-10-16):
  C1 restaurant, zip 44102: b2b at HQ (2023-12, 2025-01), b2b at Parma (2025-06), b2c at HQ (2025-08)
  C2 grocer, zip 44129:     b2b at Parma (2025-03)
  C3 household, zip 44107:  b2c at HQ, invoices INV-6, INV-7 (two lines), INV-8
  G1 city schools, 44114:   b2g at HQ, project P-1 paid in three instalments (2024-01, 2024-09, 2025-06), P-2 once
"""
from __future__ import annotations

import copy
import dataclasses
from datetime import date

import duckdb
import pytest

from pipelines.common.config import client_database, client_segments
from pipelines.common.config import operating_radius
from pipelines.gold import build as gold
from pipelines.silver import build as silver
from pipelines.reference.zip_centroids import ensure_zip_centroids

G = "gold_test_multi"
HQ, PARMA = "Test HQ", "Test Parma"
LOCATIONS = [
    {"client_location_id": "HQ", "location_name": HQ, "location_type": "HQ", "street_address": "1 Main St",
     "city": "Cleveland", "state": "OH", "zip_code": "44113"},
    {"client_location_id": "PA", "location_name": PARMA, "location_type": "Store", "street_address": "2 Ridge Rd",
     "city": "Parma", "state": "OH", "zip_code": "44129"},
]
CUSTOMERS = {"C1": ("Ridge Diner", "restaurant", "44102", "Cleveland"),
             "C2": ("Parma Grocer", "grocer", "44129", "Parma"),
             "C3": ("Jo Lee", None, "44107", "Lakewood"),
             "G1": ("City Schools", "school district", "44114", "Cleveland")}
# invoice, line, date, customer, segment, location, project, category, revenue
RADIUS_FILE = f"location_name,radius_miles\n{HQ},20\n{PARMA},10\n"
LINES = [
    ("INV-1", 1, date(2023, 12, 10), "C1", "b2b", HQ, None, "Produce", 100),
    ("INV-2", 1, date(2025, 1, 10), "C1", "b2b", HQ, None, "Produce", 200),
    ("INV-2", 2, date(2025, 1, 10), "C1", "b2b", HQ, None, "Bakery", 50),
    ("INV-3", 1, date(2025, 6, 10), "C1", "b2b", PARMA, None, "Produce", 300),
    ("INV-4", 1, date(2025, 8, 10), "C1", "b2c", HQ, None, "Produce", 40),
    ("INV-5", 1, date(2025, 3, 10), "C2", "b2b", PARMA, None, "Bakery", 150),
    ("INV-6", 1, date(2025, 2, 10), "C3", "b2c", HQ, None, "Produce", 30),
    ("INV-7", 1, date(2025, 5, 10), "C3", "b2c", HQ, None, "Produce", 20),
    ("INV-7", 2, date(2025, 5, 10), "C3", "b2c", HQ, None, "Bakery", 10),
    ("INV-8", 1, date(2025, 9, 10), "C3", "b2c", HQ, None, "Produce", 50),
    ("INV-9", 1, date(2024, 1, 10), "G1", "b2g", HQ, "P-1", "Produce", 1000),
    ("INV-10", 1, date(2024, 9, 10), "G1", "b2g", HQ, "P-1", "Produce", 1000),
    ("INV-11", 1, date(2025, 6, 10), "G1", "b2g", HQ, "P-1", "Bakery", 500),
    ("INV-12", 1, date(2025, 10, 15), "G1", "b2g", HQ, "P-2", "Produce", 600),
]


def make_client(foodhub: dict) -> dict:
    client = copy.deepcopy(foodhub)
    client.update(client_id="test_multi", display_name="Test Multi Co", client_locations=LOCATIONS,
                  warehouse={"database": "fcae_test_multi",
                             "schemas": {"bronze": "bronze_test_multi", "silver": "silver_test_multi",
                                         "gold": G, "ops": "ops"}})
    client["silver"]["project_id_column"] = "project"
    client["segments"] = [
        {"segment": "b2b", "label": "Businesses", "value_basis": "customer"},
        {"segment": "b2c", "label": "Households", "value_basis": "transaction"},
        {"segment": "b2g", "label": "Government", "value_basis": "project"},
    ]
    client["market"]["target_market"]["b2g"] = [
        {"type": "Schools", "naics": "611110", "official_name": "Elementary and Secondary Schools"}]
    return client


def write_silver(settings, client: dict) -> None:
    client_database(settings, client).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(client_database(settings, client)))
    try:
        zips = {LOCATIONS[0]["zip_code"], LOCATIONS[1]["zip_code"]} | {c[2] for c in CUSTOMERS.values()}
        centre = dict(((z, (lat, lon)) for z, lat, lon in con.execute(
            f"SELECT trim(GEOID), TRY_CAST(trim(INTPTLAT) AS DOUBLE), TRY_CAST(trim(INTPTLONG) AS DOUBLE) "
            f"FROM read_csv(?, delim = '\t', header = true, all_varchar = true) WHERE trim(GEOID) IN "
            f"({', '.join('?' * len(zips))})", [str(ensure_zip_centroids(settings)), *sorted(zips)]).fetchall()))
        for s in ("bronze_test_multi", "silver_test_multi", G, "ops"):
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {s}")
        con.execute("""CREATE OR REPLACE TABLE bronze_test_multi.transactions AS SELECT * FROM (VALUES
            ('x', 1::BIGINT, 'x', 'x', 'x', 'x', 'x', 'x', 'x', 'x', 'x', 'x', 'x', 'x', 'x', 'x', 'x', 'x', 'x'))
            AS t(_source_system, _file_row_number, invoice_id, line_id, invoice_date, customer_id, customer_name,
                 delivery_street, billing_street, delivery_city, billing_city, delivery_state, billing_state,
                 delivery_zip, billing_zip, product_name, category, amount, quantity) LIMIT 0""")
        con.execute("""CREATE OR REPLACE TABLE silver_test_multi.transactions (
            client_name VARCHAR, client_location VARCHAR, client_address VARCHAR, client_latitude DOUBLE,
            client_longitude DOUBLE, customer_id VARCHAR, customer_name VARCHAR, customer_segment VARCHAR,
            customer_type VARCHAR, address_1 VARCHAR, address_2 VARCHAR, zipcode VARCHAR, city VARCHAR, state VARCHAR,
            analytic_address VARCHAR, latitude DOUBLE, longitude DOUBLE, geocode_level VARCHAR, invoice_number VARCHAR,
            project_id VARCHAR, line_id INTEGER, invoice_date DATE, product_service_category VARCHAR,
            product_service_sub_category VARCHAR, revenue DECIMAL(12, 2), quantity INTEGER)""")
        locs = {l["location_name"]: l for l in LOCATIONS}
        for inv, line, day, cust, seg, loc, project, cat, rev in LINES:
            name, ctype, z, city = CUSTOMERS[cust]
            l = locs[loc]
            con.execute("INSERT INTO silver_test_multi.transactions VALUES "
                        "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, 'OH', ?, ?, ?, 'zip', ?, ?, ?, ?, ?, NULL, ?, 1)", [
                client["display_name"], loc,
                f"{l['street_address']}, {l['city']}, {l['state']} {l['zip_code']}", *centre[l["zip_code"]],
                cust, name, seg, ctype, f"{cust} St", z, city, f"{cust} St, {city}, OH {z}", *centre[z],
                inv, project, line, day, cat, rev])
    finally:
        con.close()


@pytest.fixture(scope="module")
def client(foodhub) -> dict:
    return make_client(foodhub)


@pytest.fixture(scope="module")
def multi(settings, client, tmp_path_factory):
    # The radius file is read from a temporary folder. Only operating_radius sees it: settings.clients_dir stays the
    # real config folder, because the reference data step derives the industries it keeps from the client configs.
    folder = tmp_path_factory.mktemp("clients")
    (folder / "test_multi_operating_radius.csv").write_text(RADIUS_FILE)
    radius_settings = dataclasses.replace(settings, clients_dir=folder)
    write_silver(settings, client)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(gold, "operating_radius", lambda _settings, c: operating_radius(radius_settings, c))
        entry, _ = gold.build_client(settings, client, "test-run")
    assert entry.status == "success", entry.error

    def query(sql: str, params: list | None = None) -> list[tuple]:
        con = duckdb.connect(str(client_database(settings, client)), read_only=True)
        try:
            return con.execute(sql, params or []).fetchall()
        finally:
            con.close()
    return query


def one(rows: list[tuple]):
    assert len(rows) == 1, rows
    return rows[0][0] if len(rows[0]) == 1 else rows[0]


def test_segments_come_from_config(multi) -> None:
    assert multi(f"SELECT segment_name, value_basis FROM {G}.dim_customer_segment ORDER BY segment_key") == [
        ("b2b", "customer"), ("b2c", "transaction"), ("b2g", "project")]


def test_segment_is_on_each_sale(multi) -> None:
    """C1 bought as a business and as a household: two segments on its lines, one (the latest) on the customer."""
    segs = multi(f"""SELECT DISTINCT s.segment_name FROM {G}.fact_transaction f
                     JOIN {G}.dim_customer c USING (customer_key)
                     JOIN {G}.dim_customer_segment s ON s.segment_key = f.segment_key WHERE c.customer_id = 'C1'""")
    assert {r[0] for r in segs} == {"b2b", "b2c"}
    assert one(multi(f"SELECT s.segment_name FROM {G}.dim_customer c JOIN {G}.dim_customer_segment s USING (segment_key) "
                     f"WHERE c.customer_id = 'C1'")) == "b2c"
    assert one(multi(f"SELECT count(DISTINCT project_id) FROM {G}.fact_transaction")) == 2


def test_radius_comes_from_the_radius_file(multi) -> None:
    assert multi(f"""SELECT location_name, confirmed_miles, radius_miles, radius_status
                     FROM {G}.vw_operating_radius_setting ORDER BY client_location_key""") == [
        (HQ, 20.0, 20.0, "Confirmed radius"), (PARMA, 10.0, 10.0, "Confirmed radius")]
    far = dict(multi(f"""SELECT cl.location_name, max(a.distance_miles) FROM {G}.fact_market_area_zip a
                         JOIN {G}.dim_client_location cl USING (client_location_key)
                         WHERE a.area_type = 'Client location' GROUP BY 1"""))
    assert 15 < far[HQ] <= 20 and 5 < far[PARMA] <= 10


def test_arc_cd_on_each_value_basis(multi) -> None:
    """One ARC and CD per segment and product for the whole client, last 12 months, in the segment's unit."""
    v = {(seg, cat): row[2:] for row in multi(
        f"""SELECT segment_name, category, unit, revenue, units, units_total, arc, cd_pct, revenue_per_unit
            FROM {G}.gold_fact_arc_cd""") for seg, cat in [row[:2]]}
    # b2b, customer: C1 bought Produce at HQ and Parma (one customer, 500); C2 Bakery only; INV-1 is too old
    assert v[("b2b", "Produce")] == ("customer", 500, 1, 2, 500, 50, 250)
    assert v[("b2b", "Bakery")] == ("customer", 200, 2, 2, 100, 100, 100)
    # b2c, transaction: four invoices (INV-4, 6, 7, 8) all with Produce; one with Bakery
    assert v[("b2c", "Produce")] == ("transaction", 140, 4, 4, 35, 100, 35)
    assert v[("b2c", "Bakery")] == ("transaction", 10, 1, 4, 10, 25, 2.5)
    # b2g, project: in the last 12 months P-1's 2025 instalment (Bakery) and P-2 (Produce)
    assert v[("b2g", "Produce")] == ("project", 600, 1, 2, 600, 50, 300)
    assert v[("b2g", "Bakery")] == ("project", 500, 1, 2, 500, 50, 250)
    for *_, units, total, arc, cd, per_unit in v.values():
        assert arc * cd / 100 == pytest.approx(per_unit)


def test_whole_client_arc_is_an_aggregation_not_a_segment(multi) -> None:
    """The Atlas product view covers every segment, counting each customer once (customer basis), last 12 months:
    Produce = C1, C3, G1 ($1,240); Bakery = C1, C2, C3, G1 ($710); 4 customers in all. Summing the segment rows
    would count Produce buyers 6 times (1 b2b + 4 b2c invoices + 1 b2g project), so it is not stored as a segment."""
    atlas = {cat: (rev, n, total) for cat, rev, n, total in multi(
        f"SELECT category, category_revenue, category_customers, total_customers FROM {G}.vw_current_region_arc_cd")}
    assert atlas == {"Produce": (1240, 3, 4), "Bakery": (710, 4, 4)}
    assert one(multi(f"SELECT sum(units) FROM {G}.gold_fact_arc_cd WHERE category = 'Produce'")) == 6
    assert one(multi(f"SELECT count(*) FROM {G}.gold_fact_arc_cd a LEFT JOIN {G}.dim_customer_segment s "
                     f"USING (segment_key) WHERE s.segment_key IS NULL")) == 0


def test_revenue_per_customer_is_sum_of_arc_x_cd(multi) -> None:
    rpc = {seg: (basis, value) for seg, basis, value in multi(
        f"SELECT segment_name, value_basis, revenue_per_customer FROM {G}.vw_revenue_per_customer")}
    assert rpc == {"b2b": ("customer", 350), "b2c": ("transaction", 37.5), "b2g": ("project", 550)}


def test_penetration_is_client_level(multi) -> None:
    """Each zip code once (overlapping radii), with its nearest location; one benchmark per segment."""
    rows, zips = one(multi(f"SELECT count(*), count(DISTINCT zip_code) FROM {G}.gold_fact_zip_penetration WHERE segment_name = 'b2b'"))
    union = one(multi(f"SELECT count(DISTINCT zip_code) FROM {G}.fact_market_area_zip WHERE area_type = 'Client location'"))
    overlap = one(multi(f"""SELECT count(*) FROM (SELECT zip_code FROM {G}.fact_market_area_zip
                            WHERE area_type = 'Client location' GROUP BY 1 HAVING count(*) = 2)"""))
    assert overlap > 0 and rows == zips == union
    assert one(multi(f"SELECT client_location FROM {G}.gold_fact_zip_penetration WHERE zip_code = '44129' AND segment_name = 'b2b'")) == PARMA
    levels = multi(f"SELECT segment_name, count(*) FROM {G}.vw_benchmark_level GROUP BY 1")
    assert all(n == 6 for _, n in levels)


def test_customer_counts_in_every_segment_it_buys_in(multi) -> None:
    """C1 bought b2b from both locations and b2c: once in b2b, once in b2c."""
    by_seg = dict(multi(f"SELECT segment_name, customers FROM {G}.gold_fact_zip_penetration WHERE zip_code = '44102'"))
    assert by_seg == {"b2b": 1, "b2c": 1, "b2g": 0}


def test_customers_are_counted_in_the_value_basis(multi) -> None:
    """The customer count uses ARC's unit: C3 (b2c, transaction basis) bought on 3 invoices = 3 customers;
    G1 (b2g, project basis) had 2 projects in the last 12 months = 2 customers; b2b counts customers."""
    count = {(z, seg): n for z, seg, n in multi(
        f"SELECT zip_code, segment_name, customers FROM {G}.gold_fact_zip_penetration WHERE customers > 0")}
    assert count[("44107", "b2c")] == 3
    assert count[("44114", "b2g")] == 2
    assert count[("44102", "b2b")] == 1
    buyers = dict(multi(f"SELECT segment_name, buyers_12m FROM {G}.vw_revenue_per_customer"))
    assert buyers == {"b2b": 2, "b2c": 4, "b2g": 2}
    units = dict(multi(f"SELECT segment_name, max(units_total) FROM {G}.gold_fact_arc_cd GROUP BY 1"))
    assert units == buyers  # customers counted = the units ARC divides by


def test_product_potential_formula(multi) -> None:
    rows = multi(f"""SELECT category, level_penetration_pct, target_market, arc, cd_pct, revenue_12m, potential
                     FROM {G}.vw_product_potential_zip WHERE zip_code = '44102' AND segment_name = 'b2c'""")
    assert rows
    for cat, pct, tm, arc, cd, earned, potential in rows:
        assert earned == (40 if cat == "Produce" else 0)
        if pct is not None:
            assert potential == pytest.approx(max(0.0, pct / 100 * tm * arc * cd / 100 - float(earned)))
    totals = multi(f"""SELECT p.potential, (SELECT sum(z.potential) FROM {G}.vw_product_potential_zip z
                                            WHERE z.segment_name = p.segment_name AND z.level = p.level
                                              AND z.category = p.category)
                       FROM {G}.vw_product_potential p""")
    assert totals and all(a == pytest.approx(b) for a, b in totals if a is not None)


def test_expansion_uses_the_client_benchmark(multi) -> None:
    pairs = multi(f"""SELECT e.level_penetration_pct, b.penetration_pct, e.revenue_per_customer, r.revenue_per_customer
                      FROM {G}.vw_expansion_city_segment e
                      JOIN {G}.vw_benchmark_level b ON b.segment_name = e.segment_name AND b.level = e.level
                      JOIN {G}.vw_revenue_per_customer r ON r.segment_name = e.segment_name""")
    assert pairs
    for level_pct, client_pct, rpc, value in pairs:
        assert level_pct == client_pct and rpc == value
    segs = {r[0] for r in multi(f"SELECT DISTINCT segment_name FROM {G}.vw_expansion_city_segment")}
    assert segs == {"b2b", "b2c", "b2g"}
    # the city view sums the segments at the full level, then ramps year 1 up from today's share
    total, parts = one(multi(f"""SELECT sum(c.full_level_revenue), (SELECT sum(year1_revenue) FROM {G}.vw_expansion_city_segment)
                                 FROM {G}.vw_expansion_city c"""))
    assert total == pytest.approx(parts)


def test_data_coverage_flag(multi) -> None:
    """2023-12-10 to 2025-10-15 = 676 days = 22 months: purple (more than a year)."""
    assert one(multi(f"SELECT months_of_data, data_flag, data_note FROM {G}.vw_data_coverage")) == (
        22, "purple", "Based on 22 months of data")


def test_silver_soft_checks(multi, settings, client) -> None:
    con = duckdb.connect(str(client_database(settings, client)), read_only=True)
    try:
        table = silver.silver_table(client)
        assert silver.months_of_data(con, table) == 22
        rows, messages = silver.basis_findings(con, client, table)
    finally:
        con.close()
    # b2c is on the transaction basis but its 2 customers are identifiable and bought 2 times a year each
    assert rows == 5 and len(messages) == 1 and messages[0].startswith("b2c: customers are identifiable")


def test_radius_file_checks(settings, client, tmp_path) -> None:
    s = dataclasses.replace(settings, clients_dir=tmp_path)
    assert operating_radius(s, client) == {}                  # no file yet: the suggested radius is used
    path = tmp_path / "test_multi_operating_radius.csv"
    path.write_text(RADIUS_FILE)
    assert operating_radius(s, client) == {HQ: 20.0, PARMA: 10.0}
    for bad, match in [(f"location_name,radius_miles\n{HQ},20\n", "missing"),
                       (f"location_name,radius_miles\n{HQ},20\n{PARMA},0\n", "positive"),
                       (f"location_name,radius_miles\n{HQ},20\n{PARMA},10\nAkron,5\n", "not a location"),
                       ("location,miles\n", "columns")]:
        path.write_text(bad)
        with pytest.raises(ValueError, match=match):
            operating_radius(s, client)


def test_config_checks(foodhub) -> None:
    client = make_client(foodhub)
    del client["silver"]["project_id_column"]
    with pytest.raises(ValueError, match="project_id_column"):
        client_segments(client)
    client = make_client(foodhub)
    client["segments"][0]["value_basis"] = "visit"
    with pytest.raises(ValueError, match="value_basis"):
        client_segments(client)
    client = make_client(foodhub)
    client["market"]["target_market"]["b2x"] = client["market"]["target_market"]["b2g"]
    with pytest.raises(ValueError, match="b2x"):
        gold.target_market_attributes(client, 2023)

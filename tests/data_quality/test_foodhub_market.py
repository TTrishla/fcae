"""Industry Analysis and Expansion Blueprint (gold market tables and views): each view follows its rule and
reconciles to the tables it is built on. Reference data is the public Census/BLS data in data/reference."""
from __future__ import annotations

import pytest

G = "gold_fcae_foodhub"


def test_market_tables_and_views_exist(gold_run, db) -> None:
    from pipelines.gold.build import MARKET_TABLES, MARKET_VIEWS
    names = {r[0] for r in db("SELECT table_name FROM information_schema.tables WHERE table_schema = ?", [G])}
    assert set(MARKET_TABLES + MARKET_VIEWS) <= names
    for name in MARKET_TABLES + MARKET_VIEWS:
        assert db(f"SELECT count(*) FROM {G}.{name}")[0][0] > 0, name


def test_target_market_follows_config(gold_run, db, foodhub) -> None:
    market = foodhub["market"]
    codes = {r[0] for r in db(f"SELECT code FROM {G}.dim_target_market_attribute WHERE segment_name = 'b2b'")}
    assert codes == {t["naics"] for t in market["target_market"]["b2b"]}
    far = db(f"SELECT max(distance_miles) FROM {G}.fact_market_area_zip WHERE area_type = 'Client location'")[0][0]
    radius = db(f"SELECT max(radius_miles) FROM {G}.vw_operating_radius_setting")[0][0]
    assert 0 < far <= radius
    years = {r[0] for r in db(f"SELECT DISTINCT year FROM {G}.fact_target_market_count t "
                              f"JOIN {G}.dim_target_market_attribute a USING (attribute_key) "
                              f"WHERE a.segment_name = 'b2b' AND t.is_current")}
    assert years == {market["zbp_year"]}


def test_market_zip_customers_reconcile(gold_run, db) -> None:
    """Customers in radius zip codes plus customers elsewhere = every buyer of the last 12 months."""
    inside = db(f"SELECT sum(customers) FROM {G}.gold_fact_zip_penetration")[0][0]
    zips = db(f"SELECT DISTINCT zip_code FROM {G}.gold_fact_zip_penetration")
    outside = db(f"""SELECT count(DISTINCT f.customer_key) FROM {G}.fact_transaction f
                     JOIN {G}.dim_customer c USING (customer_key) JOIN {G}.dim_location l ON l.location_key = c.location_key
                     JOIN {G}.dim_date d USING (date_key)
                     WHERE f.amount > 0 AND d.is_last_12_months
                       AND l.zip_code NOT IN (SELECT zip_code FROM {G}.gold_fact_zip_penetration)""")[0][0]
    buyers = db(f"""SELECT count(DISTINCT f.customer_key) FROM {G}.fact_transaction f JOIN {G}.dim_date d USING (date_key)
                    WHERE f.amount > 0 AND d.is_last_12_months""")[0][0]
    assert zips and inside + outside == buyers


def test_penetration_and_zip_groups(gold_run, db, foodhub) -> None:
    iqr = foodhub["market"]["benchmark"]["outlier_iqr"]
    rows = db(f"SELECT segment_name, target_market, customers, penetration_pct, zip_group FROM {G}.vw_penetration_zip")
    for seg in ("b2b", "b2c"):
        pens = sorted(p for s, m, c, p, _ in rows if s == seg and c > 0 and m > 0)
        n = len(pens)

        def q(f: float) -> float:  # quantile_cont
            pos = f * (n - 1)
            lo = int(pos)
            return pens[lo] + (pens[min(lo + 1, n - 1)] - pens[lo]) * (pos - lo)
        cut = q(0.75) + iqr * (q(0.75) - q(0.25))
        for s, market, customers, pen, group in rows:
            if s != seg:
                continue
            if market == 0:
                assert group == "No target market" and pen is None
            elif customers == 0:
                assert group == "Excluded: no customers" and pen == 0
            else:
                assert pen == pytest.approx(100 * customers / market)
                assert group == ("Excluded: unusually high" if pen > cut + 1e-9 else "In the benchmark")


def test_benchmark_levels_are_percentiles_of_included_zips(gold_run, db, foodhub) -> None:
    levels = foodhub["market"]["benchmark"]["levels"]
    for seg in ("b2b", "b2c"):
        expected = db(f"SELECT quantile_cont(penetration_pct, [{', '.join(str(l['percentile']) for l in levels)}]) "
                      f"FROM {G}.vw_penetration_zip WHERE zip_group = 'In the benchmark' AND segment_name = ?", [seg])[0][0]
        got = db(f"SELECT level, penetration_pct FROM {G}.vw_benchmark_level WHERE segment_name = ? "
                 f"ORDER BY level_order", [seg])
        assert [g[0] for g in got] == [l["level"] for l in levels]
        assert [g[1] for g in got] == pytest.approx(expected)
        assert all(a[1] >= b[1] for a, b in zip(got, got[1:]))  # Remarkable highest


def test_revenue_per_customer(gold_run, db) -> None:
    rows = db(f"SELECT revenue_12m, buyers_12m, revenue_per_customer FROM {G}.vw_revenue_per_customer")
    for rev, buyers, rpc in rows:
        assert rpc == pytest.approx(float(rev) / buyers)
    total = db(f"SELECT sum(f.amount) FROM {G}.fact_transaction f JOIN {G}.dim_date d USING (date_key) "
               f"WHERE d.is_last_12_months")[0][0]
    assert sum(r[0] for r in rows) == total


def test_potential_formula(gold_run, db) -> None:
    rows = db(f"SELECT level_penetration_pct, target_market, revenue_per_customer, revenue_12m, potential "
              f"FROM {G}.vw_potential_zip")
    assert rows
    for lvl, market, rpc, revenue, potential in rows:
        assert potential == pytest.approx(max(0.0, lvl / 100 * market * rpc - float(revenue)))
        assert potential >= 0


def test_penetration_band_sums(gold_run, db) -> None:
    for seg, band, customers, market, pen in db(f"SELECT segment_name, band_label, customers, target_market, "
                                                f"penetration_pct FROM {G}.vw_penetration_band"):
        zips = db(f"SELECT sum(customers), sum(target_market) FROM {G}.vw_penetration_zip "
                  f"WHERE segment_name = ? AND band_label = ?", [seg, band])[0]
        assert (customers, market) == zips
        assert pen == pytest.approx(100 * customers / market)


def test_competitors(gold_run, db, foodhub) -> None:
    comp = foodhub["market"]["competitors"]
    trend = dict(db(f"SELECT year, competitors FROM {G}.vw_competitor_trend"))
    assert set(trend) == set(comp["zbp_years"])
    latest, prev, first = (db(f"SELECT competitors_latest, competitors_previous, competitors_first, "
                              f"change_last_year_pct, change_since_first_pct FROM {G}.vw_competitor_change")[0][:3])
    years = sorted(comp["zbp_years"])
    assert (latest, prev, first) == (trend[years[-1]], trend[years[-2]], trend[years[0]])
    change = db(f"SELECT change_last_year_pct, change_since_first_pct FROM {G}.vw_competitor_change")[0]
    assert change == pytest.approx((100 * latest / prev - 100, 100 * latest / first - 100))
    by_zip = db(f"SELECT sum(competitors) FROM {G}.vw_competitor_zip")[0][0]
    assert by_zip == latest
    types = [r[0] for r in db(f"SELECT naics FROM {G}.vw_competitor_type WHERE naics IS NOT NULL ORDER BY figure_order")]
    assert types == [t["naics"] for t in comp["types"]]


def test_industry_standard_and_share(gold_run, db, foodhub) -> None:
    years = foodhub["expansion"]["years"]
    for revenue, yours, gap, gap_years in db(f"SELECT revenue, your_revenue, gap_a_year, gap_over_years "
                                             f"FROM {G}.vw_industry_standard"):
        assert gap == pytest.approx(max(0.0, revenue - float(yours)))
        assert gap_years == pytest.approx(years * gap)
    for market, yours, share in db(f"SELECT market_dollars, your_revenue, share_pct FROM {G}.vw_market_share"):
        assert share == pytest.approx(100 * float(yours) / market)
    target = db(f"SELECT revenue FROM {G}.vw_industry_standard WHERE is_target")
    assert len(target) == 1


def test_expansion_path_matches_city_totals(gold_run, db, foodhub) -> None:
    exp = foodhub["expansion"]
    chosen = {c["city"] for c in exp["cities"] if c.get("chosen")}
    rec = dict(db(f"SELECT city, five_year_revenue FROM {G}.vw_expansion_city WHERE chosen AND is_recommended"))
    assert set(rec) == chosen
    path = db(f"SELECT city, sum(revenue) FROM {G}.vw_expansion_path GROUP BY city")
    for city, total in path:
        assert total == pytest.approx(rec[city])
    last = db(f"SELECT max(running_total), max(goal_revenue), max(plan_year) FROM {G}.vw_expansion_path")[0]
    assert last[0] == pytest.approx(sum(rec.values()))
    assert last[1] == exp["goal_revenue"] and last[2] == exp["years"]
    grid = db(f"SELECT count(DISTINCT city), count(DISTINCT miles), count(DISTINCT level) FROM {G}.vw_expansion_city "
               f"WHERE NOT is_today")[0]
    assert grid == (len(exp["cities"]), len(exp["coverage_miles"]), len(foodhub["market"]["benchmark"]["levels"]))


def test_expansion_today_row_is_own_radius(gold_run, db, foodhub) -> None:
    """The comparison row for today's area matches the market around the client location."""
    radius = db(f"SELECT radius_miles FROM {G}.vw_operating_radius_setting")[0][0]
    today = db(f"SELECT max(miles), sum(businesses) FILTER (WHERE miles = ?), "
               f"sum(households) FILTER (WHERE miles = ?) FROM {G}.vw_expansion_city WHERE is_today AND level_order = 1",
               [radius, radius])[0]
    market = dict(db(f"SELECT segment_name, sum(target_market) FROM {G}.gold_fact_zip_penetration GROUP BY 1"))
    assert today == (radius, market["b2b"], market["b2c"])


def test_operating_radius_setting(gold_run, db) -> None:
    """Suggested radius = the smallest band edge covering 85% of customers; the radius file confirms it (or the
    suggestion is used until it exists). Foodhub: 30 miles either way."""
    suggested, confirmed, used, status = db(f"SELECT suggested_miles, confirmed_miles, radius_miles, radius_status "
                                            f"FROM {G}.vw_operating_radius_setting")[0]
    outer = db(f"SELECT max(max_miles) FROM {G}.vw_distance_bands")[0][0]
    assert suggested == outer == 30
    assert used == (confirmed if confirmed is not None else suggested)
    assert status == ("Confirmed radius" if confirmed is not None else "Suggested radius, not yet confirmed")


def test_data_coverage(gold_run, db) -> None:
    months, flag, note = db(f"SELECT months_of_data, data_flag, data_note FROM {G}.vw_data_coverage")[0]
    assert months > 12 and flag == "purple" and note == f"Based on {months} months of data"


def test_arc_cd_is_one_source(gold_run, db) -> None:
    """Revenue per customer, product potential and the Atlas view all read gold_fact_arc_cd."""
    rpc = dict(db(f"SELECT segment_name, revenue_per_customer FROM {G}.vw_revenue_per_customer"))
    sums = dict(db(f"SELECT segment_name, sum(revenue_per_unit) FROM {G}.gold_fact_arc_cd GROUP BY 1"))
    assert rpc.keys() == sums.keys() and all(rpc[k] == pytest.approx(sums[k]) for k in rpc)
    for seg, cat, arc, cd in db(f"SELECT DISTINCT segment_name, category, arc, cd_pct FROM {G}.vw_product_potential"):
        assert (arc, cd) == db(f"SELECT arc, cd_pct FROM {G}.gold_fact_arc_cd WHERE segment_name = ? AND category = ?",
                               [seg, cat])[0]


def test_expansion_ramp_adds_up(gold_run, db) -> None:
    """The gradual start: year 1 is below the full level, the path's years add up to the 5-year totals."""
    rows = db(f"SELECT year1_revenue, full_level_revenue, ramp_start_pct, five_year_revenue, five_year_revenue_full_level "
              f"FROM {G}.vw_expansion_city WHERE chosen AND is_recommended")
    assert rows
    for year1, full, start, five, five_full in rows:
        assert 0 < start <= 100
        assert year1 == pytest.approx(full * start / 100)
        assert five <= five_full + 1e-6
    path_total = db(f"SELECT max(running_total) FROM {G}.vw_expansion_path")[0][0]
    cities_total = db(f"SELECT sum(five_year_revenue) FROM {G}.vw_expansion_city WHERE chosen AND is_recommended")[0][0]
    assert path_total == pytest.approx(cities_total)


def test_every_report_has_a_takeaway(gold_run, db) -> None:
    from website.static_site import REPORTS
    rows = dict(db(f"SELECT report_slug, takeaway FROM {G}.vw_report_takeaway"))
    assert set(REPORTS) <= set(rows)
    assert all(t and "None" not in t and len(t) < 260 for t in rows.values()), rows


def test_shared_fact_tables_join_through_keys(gold_run, db) -> None:
    """True star: the shared fact tables carry surrogate keys that exist in their dimensions (no orphans), one row
    per grain, and the target market attribute resolves its segment to the key."""
    for table, grain in [("gold_fact_zip_penetration", "zip_code, segment_key"),
                         ("gold_fact_arc_cd", "segment_key, product_key")]:
        assert db(f"SELECT count(*) - count(DISTINCT ({grain})) FROM {G}.{table}")[0][0] == 0, table
    orphans = db(f"""SELECT 'zip segment', count(*) FROM {G}.gold_fact_zip_penetration z
                     LEFT JOIN {G}.dim_customer_segment s USING (segment_key) WHERE s.segment_key IS NULL
                     UNION ALL
                     SELECT 'zip location', count(*) FROM {G}.gold_fact_zip_penetration z
                     LEFT JOIN {G}.dim_client_location c USING (client_location_key) WHERE c.client_location_key IS NULL
                     UNION ALL
                     SELECT 'arc segment', count(*) FROM {G}.gold_fact_arc_cd a
                     LEFT JOIN {G}.dim_customer_segment s USING (segment_key)
                     WHERE s.segment_key IS NULL
                     UNION ALL
                     SELECT 'arc product', count(*) FROM {G}.gold_fact_arc_cd a
                     LEFT JOIN {G}.dim_product_services p USING (product_key) WHERE p.product_key IS NULL
                     UNION ALL
                     SELECT 'attribute segment', count(*) FROM {G}.dim_target_market_attribute WHERE segment_key IS NULL""")
    assert all(n == 0 for _, n in orphans), orphans

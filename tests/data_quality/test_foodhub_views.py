"""Customer Atlas views: each follows its rule and reconciles to the fact table."""
from __future__ import annotations

import pytest

G = "gold_fcae_foodhub"


def test_views_exist(gold_run, db) -> None:
    from pipelines.gold.build import ATLAS_VIEWS
    kinds = dict(db("SELECT table_name, table_type FROM information_schema.tables WHERE table_schema = ?", [G]))
    assert set(ATLAS_VIEWS) <= set(kinds)
    # the two gold fact tables every downstream view reads are stored as tables
    assert kinds["gold_fact_arc_cd"] == kinds["gold_fact_zip_penetration"] == "BASE TABLE"
    assert all(kinds[n] == "VIEW" for n in ATLAS_VIEWS if not n.startswith("gold_fact_"))


def test_arc_cd_math(gold_run, db) -> None:
    rows = db(f"SELECT category_revenue, category_customers, total_customers, arc, cd, arc_x_cd "
              f"FROM {G}.vw_current_region_arc_cd")
    assert rows
    for rev, buyers, total, arc, cd, arc_x_cd in rows:
        assert arc == pytest.approx(float(rev) / buyers, abs=0.01)
        assert cd == pytest.approx(100 * buyers / total, abs=0.01)
        assert 0 < cd <= 100
        assert arc_x_cd == pytest.approx(float(rev) / total, abs=0.01)


def test_arc_cd_revenue_reconciles_to_last_12_months(gold_run, db) -> None:
    view_total = db(f"SELECT sum(category_revenue) FROM {G}.vw_current_region_arc_cd")[0][0]
    fact_total = db(f"""
        SELECT sum(f.amount) FROM {G}.fact_transaction f JOIN {G}.dim_date d USING (date_key)
        WHERE d.date > (SELECT max(d2.date) FROM {G}.fact_transaction f2 JOIN {G}.dim_date d2 USING (date_key))
                       - INTERVAL 365 DAY""")[0][0]
    assert view_total == fact_total


def test_new_vs_repeat_rules(gold_run, db) -> None:
    as_of = db(f"SELECT max(d.date) FROM {G}.fact_transaction f JOIN {G}.dim_date d USING (date_key)")[0][0]
    rows = db(f"SELECT purchase_dates, first_purchase, last_purchase, purchase_type, customer_status "
              f"FROM {G}.vw_customer_new_vs_repeat")
    assert rows
    for dates, first, last, ptype, status in rows:
        assert ptype == ("Repeat" if dates >= 2 else "One-time")
        recent = (as_of - last).days < 365
        if not recent:
            assert status == "Previous"
        elif (as_of - first).days < 365:
            assert status == "New"
        else:
            assert status == "Current"


def test_new_vs_repeat_covers_every_buyer(gold_run, db) -> None:
    buyers = db(f"SELECT count(DISTINCT customer_key) FROM {G}.fact_transaction WHERE amount > 0")[0][0]
    assert db(f"SELECT count(*) FROM {G}.vw_customer_new_vs_repeat")[0][0] == buyers


def test_purchase_frequency_rules(gold_run, foodhub, db) -> None:
    threshold = foodhub["atlas"]["frequent_months"]
    rows = db(f"SELECT purchase_dates, active_months, purchase_pattern FROM {G}.vw_customer_purchase_frequency")
    assert rows
    for dates, months, pattern in rows:
        expected = ("One-time" if dates == 1 else "Burst" if months == 1
                    else "Frequent" if months >= threshold else "Occasional")
        assert pattern == expected
    assert len({r[2] for r in rows}) == 4  # every pattern occurs in the demo data


def test_seasonality_index_averages_to_one(gold_run, db) -> None:
    rows = db(f"SELECT category, segment_name, avg(seasonal_index), count(*) FROM {G}.vw_seasonality GROUP BY 1, 2")
    assert rows
    for category, segment, avg_index, months in rows:
        assert months == 12, (category, segment)
        assert avg_index == pytest.approx(1.0, abs=0.002), (category, segment)


def test_seasonality_totals_reconcile(gold_run, db) -> None:
    total = db(f"SELECT sum(avg_monthly_revenue * years_of_data) FROM {G}.vw_seasonality "
               "WHERE category = 'All' AND segment_name = 'All'")[0][0]
    fact = db(f"SELECT sum(amount) FROM {G}.fact_transaction")[0][0]
    assert total == pytest.approx(float(fact), abs=0.5)


def test_analysis_years_end_on_latest_date(gold_run, db) -> None:
    """Analysis years are 365-day periods ending on the latest date; the last one is the Atlas 12-month window."""
    years = db(f"SELECT analysis_year, min(date), max(date), count(*) FROM {G}.dim_date GROUP BY 1 ORDER BY 1")
    assert [y[0] for y in years] == list(range(1, len(years) + 1))
    for _, start, end, days in years[1:]:
        assert days == 365 and (end - start).days == 364
    window_start, window_end = db(f"SELECT CAST(window_start AS DATE), window_end "
                                  f"FROM {G}.vw_current_region_arc_cd LIMIT 1")[0]
    assert (years[-1][1], years[-1][2]) == (window_start, window_end)
    labels = db(f"SELECT DISTINCT analysis_year, analysis_year_label FROM {G}.dim_date")
    assert all(label == f"Year {n}" for n, label in labels)


def test_month_in_year_starts_after_latest_month(gold_run, db) -> None:
    last_month = db(f"SELECT month(max(date)) FROM {G}.dim_date")[0][0]
    order = db(f"SELECT DISTINCT month_in_year, month FROM {G}.dim_date ORDER BY 1")
    assert [m for _, m in order] == [(last_month + i - 1) % 12 + 1 for i in range(1, 13)]


def test_year_revenue_reconciles_to_fact(gold_run, db) -> None:
    by_year = dict(db(f"SELECT analysis_year, sum(revenue) FROM {G}.vw_customer_year_revenue GROUP BY 1"))
    fact = dict(db(f"SELECT d.analysis_year, sum(f.amount) FROM {G}.fact_transaction f "
                   f"JOIN {G}.dim_date d USING (date_key) GROUP BY 1"))
    assert by_year == fact


def test_new_customer_only_in_first_year(gold_run, db) -> None:
    rows = db(f"""
        WITH first AS (
            SELECT f.customer_key, min(d.analysis_year) AS first_year
            FROM {G}.fact_transaction f JOIN {G}.dim_date d USING (date_key)
            WHERE f.amount > 0 GROUP BY 1)
        SELECT v.customer_id, v.analysis_year, v.customer_type, fy.first_year
        FROM {G}.vw_customer_year_revenue v
        JOIN {G}.dim_customer c USING (customer_id) JOIN first fy USING (customer_key)""")
    assert rows
    for _, year, kind, first_year in rows:
        assert kind == ("New" if year == first_year else "Repeat")
    assert {k for _, y, k, _ in rows if y == 1} == {"New"}


def test_purchase_frequency_one_row_per_customer_year(gold_run, db) -> None:
    dupes = db(f"SELECT customer_id, analysis_year FROM {G}.vw_customer_purchase_frequency "
               f"GROUP BY ALL HAVING count(*) > 1")
    assert dupes == []
    buyers = db(f"""SELECT count(DISTINCT f.customer_key || '-' || d.analysis_year)
                    FROM {G}.fact_transaction f JOIN {G}.dim_date d USING (date_key) WHERE f.amount > 0""")[0][0]
    assert db(f"SELECT count(*) FROM {G}.vw_customer_purchase_frequency")[0][0] == buyers


def test_month_in_year_date_shares_one_axis(gold_run, db) -> None:
    rows = db(f"SELECT DISTINCT month_in_year, month, month_in_year_date FROM {G}.dim_date ORDER BY 1")
    dates = [r[2] for r in rows]
    assert dates == sorted(dates) and len(set(dates)) == 12
    assert all(d.month == m and d.day == 1 for _, m, d in rows)


def test_last_12_months_flag_is_latest_year(gold_run, db) -> None:
    latest = db(f"SELECT max(analysis_year) FROM {G}.dim_date")[0][0]
    assert db(f"SELECT count(*) FROM {G}.dim_date WHERE is_last_12_months <> (analysis_year = {latest})")[0][0] == 0

"""Customer Atlas views: each follows its rule and reconciles to the fact table."""
from __future__ import annotations

import pytest

G = "gold_fcae_foodhub"


def test_views_exist(gold_run, db) -> None:
    from pipelines.gold.build import ATLAS_VIEWS
    names = {r[0] for r in db("SELECT table_name FROM information_schema.tables WHERE table_schema = ? "
                              "AND table_type = 'VIEW'", [G])}
    assert set(ATLAS_VIEWS) <= names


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

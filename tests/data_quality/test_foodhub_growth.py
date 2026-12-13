"""Cross-selling, personas and partners (gold): each view follows its BRD rule and reconciles to its sources."""
from __future__ import annotations

G = "gold_fcae_foodhub"


def test_cross_selling_counts_add_up(gold_run, db) -> None:
    rows = db(f"SELECT customers_a, customers_both, customers_a_not_b, attach_rate_pct FROM {G}.vw_cross_selling")
    assert rows
    for a, both, a_not_b, rate in rows:
        assert both + a_not_b == a
        assert abs(rate - 100 * both / a) <= 0.05 + 1e-9   # rounded to 1 decimal


def test_cross_selling_buyers_match_transactions(gold_run, db) -> None:
    """'All' buyers of a product = distinct customers with a positive line in it in the last 3 years."""
    expected = dict(db(f"""
        SELECT p.category, count(DISTINCT f.customer_key) FROM {G}.fact_transaction f
        JOIN {G}.dim_date d USING (date_key) JOIN {G}.dim_product_services p USING (product_key)
        WHERE f.amount > 0 AND d.date > (SELECT max(date) FROM {G}.fact_transaction JOIN {G}.dim_date USING (date_key))
                                       - INTERVAL 3 YEAR
        GROUP BY 1"""))
    got = dict(db(f"SELECT DISTINCT product_a, customers_a FROM {G}.vw_cross_selling WHERE segment_name = 'All'"))
    assert got == expected


def test_cross_selling_customers_do_not_buy_the_offer(gold_run, db) -> None:
    bad = db(f"""
        SELECT count(*) FROM {G}.vw_cross_selling_customer x
        JOIN {G}.dim_customer c USING (customer_id)
        JOIN {G}.fact_transaction f ON f.customer_key = c.customer_key AND f.amount > 0
        JOIN {G}.dim_product_services p ON p.product_key = f.product_key AND p.category = x.product_to_offer""")[0][0]
    assert bad == 0
    tags = dict(db(f"SELECT DISTINCT customer_status, referral_tag FROM {G}.vw_cross_selling_customer"))
    assert all(tag == ("Referral previous customer" if status == "Previous" else "Referral current customer")
               for status, tag in tags.items())


def test_ideal_customers_follow_the_rule(gold_run, db, foodhub) -> None:
    rule = foodhub["personas"]["ideal_customer"]
    rows = db(f"SELECT segment_name, purchase_type, revenue_rank_share, is_ideal FROM {G}.vw_ideal_customer")
    assert len(rows) == db(f"SELECT count(*) FROM {G}.vw_customer_new_vs_repeat")[0][0]
    for _, ptype, share, ideal in rows:
        assert ideal == (ptype == rule["purchase_type"] and share <= rule["top_revenue_share"])
    assert {s for s, *_ , ideal in rows if ideal} == {"b2b", "b2c"}


def test_persona_matches_ideal_customers(gold_run, db) -> None:
    persona = {r[0]: r[1:] for r in db(f"SELECT segment_name, customers, ideal_customers, ideal_revenue_share_pct, "
                                       f"persona_text FROM {G}.vw_persona")}
    counts = {r[0]: r[1:] for r in db(f"SELECT segment_name, count(*), count(*) FILTER (WHERE is_ideal) "
                                      f"FROM {G}.vw_ideal_customer GROUP BY 1")}
    assert set(persona) == set(counts)
    for seg, (customers, ideal, share, text) in persona.items():
        assert (customers, ideal) == counts[seg]
        assert 0 < share <= 100 and text


def test_partner_counts_follow_config_and_radius(gold_run, db, foodhub) -> None:
    partners = foodhub["market"]["partners"]
    codes = {r[0] for r in db(f"SELECT naics FROM {G}.dim_partner_type")}
    assert codes == {t["naics"] for kind in partners.values() for t in kind}
    outside = db(f"""SELECT count(*) FROM {G}.fact_partner_count WHERE zip_code NOT IN
                     (SELECT zip_code FROM {G}.fact_market_area_zip WHERE area_type = 'Client location')""")[0][0]
    assert outside == 0
    total = db(f"SELECT sum(businesses) FROM {G}.fact_partner_count")[0][0]
    assert total == db(f"SELECT sum(businesses) FROM {G}.vw_partner_type")[0][0]
    assert total == db(f"SELECT sum(businesses) FROM {G}.vw_partner_zip")[0][0]


def test_partner_zips_ranked_by_potential(gold_run, db) -> None:
    for (kind,) in db(f"SELECT DISTINCT partner_kind FROM {G}.vw_partner_zip"):
        rows = db(f"SELECT priority_rank, potential_at_top_level FROM {G}.vw_partner_zip "
                  f"WHERE partner_kind = ? ORDER BY priority_rank", [kind])
        assert [r[0] for r in rows] == list(range(1, len(rows) + 1))
        potentials = [r[1] for r in rows]
        assert potentials == sorted(potentials, reverse=True)


def test_persona_story_is_complete(gold_run, db) -> None:
    """The persona in words: an introduction plus five sections per segment, every sentence filled in."""
    rows = db(f"SELECT segment_name, section_order, persona_name, body FROM {G}.vw_persona_story")
    sections: dict[str, list[int]] = {}
    for seg, order, name, body in rows:
        assert name and body and "None" not in body and "NULL" not in body
        sections.setdefault(seg, []).append(order)
    assert sections.pop("All") == [0]
    assert {s: sorted(v) for s, v in sections.items()} == {"b2b": [1, 2, 3, 4, 5], "b2c": [1, 2, 3, 4, 5]}
    ideal = dict(db(f"SELECT segment_name, ideal_customers FROM {G}.vw_persona"))
    for seg, n in ideal.items():
        body = db(f"SELECT body FROM {G}.vw_persona_story WHERE segment_name = ? AND section_order = 2", [seg])[0][0]
        assert f"these {n} customers" in body

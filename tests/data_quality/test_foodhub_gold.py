"""Gold: star schema, reconciled to silver, keys resolve, category-only products."""
from __future__ import annotations

from pipelines.gold.build import GOLD_TABLES

G = "gold_fcae_foodhub"


def test_gold_built(gold_run) -> None:
    _, results = gold_run
    assert [e.status for e, _ in results] == ["success"], results


def test_fact_reconciles_to_silver(gold_run, db) -> None:
    silver = db("SELECT count(*), sum(revenue) FROM silver_fcae_foodhub.transactions")[0]
    fact = db(f"SELECT count(*), sum(amount) FROM {G}.fact_transaction")[0]
    assert fact == silver


def test_foreign_keys_resolve(gold_run, db) -> None:
    checks = {
        "date_key": "dim_date", "customer_key": "dim_customer", "product_key": "dim_product_services",
        "client_location_key": "dim_client_location",
    }
    for key, dim in checks.items():
        orphans = db(f"SELECT count(*) FROM {G}.fact_transaction f LEFT JOIN {G}.{dim} d USING ({key}) "
                     f"WHERE d.{key} IS NULL")[0][0]
        assert orphans == 0, key
    for key, dim in {"segment_key": "dim_customer_segment", "location_key": "dim_location"}.items():
        orphans = db(f"SELECT count(*) FROM {G}.dim_customer c LEFT JOIN {G}.{dim} d USING ({key}) "
                     f"WHERE d.{key} IS NULL")[0][0]
        assert orphans == 0, key


def test_keys_unique(gold_run, db) -> None:
    for table, key in {"dim_date": "date_key", "dim_customer": "customer_key", "dim_location": "location_key",
                       "dim_product_services": "product_key", "dim_customer_segment": "segment_key",
                       "dim_client_location": "client_location_key", "fact_transaction": "transaction_id"}.items():
        total, distinct = db(f"SELECT count(*), count(DISTINCT {key}) FROM {G}.{table}")[0]
        assert total == distinct, table


def test_products_category_only(gold_run, db) -> None:
    cols = [r[0] for r in db("SELECT column_name FROM information_schema.columns WHERE table_schema = ? "
                             "AND table_name = 'dim_product_services' ORDER BY ordinal_position", [G])]
    assert cols == ["client_name", "product_key", "category"]


def test_every_table_has_client_name_not_client_id(gold_run, db) -> None:
    for table in GOLD_TABLES:
        cols = {r[0] for r in db("SELECT column_name FROM information_schema.columns WHERE table_schema = ? "
                                 "AND table_name = ?", [G, table])}
        assert "client_name" in cols and "client_id" not in cols, table


def test_dim_customer_matches_silver(gold_run, db) -> None:
    assert db(f"SELECT count(*) FROM {G}.dim_customer")[0][0] == \
        db("SELECT count(DISTINCT customer_id) FROM silver_fcae_foodhub.transactions")[0][0]


def test_dim_date_is_continuous(gold_run, db) -> None:
    n, lo, hi = db(f"SELECT count(*), min(date), max(date) FROM {G}.dim_date")[0]
    assert n == (hi - lo).days + 1

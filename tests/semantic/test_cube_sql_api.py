"""Cube SQL API (Postgres wire protocol): what Superset connects to.

Starts its own Cube server with the SQL API on a free port and a random password, then
queries it with psycopg2, the same driver Superset uses. Numbers must match gold.
Skipped if semantic/node_modules is missing (run `make semantic-setup`).
"""
from __future__ import annotations

import os
import secrets
import socket
import subprocess
import time

import psycopg2
import pytest

from pipelines.common.config import gold_export_dir
from tests.semantic.test_cube_model import G, SEMANTIC, arc_window, free_port

USER = "fcae_reports"


@pytest.fixture(scope="module")
def sql(settings, foodhub, gold_run):
    if not (SEMANTIC / "node_modules" / ".bin" / "cubejs-server").exists():
        pytest.skip("Cube not installed: run make semantic-setup")
    password, pg_port = secrets.token_hex(16), free_port()
    env = {**os.environ, "CUBEJS_DB_TYPE": "duckdb", "CUBEJS_DEV_MODE": "false",
           "CUBEJS_API_SECRET": secrets.token_hex(32), "CUBEJS_SCHEMA_PATH": "model", "PORT": str(free_port()),
           "CUBEJS_LOG_LEVEL": "error", "CUBEJS_CACHE_AND_QUEUE_DRIVER": "memory",
           "CUBEJS_PG_SQL_PORT": str(pg_port), "CUBEJS_SQL_USER": USER, "CUBEJS_SQL_PASSWORD": password,
           "FCAE_GOLD_DIR": str(gold_export_dir(settings, foodhub))}
    proc = subprocess.Popen([str(SEMANTIC / "node_modules" / ".bin" / "cubejs-server")], cwd=SEMANTIC, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(60):
            try:
                conn = psycopg2.connect(host="127.0.0.1", port=pg_port, user=USER, password=password, dbname="cube")
                break
            except psycopg2.OperationalError:
                time.sleep(0.5)
        else:
            pytest.fail("Cube SQL API did not start")

        def query(statement: str) -> list[tuple]:
            with conn.cursor() as cur:
                cur.execute(statement)
                return cur.fetchall()
        yield query
        conn.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_sales_view_is_exposed(sql) -> None:
    tables = {t for (t,) in sql("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}
    assert {"sales", "customer_status", "purchase_frequency", "seasonality"} <= tables


def test_total_revenue_matches_fact(sql, db) -> None:
    (revenue, lines), = sql("SELECT MEASURE(revenue), MEASURE(lines) FROM sales")
    expected = db(f"SELECT sum(amount), count(*) FROM {G}.fact_transaction")[0]
    assert float(revenue) == pytest.approx(float(expected[0]), abs=0.01)
    assert int(lines) == expected[1]


def test_arc_cd_match_gold_view(sql, db) -> None:
    start, end = arc_window(db)
    rows = sql(f"""SELECT category, MEASURE(revenue), MEASURE(buyers), MEASURE(all_buyers), MEASURE(arc),
                          MEASURE(cd_pct), MEASURE(arc_x_cd)
                   FROM sales WHERE date >= '{start}' AND date < CAST('{end}' AS DATE) + INTERVAL '1 day'
                   GROUP BY 1""")
    got = {r[0]: r[1:] for r in rows}
    expected = db(f"SELECT category, category_revenue, category_customers, total_customers, arc, cd, arc_x_cd "
                  f"FROM {G}.vw_current_region_arc_cd")
    assert set(got) == {e[0] for e in expected}
    for category, *values in expected:
        for actual, want in zip(got[category], values):
            assert float(actual) == pytest.approx(float(want), abs=0.01), category


def test_category_filter_keeps_all_buyers(sql) -> None:
    """Like REMOVEFILTERS: filtering on a category must not shrink the CD denominator."""
    (total,), = sql("SELECT MEASURE(buyers) FROM sales")
    (filtered,), = sql("SELECT MEASURE(all_buyers) FROM sales WHERE category = 'Produce'")
    assert int(filtered) == int(total)

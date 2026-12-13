# Semantic model (Cube)

The semantic model sits between the gold layer and every report. Tables, relationships and
measures are defined once here. Report tools (Superset now, Power BI later) ask for
"ARC by category for b2b in 2026", and Cube writes the SQL.

```
gold (DuckDB) --make gold--> Parquet --> Cube (in-memory DuckDB) --> REST / SQL API --> reports
```

## Run it

```
make semantic-setup   # once: npm install + semantic/.env with a random secret
make gold             # writes data/exports/<database>/gold/*.parquet
make semantic         # Cube at http://localhost:4000 (playground in dev mode)
```

## Connect Superset (SQL API)

Cube also speaks the Postgres wire protocol, so Superset sees it as a Postgres database.
Settings live in `semantic/.env` (`CUBEJS_PG_SQL_PORT`, `CUBEJS_SQL_USER`, `CUBEJS_SQL_PASSWORD`).

```
make semantic        # Cube REST on :4000 and SQL API on :15432
make superset-cube   # once: registers database "FCAE Cube" in Superset from semantic/.env
make superset        # http://localhost:8088
```

Tables seen by Superset: `sales` (the main view) plus `customer_status`, `purchase_frequency`,
`seasonality` and the cubes. Measures are wrapped in `MEASURE()`, e.g.
`SELECT category, MEASURE(arc), MEASURE(cd_pct) FROM sales GROUP BY 1`. Superset's own SUM/AVG
must not be put on top of ARC or CD %: Cube recalculates them for every slice.

## Model

| File | Contents |
| --- | --- |
| `cube.js` | In-memory DuckDB; registers each gold Parquet file as `gold.<table>` |
| `model/cubes/fact_transaction.js` | The fact, its joins and all sales measures |
| `model/cubes/dimensions.js` | Date, product (category only), customer, segment, customer location, client location |
| `model/cubes/atlas.js` | Customer Atlas views: new vs repeat, purchase frequency, seasonality |
| `model/cubes/geography.js` | Customer Atlas geography: customers by area, distance bands, operating radius |
| `model/cubes/market.js` | Industry Analysis and Expansion Blueprint: penetration, benchmark levels, distance bands, potential, competitors, industry standard, market share, expansion cities and 5-year path |
| `model/views/foodhub_sales.js` | `sales`: the one view report tools use (like a Power BI fields pane) |

Relationships (all many-to-one from the fact): `fact_transaction` → `dim_date`, `dim_product_services`,
`dim_customer` (→ `dim_customer_segment`, `dim_location`), `dim_client_location`.
Client locations have their own cube, so there is a single path from the fact to each kind of place.

## Measures and their Power BI (DAX) equivalents

| Measure | Definition | DAX |
| --- | --- | --- |
| Revenue | `SUM(amount)`, net, refunds negative | `SUM ( fact_transaction[amount] )` |
| Quantity | `SUM(quantity)` | `SUM ( fact_transaction[quantity] )` |
| Lines | count of invoice lines | `COUNTROWS ( fact_transaction )` |
| Invoices | distinct invoices | `DISTINCTCOUNT ( fact_transaction[invoice_id] )` |
| Buyers | distinct customers with a positive line | `CALCULATE ( DISTINCTCOUNT ( fact_transaction[customer_key] ), fact_transaction[amount] > 0 )` |
| ARC | Revenue / Buyers | `DIVIDE ( [Revenue], [Buyers] )` |
| All Buyers | Buyers with category removed from grouping and filters | `CALCULATE ( [Buyers], REMOVEFILTERS ( dim_product_services ) )` |
| CD % | Buyers / All Buyers × 100 | `DIVIDE ( [Buyers], [All Buyers] ) * 100` |
| ARC × CD | Revenue / All Buyers | `DIVIDE ( [Revenue], [All Buyers] )` |

ARC and CD % are not additive. They are recalculated for every slice, never summed or averaged.
`All Buyers` is a Cube multi-stage measure (`grain.exclude` + `filter.exclude` on category), the
equivalent of `REMOVEFILTERS` on the product dimension. Segment and date filters still apply.

Each measure carries its DAX in `meta.dax`, for the later move to a Power BI semantic model.

## Tests

`tests/semantic/test_cube_model.py` starts its own Cube server and checks that the measures
return the same numbers as the gold tables and views (ARC, CD %, totals, filter behaviour).
`tests/semantic/test_cube_sql_api.py` does the same through the SQL API, with psycopg2 like Superset.

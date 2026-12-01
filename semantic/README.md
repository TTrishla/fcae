# Semantic model (Cube)

The semantic model sits between the gold layer and every report. Tables, relationships and
measures are defined once here. Report tools (Evidence now, Power BI later) ask for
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

## Model

| File | Contents |
| --- | --- |
| `cube.js` | In-memory DuckDB; registers each gold Parquet file as `gold.<table>` |
| `model/cubes/fact_transaction.js` | The fact, its joins and all sales measures |
| `model/cubes/dimensions.js` | Date, product (category only), customer, segment, customer location, client location |
| `model/cubes/atlas.js` | Customer Atlas views: new vs repeat, purchase frequency, seasonality |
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

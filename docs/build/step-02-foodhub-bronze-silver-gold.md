# Step 2: bronze, silver and gold for demo_foodhub

Scope: `demo_foodhub` only (`status: active`). `demo_spa` is parked at raw.

## Warehouse

One DuckDB database per client, one schema per layer. Names come from the client config.

```
data/warehouse/fcae_client1_foodhub.duckdb
  bronze_fcae_foodhub.transactions     one combined table, raw text
  silver_fcae_foodhub.transactions     one clean table, after quality checks
  gold_fcae_foodhub.*                  star schema (dims + fact)
  ops.run_log, ops.loaded_files, ops.dq_results, ops.dq_rejected_rows
```

## Bronze

- One row per transaction line: `invoicing` and `online_orders` stacked.
- The matching `customers` and `products` columns are attached by key.
- Every value is the raw text. A key with no match leaves the lookup columns NULL.
- Metadata on each row: `_client_name`, `_source_system`, `_source_file`, `_file_row_number`, `_lookup_files`, `_batch_id`, `_loaded_at`, `_row_hash` (hash of the raw transaction line).
- A transaction file already loaded (same sha256) is skipped and logged.
- Customers who never ordered and products never sold are not in bronze. They stay in raw.

## Silver

- Lean: data quality checks, then one table ready for gold.
- Checks are in `pipelines/silver/build.py`. `reject` keeps a row out of silver (listed in `ops.dq_rejected_rows`), `warn` only counts, and `fix` counts rows silver corrects. All results go to `ops.dq_results`.
- Address: the delivery address is used, with billing as the fallback. The street is split into `address_1` and `address_2` (Apt., Suite, Unit).
- `latitude`/`longitude` are zip code centers from the US Census Gazetteer (`make reference`). Synthetic streets do not geocode, so `geocode_level` is `zip`.
- `customer_segment` is b2b or b2c, taken from the source channel.
- `revenue` is net of discount. Refunds are negative.

## Gold

`fact_transaction`, `dim_customer`, `dim_customer_segment`, `dim_location`, `dim_product_services`, `dim_client_location`, `dim_date`.

- Every table carries `client_name`.
- Products are at category level only: no sub-category in gold until confirmed.
- `fact_transaction` must reconcile to silver (row count and revenue), or the build fails.

## Make

`make foodhub` runs data → reference → bronze → silver → gold. `make test` runs the tests.

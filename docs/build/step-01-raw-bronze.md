# Step 1: raw folder and bronze layer

> **Update:** the bronze design below (shared `fcae.duckdb`, one table per source) was replaced in step 2 by one database per client and one combined bronze table. See `step-02-foodhub-bronze-silver-gold.md`. The raw sections still apply.

Goal: generate synthetic data for two demo clients, land it in a raw folder, and load it into a bronze layer, exactly as received, with full load tracking. No cleaning happens in this step.

## 1. Client configs

Create `config/clients/demo_foodhub.yaml` and `config/clients/demo_spa.yaml` with:

- `client_id`, `display_name`, `industry`, `naics` (food hub: 424480; spa: 812199, to be verified), `business_model` (b2b, b2c or both)
- `locations`: name, type (HQ, warehouse, store), zip code
- `sources`: source system name, file format, expected file pattern
- `generator`: row target, random seed, date range

## 2. Synthetic data generators

In `data/synthetic/generator/`: shared helpers plus one module per client. Use Faker with a fixed seed. Use real US zip codes for each client's region. Output goes to the raw folder (section 3).

### demo_foodhub: clean data, ~1,000 lines

- Region: Northeast Ohio. One warehouse (HQ).
- Sources:
  - `invoicing`: B2B invoices, about 70% of lines. Columns: invoice_id, invoice_date, customer_id, product_id, quantity, unit_price, amount, location_id.
  - `online_orders`: B2C household orders, about 30% of lines, same shape.
  - `customers`: customer master. customer_id, customer_name, segment (grocer, restaurant, school, food bank, household), street address, city, state, zip.
  - `products`: product_id, product_name, category, sub_category.
- Three years of history. Weekly repeat orders from B2B customers. Produce seasonality peaking in summer and fall.
- Data quality: complete fields, consistent IDs, ISO dates, valid zips, refunds as negative amounts referencing the original invoice. At most a handful of minor issues, all listed in the manifest.

### demo_spa: very messy data, ~2,000 lines

- Region: one US metro, two spa locations a few miles apart.
- Sources:
  - `pos_old`: checkout export from the old point-of-sale system (first year).
  - `pos_new`: export from the new system after a migration (second year), with **different column names and formats** (schema drift).
  - `bookings`: appointment system export.
  - `gift_cards`: a manually kept Excel log.
- Sells massages, facials, body treatments, nails, add-ons, retail products, packages, memberships and gift cards.
- Inject these real-world problems, at roughly these rates:
  - Walk-ins: about 55% of lines with no customer ID; name blank or "Walk-in", "WALK IN", "Guest", "cash".
  - The same person written different ways: "Sarah Johnson", "S. Johnson", " sarah johnson", "Johnson, Sarah".
  - Addresses missing for about 80% of customers; partial zips (4 digits, ZIP+4, zip in the city field).
  - Phone numbers in mixed formats, sometimes the only identifier.
  - Sources that don't match: bookings with no checkout (no-shows), checkouts with no booking (walk-ins).
  - Mixed date formats: MM/DD/YYYY, DD-MM-YY, ISO, 12-hour times, and Excel serial numbers in the gift card log.
  - Refunds recorded as positive amounts with a note ("refund", "RFND"); voids.
  - Exact and near-duplicate rows from re-exports.
  - Tips folded into the amount on some rows, in a separate column on others.
  - Discounts as separate negative lines on some rows, baked into the price on others.
  - Inconsistent service names: "60 Min Massage", "Massage-60", "Swedish 60min", "Deep tissue - Maria" (staff name in the service).
  - Packages and memberships sold upfront, then redeemed as $0 lines (double-counting risk).
  - Gift cards bought by one person and used by another.
  - Couples treatments: one invoice, two people.
  - Test and training transactions ("TEST", $0.01).
  - Amounts stored as text with "$" and commas.
  - Free-text notes that hold useful facts ("lives in 98103", "referred by Jane").
  - Customer segment mostly missing, with inconsistent labels.

### Manifest (ground truth)

Each generator writes `_manifest.json` into the client's raw folder: every injected problem, its count, and the affected row IDs. Later steps use it to prove the data check catches every problem.

## 3. Raw folder

- Layout: `data/raw/<client_id>/<source_system>/<load_date>/<file>`
- Raw is immutable: files are never edited after landing.
- Add `data/raw/`, `data/warehouse/` and `*.duckdb` to `.gitignore`.

## 4. Bronze layer

- DuckDB file: `data/warehouse/fcae.duckdb`. Schemas: `bronze`, `ops`.
- One bronze table per client and source: `bronze.<client_id>__<source_system>`. When columns drift between files of one source (`pos_old`, `pos_new`), keep them as separate sources.
- Every business column stored as text, exactly as received: no trimming, no casting, no dedupe.
- Metadata columns on every row: `_client_id`, `_source_system`, `_source_file`, `_file_row_number`, `_batch_id`, `_loaded_at`, `_row_hash`.
- Excel files read cell values as text.
- Idempotent: a file already loaded (same file hash) is skipped and logged as skipped.
- The loader reads sources from the client configs; adding a client needs no code change.
- `ops.run_log`: run_id, pipeline, client_id, source_system, source_file, started_at, ended_at, status, rows_in, rows_loaded, error_message.

## 5. Makefile targets

- `make setup` install dependencies
- `make data` generate both clients
- `make bronze` load raw into bronze
- `make step1` data + bronze
- `make test` run tests

## 6. Tests (pytest)

- Same seed gives identical files (file hashes match).
- Row targets met: ~1,000 for demo_foodhub, ~2,000 for demo_spa.
- Bronze row count equals raw row count for every file.
- Re-running bronze adds no rows; run_log shows the files as skipped.
- Every bronze row has all metadata columns filled.
- Bronze values match the raw text exactly (sample check).
- demo_spa manifest exists, and every problem type has a count above zero.
- demo_foodhub required fields are complete.

## 7. Documentation

Add the bronze tables and their columns to `docs/data/data-dictionary.md`.

## Done when

`make step1` runs from a fresh clone, both clients land in raw and bronze, `make test` passes, `ops.run_log` shows every load, and `git status` shows no data files.

## Out of scope for this step

Census API and other reference data (next step), silver, gold, ML, AI, the API, the website, and anything in `fabric/`.

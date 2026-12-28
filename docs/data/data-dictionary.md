# Data dictionary

Synthetic demo data only. Built by `make foodhub`.

Database: `data/warehouse/fcae_client1_foodhub.duckdb` (one DuckDB file per client). Schemas: `bronze_fcae_foodhub`, `silver_fcae_foodhub`, `gold_fcae_foodhub`, `ops`.

## `bronze_fcae_foodhub.transactions`

One row per raw transaction line (invoicing + online_orders), with the customer and product columns attached. All business values are raw text.

| Column | Type |
| --- | --- |
| `invoice_id` | VARCHAR |
| `line_id` | VARCHAR |
| `invoice_date` | VARCHAR |
| `customer_id` | VARCHAR |
| `product_id` | VARCHAR |
| `quantity` | VARCHAR |
| `unit_price` | VARCHAR |
| `discount_amount` | VARCHAR |
| `amount` | VARCHAR |
| `client_location_id` | VARCHAR |
| `original_invoice_id` | VARCHAR |
| `customer_name` | VARCHAR |
| `segment` | VARCHAR |
| `delivery_street` | VARCHAR |
| `delivery_city` | VARCHAR |
| `delivery_state` | VARCHAR |
| `delivery_zip` | VARCHAR |
| `billing_street` | VARCHAR |
| `billing_city` | VARCHAR |
| `billing_state` | VARCHAR |
| `billing_zip` | VARCHAR |
| `product_name` | VARCHAR |
| `category` | VARCHAR |
| `sub_category` | VARCHAR |
| `unit` | VARCHAR |
| `_client_name` | VARCHAR |
| `_source_system` | VARCHAR |
| `_source_file` | VARCHAR |
| `_file_row_number` | BIGINT |
| `_lookup_files` | VARCHAR |
| `_batch_id` | VARCHAR |
| `_loaded_at` | TIMESTAMP |
| `_row_hash` | VARCHAR |

## `silver_fcae_foodhub.transactions`

One clean row per invoice line, after quality checks. Rejected rows are listed in `ops.dq_rejected_rows`.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location` | VARCHAR |
| `client_address` | VARCHAR |
| `client_latitude` | DOUBLE |
| `client_longitude` | DOUBLE |
| `customer_id` | VARCHAR |
| `customer_name` | VARCHAR |
| `customer_segment` | VARCHAR |
| `customer_type` | VARCHAR |
| `address_1` | VARCHAR |
| `address_2` | VARCHAR |
| `zipcode` | VARCHAR |
| `city` | VARCHAR |
| `state` | VARCHAR |
| `analytic_address` | VARCHAR |
| `latitude` | DOUBLE |
| `longitude` | DOUBLE |
| `geocode_level` | VARCHAR |
| `invoice_number` | VARCHAR |
| `project_id` | VARCHAR |
| `line_id` | INTEGER |
| `invoice_date` | DATE |
| `product_service_category` | VARCHAR |
| `product_service_sub_category` | VARCHAR |
| `revenue` | DECIMAL(12,2) |
| `quantity` | INTEGER |

## `gold_fcae_foodhub.fact_transaction`

One row per invoice line. `amount` = silver `revenue` (net; refunds negative). `segment_key` = the segment of this sale (a customer can buy in more than one segment); `project_id` groups instalment invoices into one project (NULL when the client has no project column).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `transaction_id` | VARCHAR |
| `invoice_id` | VARCHAR |
| `date_key` | INTEGER |
| `customer_key` | INTEGER |
| `product_key` | INTEGER |
| `client_location_key` | INTEGER |
| `segment_key` | INTEGER |
| `project_id` | VARCHAR |
| `amount` | DECIMAL(12,2) |
| `quantity` | INTEGER |

## `gold_fcae_foodhub.dim_customer`

One row per customer who has a transaction. `segment_key` = the customer's latest segment (for per-customer views); revenue by segment uses `fact_transaction.segment_key`.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `customer_key` | INTEGER |
| `customer_id` | VARCHAR |
| `customer_name` | VARCHAR |
| `segment_key` | INTEGER |
| `customer_type` | VARCHAR |
| `location_key` | INTEGER |

## `gold_fcae_foodhub.dim_customer_segment`

The client's segments from the config (`segments`: any names, in order), then any segment found in the data but not configured (basis customer; silver warns). `value_basis` = the unit of ARC and CD: customer, transaction or project (see `docs/build/step-03-segments-arc-penetration.md`).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `segment_description` | VARCHAR |
| `value_basis` | VARCHAR |

## `gold_fcae_foodhub.dim_location`

Customer and client addresses, with zip-level coordinates.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `location_key` | INTEGER |
| `address` | VARCHAR |
| `zip_code` | VARCHAR |
| `city` | VARCHAR |
| `state` | VARCHAR |
| `region` | VARCHAR |
| `latitude` | DOUBLE |
| `longitude` | DOUBLE |
| `geocode_level` | VARCHAR |

## `gold_fcae_foodhub.dim_product_services`

Category level only (no sub-category in gold until confirmed).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `product_key` | INTEGER |
| `category` | VARCHAR |

## `gold_fcae_foodhub.dim_client_location`

The client's HQ, stores and branches (from the client config). `radius_miles` = the analyst's confirmed operating radius, from `config/clients/<client_id>_operating_radius.csv` (NULL until the file exists; `vw_operating_radius_setting` then uses the suggested radius).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location_key` | INTEGER |
| `location_name` | VARCHAR |
| `location_type` | VARCHAR |
| `location_key` | INTEGER |
| `radius_miles` | DOUBLE |

## `gold_fcae_foodhub.dim_date`

One row per day from the first to the last invoice date.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `date_key` | INTEGER |
| `date` | DATE |
| `month` | BIGINT |
| `quarter` | BIGINT |
| `year` | BIGINT |
| `day_of_week` | VARCHAR |

## `ops.run_log`

One row per file (bronze) or per build (silver, gold).

| Column | Type |
| --- | --- |
| `run_id` | VARCHAR |
| `pipeline` | VARCHAR |
| `client_name` | VARCHAR |
| `source_system` | VARCHAR |
| `source_file` | VARCHAR |
| `started_at` | TIMESTAMP |
| `ended_at` | TIMESTAMP |
| `status` | VARCHAR |
| `rows_in` | BIGINT |
| `rows_loaded` | BIGINT |
| `error_message` | VARCHAR |

## `ops.loaded_files`

Raw files already in bronze, by sha256.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `source_system` | VARCHAR |
| `source_file` | VARCHAR |
| `file_sha256` | VARCHAR |
| `batch_id` | VARCHAR |
| `run_id` | VARCHAR |
| `rows_loaded` | BIGINT |
| `loaded_at` | TIMESTAMP |

## `ops.dq_results`

One row per quality check per silver run: action (reject, warn, fix), rows affected, status. Line checks, then three soft checks on the whole table (warn only): `data_history` (under 12 months of data), `segment_in_config` (segments the config does not list), `value_basis_fit` (a segment's value basis may not suit how its customers buy).

| Column | Type |
| --- | --- |
| `run_id` | VARCHAR |
| `client_name` | VARCHAR |
| `check_name` | VARCHAR |
| `action` | VARCHAR |
| `rows_affected` | BIGINT |
| `status` | VARCHAR |
| `description` | VARCHAR |
| `checked_at` | TIMESTAMP |

## `ops.dq_rejected_rows`

Rows kept out of silver, and which check rejected them.

| Column | Type |
| --- | --- |
| `run_id` | VARCHAR |
| `client_name` | VARCHAR |
| `check_name` | VARCHAR |
| `source_file` | VARCHAR |
| `file_row_number` | BIGINT |
| `invoice_id` | VARCHAR |
| `line_id` | VARCHAR |

## Customer Atlas views (`gold_fcae_foodhub`)

### `gold_fact_arc_cd`

Gold fact table (stored as a table; every downstream view reads it). ARC and CD, the one source: one row per segment (of the sale) and product category for the whole client (all locations together), last 12 months. The unit follows the segment's `value_basis`: customer, transaction (invoice) or project (a line without a project ID counts its invoice). `arc` = revenue / units with the product; `cd_pct` = units with it / all units in the segment × 100; `revenue_per_unit` = ARC × CD / 100. segment_key 0 `All segments` = every sale on the customer basis.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `segment_description` | VARCHAR |
| `value_basis` | VARCHAR |
| `unit` | VARCHAR |
| `product_key` | INTEGER |
| `category` | VARCHAR |
| `revenue` | DECIMAL(38,2) |
| `units` | BIGINT |
| `units_total` | BIGINT |
| `arc` | DOUBLE |
| `cd_pct` | DOUBLE |
| `revenue_per_unit` | DOUBLE |
| `window_start` | DATE |
| `window_end` | DATE |

### `vw_current_region_arc_cd`

The Customer Atlas product view: ARC and CD per product category for the whole client and every segment (customer basis), last 12 months. Read from `gold_fact_arc_cd` (segment_key 0).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `category` | VARCHAR |
| `category_revenue` | DECIMAL(38,2) |
| `category_customers` | BIGINT |
| `total_customers` | BIGINT |
| `arc` | DOUBLE |
| `cd` | DOUBLE |
| `arc_x_cd` | DOUBLE |
| `window_start` | DATE |
| `window_end` | DATE |

### `vw_customer_new_vs_repeat`

Per customer, last 3 years: purchase_type (One-time / Repeat) and customer_status (New / Current / Previous).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `customer_id` | VARCHAR |
| `customer_name` | VARCHAR |
| `segment_name` | VARCHAR |
| `purchase_dates` | BIGINT |
| `first_purchase` | DATE |
| `last_purchase` | DATE |
| `revenue` | DECIMAL(38,2) |
| `purchase_type` | VARCHAR |
| `customer_status` | VARCHAR |

### `vw_customer_purchase_frequency`

Per customer per year: purchase dates, active months, purchase_pattern (One-time / Burst / Occasional / Frequent).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `customer_id` | VARCHAR |
| `customer_name` | VARCHAR |
| `segment_name` | VARCHAR |
| `client_location` | VARCHAR |
| `analysis_year` | INTEGER |
| `analysis_year_label` | VARCHAR |
| `purchase_dates` | BIGINT |
| `active_months` | BIGINT |
| `avg_days_between` | DOUBLE |
| `first_purchase` | DATE |
| `last_purchase` | DATE |
| `purchase_pattern` | VARCHAR |

### `vw_seasonality`

Average revenue and customers per calendar month, with seasonal index; split by category and segment ('All' = total).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `category` | VARCHAR |
| `segment_name` | VARCHAR |
| `month` | BIGINT |
| `years_of_data` | BIGINT |
| `avg_monthly_revenue` | DOUBLE |
| `avg_monthly_customers` | DOUBLE |
| `seasonal_index` | DOUBLE |

### `vw_cross_selling`

Cross-selling (BRD): one row per product pair and segment (`All` = both), last 3 years: buyers of A, of B, of both, the attach rate (% of A buyers who also buy B) and A buyers who do not buy B. No target or revenue figure.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `segment_name` | VARCHAR |
| `product_a` | VARCHAR |
| `product_b` | VARCHAR |
| `customers_a` | BIGINT |
| `customers_b` | BIGINT |
| `customers_both` | BIGINT |
| `attach_rate_pct` | DOUBLE |
| `customers_a_not_b` | BIGINT |

### `vw_cross_selling_customer`

The customer list behind cross-selling: each customer and a product they do not buy yet, with the product they buy that leads to it most often, and the referral tag from customer status (Referral current / previous customer).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `customer_id` | VARCHAR |
| `customer_name` | VARCHAR |
| `segment_name` | VARCHAR |
| `customer_type` | VARCHAR |
| `customer_status` | VARCHAR |
| `referral_tag` | VARCHAR |
| `last_12_months` | VARCHAR |
| `product_to_offer` | VARCHAR |
| `because_they_buy` | VARCHAR |
| `attach_rate_pct` | DOUBLE |

## Industry Analysis and Expansion Blueprint (`gold_fcae_foodhub`)

Built by `sql/gold/market_tables.sql` and `sql/gold/market_views.sql` from the public reference data
(`make reference-market`, `pipelines/reference/market.py`) and the client config (`market`, `expansion`).
Customers = buyers with a positive line, by their zip code. Distances are straight-line miles between zip code centres.

### `dim_target_market_attribute`

Who counts as a potential customer, per segment (client config `market.target_market`, any configured segment): an entry with NAICS counts businesses (ZIP Code Business Patterns), one with ACS income columns counts households, with official names.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `attribute_key` | INTEGER |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `attribute_type` | VARCHAR |
| `source` | VARCHAR |
| `code` | VARCHAR |
| `official_name` | VARCHAR |

### `fact_market_area_zip`

Zip codes whose centre is inside each area: each client location's own radius (`vw_operating_radius_setting.radius_miles`), and each candidate expansion city out to the widest coverage. Distance in straight-line miles.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `area_type` | VARCHAR |
| `area_name` | VARCHAR |
| `area_order` | INTEGER |
| `chosen` | BOOLEAN |
| `client_location_key` | INTEGER |
| `zip_code` | VARCHAR |
| `city` | VARCHAR |
| `state` | VARCHAR |
| `latitude` | DOUBLE |
| `longitude` | DOUBLE |
| `distance_miles` | DOUBLE |

### `fact_household_income`

Households by income band (ACS B19001) for every zip code in an area.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `zip_code` | VARCHAR |
| `acs_column` | VARCHAR |
| `households` | INTEGER |

### `fact_target_market_count`

Potential customers per zip code and attribute: businesses per year (ZIP Code Business Patterns) and households (ACS). `is_current` marks the counts the reports use.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `zip_code` | VARCHAR |
| `attribute_key` | INTEGER |
| `year` | INTEGER |
| `count` | INTEGER |
| `is_current` | BOOLEAN |

### `fact_competitor_count`

Competitors (ZBP, 4-digit NAICS from config) per zip code and year inside the client's radius.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `zip_code` | VARCHAR |
| `year` | INTEGER |
| `naics` | VARCHAR |
| `businesses` | INTEGER |

### `ref_industry_figure`

Published figures: competitors by type in the metro area (2022 Economic Census), sales by business size in the state (SUSB 2022), food hub survey (config/reference/industry_figures.yaml).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `figure_group` | VARCHAR |
| `code` | VARCHAR |
| `label` | VARCHAR |
| `source` | VARCHAR |
| `geography` | VARCHAR |
| `businesses` | INTEGER |
| `sales` | DOUBLE |
| `employees` | INTEGER |
| `is_closest` | BOOLEAN |
| `figure_order` | INTEGER |

### `ref_household_spending`

Household spending a year by income class (BLS Consumer Expenditure Surveys 2023, Table 1203), mapped to ACS income columns.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `bls_class` | VARCHAR |
| `acs_column` | VARCHAR |
| `food_at_home` | DOUBLE |
| `fruits_and_vegetables` | DOUBLE |

### `vw_operating_radius_setting`

Operating radius per client location: `suggested_miles` = the smallest distance band edge covering 85% of the location's customers (`vw_distance_bands`), `confirmed_miles` = the analyst's radius file, `radius_miles` = the radius the market area uses (confirmed, else suggested), `radius_status` says which.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location_key` | INTEGER |
| `location_name` | VARCHAR |
| `suggested_miles` | DOUBLE |
| `confirmed_miles` | DOUBLE |
| `radius_miles` | DOUBLE |
| `radius_status` | VARCHAR |

### `vw_data_coverage`

How much history the data covers, for every report. `months_of_data` = first to last date (inclusive) / 30.44, rounded; `data_flag` red under 12 months (not enough for an annual analysis), green at 12, purple over 12; `data_note` = "Based on N months of data". Reports only; the analysis always uses the last 12 months.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `first_date` | DATE |
| `last_date` | DATE |
| `months_of_data` | INTEGER |
| `years_of_data` | DOUBLE |
| `data_flag` | VARCHAR |
| `data_flag_label` | VARCHAR |
| `data_note` | VARCHAR |

### `vw_benchmark_level_setting`

The benchmark levels and percentiles from the client config (level_order 1 = highest).

| Column | Type |
| --- | --- |
| `level_order` | INTEGER |
| `level` | VARCHAR |
| `percentile` | DOUBLE |

### `vw_revenue_per_customer`

Per segment (of each sale), whole client: revenue and buyers (in the segment's unit: customers, invoices or projects) in the last 12 months, and the value of one new customer: `revenue_per_customer` = sum over products of ARC × CD (`gold_fact_arc_cd.revenue_per_unit`) on the segment's value basis.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `value_basis` | VARCHAR |
| `revenue_12m` | DECIMAL(38,2) |
| `buyers_12m` | BIGINT |
| `revenue_per_customer` | DOUBLE |

### `gold_fact_zip_penetration`

Gold fact table, zip code penetration (stored as a table; penetration, benchmark, potential, expansion and the story read it). One row per zip code of the client's market area (inside any location's radius, each zip code once) and segment: target market, customers (last `penetration_months`, by the segment of each sale: a customer buying in two segments counts in both), revenue (last 12 months). Customers are counted in the segment's value basis, the same unit as ARC: customers, invoices (transaction basis) or projects. `client_location` = the zip code's nearest location, with its distance and distance band; `locations_in_reach` = how many locations' radii include it. Segments without a target market get 0.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `zip_code` | VARCHAR |
| `segment_key` | INTEGER |
| `client_location_key` | INTEGER |
| `client_location` | VARCHAR |
| `city` | VARCHAR |
| `state` | VARCHAR |
| `zip_label` | VARCHAR |
| `latitude` | DOUBLE |
| `longitude` | DOUBLE |
| `distance_miles` | DOUBLE |
| `locations_in_reach` | BIGINT |
| `band_order` | INTEGER |
| `band_label` | VARCHAR |
| `segment_name` | VARCHAR |
| `target_market` | HUGEINT |
| `customers` | BIGINT |
| `revenue_12m` | DECIMAL(38,2) |

### `vw_penetration_zip`

Penetration % per zip code and segment, and how the benchmark uses it (`zip_group`): in the benchmark, excluded as unusually high (above Q3 + IQR multiple), excluded for no customers, or no target market.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `zip_code` | VARCHAR |
| `segment_key` | INTEGER |
| `client_location_key` | INTEGER |
| `client_location` | VARCHAR |
| `city` | VARCHAR |
| `state` | VARCHAR |
| `zip_label` | VARCHAR |
| `latitude` | DOUBLE |
| `longitude` | DOUBLE |
| `distance_miles` | DOUBLE |
| `locations_in_reach` | BIGINT |
| `band_order` | INTEGER |
| `band_label` | VARCHAR |
| `segment_name` | VARCHAR |
| `target_market` | HUGEINT |
| `customers` | BIGINT |
| `revenue_12m` | DECIMAL(38,2) |
| `penetration_pct` | DOUBLE |
| `zip_group` | VARCHAR |
| `zip_group_order` | INTEGER |

### `vw_benchmark_level`

The benchmark per segment for the whole client: penetration at each level's percentile over the zip codes in the benchmark.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `level_order` | INTEGER |
| `level` | VARCHAR |
| `percentile` | DOUBLE |
| `percentile_rank` | DOUBLE |
| `penetration_pct` | DOUBLE |

### `vw_penetration_zip_level`

`vw_penetration_zip` plus the highest level each zip code reaches.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `zip_code` | VARCHAR |
| `segment_key` | INTEGER |
| `client_location_key` | INTEGER |
| `client_location` | VARCHAR |
| `city` | VARCHAR |
| `state` | VARCHAR |
| `zip_label` | VARCHAR |
| `latitude` | DOUBLE |
| `longitude` | DOUBLE |
| `distance_miles` | DOUBLE |
| `locations_in_reach` | BIGINT |
| `band_order` | INTEGER |
| `band_label` | VARCHAR |
| `segment_name` | VARCHAR |
| `target_market` | HUGEINT |
| `customers` | BIGINT |
| `revenue_12m` | DECIMAL(38,2) |
| `penetration_pct` | DOUBLE |
| `zip_group` | VARCHAR |
| `zip_group_order` | INTEGER |
| `level_reached` | VARCHAR |

### `vw_penetration_band`

Penetration by distance band (customers ÷ target market over all zip codes in the band) next to the Average benchmark.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location_key` | INTEGER |
| `client_location` | VARCHAR |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `band_order` | INTEGER |
| `band_label` | VARCHAR |
| `zip_codes` | BIGINT |
| `customers` | HUGEINT |
| `target_market` | HUGEINT |
| `penetration_pct` | DOUBLE |
| `average_benchmark_pct` | DOUBLE |

### `vw_potential_zip`

Potential a year per zip code, segment and level: level penetration % × target market × revenue per customer (sum of ARC × CD) − revenue already earned there in the last 12 months, never below 0.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location_key` | INTEGER |
| `client_location` | VARCHAR |
| `zip_code` | VARCHAR |
| `zip_label` | VARCHAR |
| `city` | VARCHAR |
| `state` | VARCHAR |
| `distance_miles` | DOUBLE |
| `band_label` | VARCHAR |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `target_market` | HUGEINT |
| `customers` | BIGINT |
| `penetration_pct` | DOUBLE |
| `zip_group` | VARCHAR |
| `revenue_12m` | DECIMAL(38,2) |
| `level_order` | INTEGER |
| `level` | VARCHAR |
| `level_penetration_pct` | DOUBLE |
| `value_basis` | VARCHAR |
| `revenue_per_customer` | DOUBLE |
| `potential` | DOUBLE |

### `vw_product_potential_zip`

Potential a year per zip code, segment, product category and level: level penetration % × target market × ARC × CD (`revenue_per_unit`, from `gold_fact_arc_cd`) − the product's revenue earned there in the last 12 months, never below 0.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location_key` | INTEGER |
| `client_location` | VARCHAR |
| `zip_code` | VARCHAR |
| `zip_label` | VARCHAR |
| `city` | VARCHAR |
| `state` | VARCHAR |
| `distance_miles` | DOUBLE |
| `band_label` | VARCHAR |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `value_basis` | VARCHAR |
| `unit` | VARCHAR |
| `product_key` | INTEGER |
| `category` | VARCHAR |
| `target_market` | HUGEINT |
| `customers` | BIGINT |
| `penetration_pct` | DOUBLE |
| `zip_group` | VARCHAR |
| `level_order` | INTEGER |
| `level` | VARCHAR |
| `level_penetration_pct` | DOUBLE |
| `arc` | DOUBLE |
| `cd_pct` | DOUBLE |
| `revenue_per_unit` | DOUBLE |
| `customers_at_level` | DOUBLE |
| `revenue_12m` | DECIMAL(38,2) |
| `potential` | DOUBLE |

### `vw_product_potential`

`vw_product_potential_zip` summed per segment, product category and level for the whole client: ARC, CD, customers at the level, revenue today and potential.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `value_basis` | VARCHAR |
| `unit` | VARCHAR |
| `product_key` | INTEGER |
| `category` | VARCHAR |
| `level_order` | INTEGER |
| `level` | VARCHAR |
| `arc` | DOUBLE |
| `cd_pct` | DOUBLE |
| `revenue_per_unit` | DOUBLE |
| `customers_at_level` | DOUBLE |
| `revenue_12m` | DECIMAL(38,2) |
| `potential` | DOUBLE |

### `vw_expansion_city_segment`

Each candidate city at each coverage, segment and level, with the client's benchmark (`vw_benchmark_level`) and revenue per customer (`vw_revenue_per_customer`). Year 1 = level penetration × target market × revenue per customer. `is_today` rows: each client location's own area, at coverages inside its radius.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `city` | VARCHAR |
| `area_order` | INTEGER |
| `chosen` | BOOLEAN |
| `is_today` | BOOLEAN |
| `miles` | DOUBLE |
| `coverage` | VARCHAR |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `value_basis` | VARCHAR |
| `level_order` | INTEGER |
| `level` | VARCHAR |
| `target_market` | HUGEINT |
| `businesses` | HUGEINT |
| `businesses_previous` | HUGEINT |
| `households` | HUGEINT |
| `level_penetration_pct` | DOUBLE |
| `revenue_per_customer` | DOUBLE |
| `customers_needed` | DOUBLE |
| `year1_revenue` | DOUBLE |
| `growth_pct` | DOUBLE |

### `vw_competitor_trend`

Competitors inside the radius, by year.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location` | VARCHAR |
| `year` | INTEGER |
| `year_label` | VARCHAR |
| `competitors` | HUGEINT |
| `is_latest` | BOOLEAN |

### `vw_competitor_change`

Competitors in the latest year, and % change against the previous and the first year.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location` | VARCHAR |
| `competitors_latest` | HUGEINT |
| `competitors_previous` | HUGEINT |
| `competitors_first` | HUGEINT |
| `change_last_year_pct` | DOUBLE |
| `change_since_first_pct` | DOUBLE |

### `vw_competitor_zip`

Competitors per zip code (latest year) with the client's customers there.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location` | VARCHAR |
| `zip_code` | VARCHAR |
| `city` | VARCHAR |
| `state` | VARCHAR |
| `latitude` | DOUBLE |
| `longitude` | DOUBLE |
| `distance_miles` | DOUBLE |
| `competitors` | INTEGER |
| `customers` | HUGEINT |

### `vw_competitor_type`

Competitors in the metro area by type (Economic Census), plus the client as 'You'.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `figure_order` | INTEGER |
| `competitor_type` | VARCHAR |
| `naics` | VARCHAR |
| `is_closest` | BOOLEAN |
| `geography` | VARCHAR |
| `businesses` | INTEGER |
| `sales` | DOUBLE |
| `sales_per_business` | DOUBLE |
| `employees` | INTEGER |

### `vw_industry_standard`

What a business like the client makes a year (food hub survey, SUSB, Economic Census) and the gap a year and over the plan years.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `standard_order` | INTEGER |
| `standard` | VARCHAR |
| `source` | VARCHAR |
| `revenue` | DOUBLE |
| `is_target` | BOOLEAN |
| `your_revenue` | DECIMAL(38,2) |
| `gap_a_year` | DOUBLE |
| `gap_over_years` | DOUBLE |

### `vw_market_share`

The market in dollars a year (B2B: wholesaler sales in the metro area; B2C: households × spending) and the client's share; value of each 0.1%.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `segment_name` | VARCHAR |
| `market_order` | INTEGER |
| `market` | VARCHAR |
| `market_dollars` | DOUBLE |
| `is_main` | BOOLEAN |
| `your_revenue` | DECIMAL(38,2) |
| `share_pct` | DOUBLE |
| `market_dollars_per_your_dollar` | DOUBLE |
| `value_per_tenth_pct` | DOUBLE |

### `vw_share_scenario`

What each share of the main B2B market is worth a year (config `share_scenarios_pct`), with today and the median food hub.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `scenario_order` | INTEGER |
| `scenario` | VARCHAR |
| `share_pct` | DOUBLE |
| `revenue` | DOUBLE |

### `vw_expansion_city`

Each candidate city (and today's area, for comparison) at each coverage and level: target market, growth, customers needed, year 1 and 5-year revenue.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `city` | VARCHAR |
| `area_order` | INTEGER |
| `chosen` | BOOLEAN |
| `is_today` | BOOLEAN |
| `miles` | DOUBLE |
| `coverage` | VARCHAR |
| `level_order` | INTEGER |
| `level` | VARCHAR |
| `businesses` | HUGEINT |
| `households` | HUGEINT |
| `growth_pct` | DOUBLE |
| `b2b_customers_needed` | DOUBLE |
| `b2c_customers_needed` | DOUBLE |
| `year1_b2b` | DOUBLE |
| `year1_b2c` | DOUBLE |
| `full_level_revenue` | DOUBLE |
| `ramp_start_pct` | DOUBLE |
| `year1_revenue` | DOUBLE |
| `five_year_revenue` | DOUBLE |
| `five_year_revenue_full_level` | DOUBLE |
| `is_comparison` | BOOLEAN |
| `is_recommended` | BOOLEAN |

### `vw_expansion_path`

The chosen cities at the recommended coverage and level, year by year: revenue, running total, goal, year the goal is reached.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `city` | VARCHAR |
| `area_order` | INTEGER |
| `plan_year` | INTEGER |
| `year_label` | VARCHAR |
| `ramp_pct` | DOUBLE |
| `revenue` | DOUBLE |
| `year_revenue_all_cities` | DOUBLE |
| `running_total` | DOUBLE |
| `goal_revenue` | DOUBLE |
| `goal_reached_year` | INTEGER |

## Personas and partners (`gold_fcae_foodhub`)

Built with the market tables and views. Ideal-customer rule: client config `personas.ideal_customer`; partner types: `market.partners`; who lives in each zip code: American Community Survey 2023 5-year (`fact_zip_profile`).

### `dim_partner_type`

Partner types from the client config: Strategic partner (same customers, complementary products) or Acquisition partner (a business the client could buy), with official NAICS names.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `partner_type_key` | INTEGER |
| `partner_kind` | VARCHAR |
| `naics` | VARCHAR |
| `official_name` | VARCHAR |

### `fact_partner_count`

Partner candidates per zip code inside each client location's radius (ZIP Code Business Patterns, latest year).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `zip_code` | VARCHAR |
| `partner_type_key` | INTEGER |
| `year` | INTEGER |
| `businesses` | INTEGER |

### `fact_zip_profile`

Who lives in each zip code area in any market area (ACS): median household income, median home value, occupied and owner households, median age, average household size. Census 'not available' codes are NULL.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `zip_code` | VARCHAR |
| `median_age` | DOUBLE |
| `median_household_income` | DOUBLE |
| `occupied_households` | DOUBLE |
| `owner_households` | DOUBLE |
| `avg_household_size` | DOUBLE |
| `median_home_value` | DOUBLE |

### `vw_ideal_customer`

Personas step 1: every customer with revenue (3 years and last 12 months), purchase type, status, latest-year purchase pattern, top product, distance, rank share in the segment by revenue, and `is_ideal` (the config rule).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `customer_id` | VARCHAR |
| `customer_name` | VARCHAR |
| `segment_name` | VARCHAR |
| `customer_type` | VARCHAR |
| `zip_code` | VARCHAR |
| `distance_miles` | DOUBLE |
| `revenue_3y` | DECIMAL(38,2) |
| `revenue_12m` | DECIMAL(38,2) |
| `purchase_type` | VARCHAR |
| `customer_status` | VARCHAR |
| `purchase_pattern` | VARCHAR |
| `top_category` | VARCHAR |
| `revenue_rank_share` | DOUBLE |
| `revenue_rank_pct` | DOUBLE |
| `is_ideal` | BOOLEAN |

### `vw_persona`

Personas: one row per segment. How the ideal customers buy (revenue share, revenue per customer vs all, pattern, top product, busiest month, distance), who they are (their customer types; the ACS profile of their zip codes next to every zip code in the radius), and a one-line description.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `segment_name` | VARCHAR |
| `customers` | BIGINT |
| `ideal_customers` | BIGINT |
| `ideal_revenue_share_pct` | DOUBLE |
| `ideal_revenue_per_customer_12m` | DOUBLE |
| `revenue_per_customer_12m` | DOUBLE |
| `ideal_median_miles` | DOUBLE |
| `median_miles` | DOUBLE |
| `ideal_purchase_pattern` | VARCHAR |
| `ideal_top_category` | VARCHAR |
| `top_category_share_pct` | DOUBLE |
| `busiest_month` | VARCHAR |
| `ideal_customer_types` | VARCHAR |
| `ideal_zip_income` | DOUBLE |
| `area_zip_income` | DOUBLE |
| `ideal_zip_home_value` | DOUBLE |
| `area_zip_home_value` | DOUBLE |
| `ideal_zip_owner_pct` | DOUBLE |
| `area_zip_owner_pct` | DOUBLE |
| `ideal_zip_age` | DOUBLE |
| `area_zip_age` | DOUBLE |
| `ideal_zip_household_size` | DOUBLE |
| `area_zip_household_size` | DOUBLE |
| `persona_text` | VARCHAR |

### `vw_persona_story`

The persona in words: one row per segment and section (In one line, How they buy, Who they are, Where they are, How to find more like them), every sentence built from `vw_persona` and `vw_ideal_customer`. Segment `All` holds the introduction (the ideal-customer rule in words).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `segment_name` | VARCHAR |
| `persona_name` | VARCHAR |
| `section_order` | INTEGER |
| `heading` | VARCHAR |
| `body` | VARCHAR |

### `vw_partner_zip`

Partner candidates per zip code and kind inside the radius, with the zip code's centre, its potential at the top benchmark level, customers and ideal customers there; `priority_rank` puts the most underpenetrated zip codes first.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location_key` | INTEGER |
| `client_location` | VARCHAR |
| `partner_kind` | VARCHAR |
| `zip_code` | VARCHAR |
| `zip_label` | VARCHAR |
| `city` | VARCHAR |
| `state` | VARCHAR |
| `latitude` | DOUBLE |
| `longitude` | DOUBLE |
| `distance_miles` | DOUBLE |
| `businesses` | HUGEINT |
| `types` | VARCHAR |
| `potential_at_top_level` | DOUBLE |
| `top_level` | VARCHAR |
| `customers` | HUGEINT |
| `ideal_customers` | BIGINT |
| `priority_rank` | INTEGER |

### `vw_partner_type`

Partner candidates by type inside the radius: businesses, zip codes, and businesses in the ten highest-priority zip codes.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `partner_kind` | VARCHAR |
| `partner_type_key` | INTEGER |
| `naics` | VARCHAR |
| `official_name` | VARCHAR |
| `businesses` | HUGEINT |
| `zip_codes` | BIGINT |
| `businesses_in_top_10_zips` | HUGEINT |

## Home page story (`gold_fcae_foodhub`)

Built by `sql/gold/story_views.sql` and exported by `make gold` to `website/home_story.json` (with the client name, city and radius). The Home page (`website/story/home.py`) only formats and draws these.

### `vw_home_story`

Every number and word the story shows, one row per fact: `value` for numbers, `text` for words (e.g. city names, the busiest month, the top partner zip codes as `zip city|types`).

| Column | Type |
| --- | --- |
| `fact` | VARCHAR |
| `value` | DOUBLE |
| `text` | VARCHAR |

### `vw_home_story_points`

One row per customer for the story map: zip code centre, the client location, distance, segment and status (Current, New, Previous).

| Column | Type |
| --- | --- |
| `latitude` | DOUBLE |
| `longitude` | DOUBLE |
| `client_latitude` | DOUBLE |
| `client_longitude` | DOUBLE |
| `distance_miles` | DOUBLE |
| `segment_name` | VARCHAR |
| `customer_status` | VARCHAR |


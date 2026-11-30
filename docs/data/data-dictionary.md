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
| `line_id` | INTEGER |
| `invoice_date` | DATE |
| `product_service_category` | VARCHAR |
| `product_service_sub_category` | VARCHAR |
| `revenue` | DECIMAL(12,2) |
| `quantity` | INTEGER |

## `gold_fcae_foodhub.fact_transaction`

One row per invoice line. `amount` = silver `revenue` (net; refunds negative).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `transaction_id` | VARCHAR |
| `invoice_id` | VARCHAR |
| `date_key` | INTEGER |
| `customer_key` | INTEGER |
| `product_key` | INTEGER |
| `client_location_key` | INTEGER |
| `amount` | DECIMAL(12,2) |
| `quantity` | INTEGER |

## `gold_fcae_foodhub.dim_customer`

One row per customer who has a transaction.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `customer_key` | INTEGER |
| `customer_id` | VARCHAR |
| `customer_name` | VARCHAR |
| `segment_key` | INTEGER |
| `location_key` | INTEGER |

## `gold_fcae_foodhub.dim_customer_segment`

b2b / b2c for now.

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `segment_key` | INTEGER |
| `segment_name` | VARCHAR |
| `segment_description` | VARCHAR |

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

The client's HQ, stores and branches (from the client config).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `client_location_key` | INTEGER |
| `location_name` | VARCHAR |
| `location_type` | VARCHAR |
| `location_key` | INTEGER |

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

One row per quality check per silver run: action (reject, warn, fix), rows affected, status.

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

### `vw_current_region_arc_cd`

ARC and CD per product category, last 12 months (ASP when under a year of data).

| Column | Type |
| --- | --- |
| `client_name` | VARCHAR |
| `category` | VARCHAR |
| `category_revenue` | DECIMAL(38,2) |
| `category_customers` | BIGINT |
| `total_customers` | BIGINT |
| `metric_basis` | VARCHAR |
| `arc` | DOUBLE |
| `cd` | DOUBLE |
| `arc_x_cd` | DOUBLE |
| `window_start` | TIMESTAMP |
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
| `year` | BIGINT |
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

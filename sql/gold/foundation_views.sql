-- Data Foundation work summary: what the pipeline did to the client's data, for the website.
-- Reads bronze, silver, gold and the latest silver data quality run (ops.dq_results).
-- Placeholders: {gold}, {ops}, {bronze_table}, {silver_table}

-- Headline numbers, one row per metric (metric_order keeps the page order).
CREATE OR REPLACE VIEW {gold}.vw_data_foundation_summary AS
SELECT 1 AS metric_order, 'lines_received' AS metric, count(*) AS value FROM {bronze_table}
UNION ALL SELECT 2, 'sources', count(DISTINCT _source_system) FROM {bronze_table}
UNION ALL SELECT 3, 'clean_lines', count(*) FROM {silver_table}
UNION ALL SELECT 4, 'customers', count(*) FROM {gold}.dim_customer
UNION ALL SELECT 5, 'mapped_customers', count(DISTINCT customer_id) FROM {silver_table} WHERE latitude IS NOT NULL
UNION ALL SELECT 6, 'street_level_customers', count(DISTINCT customer_id) FROM {silver_table} WHERE geocode_level = 'street'
UNION ALL SELECT 7, 'categories', count(DISTINCT category) FROM {gold}.dim_product_services;

-- The checks of the latest silver run for this client (the run with the newest check time), in run order.
CREATE OR REPLACE VIEW {gold}.vw_data_checks AS
WITH latest AS (
    SELECT arg_max(run_id, checked_at) AS run_id FROM {ops}.dq_results
    WHERE client_name = (SELECT max(client_name) FROM {gold}.dim_customer)
)
SELECT r.check_name, r.action, r.status, r.rows_affected, r.description, r.checked_at
FROM {ops}.dq_results r JOIN latest l USING (run_id)
WHERE r.client_name = (SELECT max(client_name) FROM {gold}.dim_customer)
ORDER BY r.checked_at, r.check_name;

-- The client's data as received, in the website's upload template (one row per invoice line).
-- The website offers it as a sample file to try the instant data check on.
CREATE OR REPLACE VIEW {gold}.vw_sample_upload AS
SELECT
    invoice_id                                              AS invoice_number,
    line_id,
    invoice_date,
    customer_id,
    customer_name,
    CASE _source_system WHEN 'online_orders' THEN 'b2c' ELSE 'b2b' END AS customer_type,
    COALESCE(NULLIF(delivery_street, ''), billing_street)   AS address_1,
    COALESCE(NULLIF(delivery_city, ''), billing_city)       AS city,
    COALESCE(NULLIF(delivery_state, ''), billing_state)     AS state,
    COALESCE(NULLIF(delivery_zip, ''), billing_zip)         AS zipcode,
    product_name                                            AS product_service,
    category                                                AS product_category,
    amount                                                  AS revenue,
    quantity
FROM {bronze_table}
ORDER BY _source_system, _file_row_number;

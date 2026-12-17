-- Gold: star schema built from the silver table.
-- Products are analysed at category level only (no sub-category in gold until confirmed).
-- Placeholders: {silver_table}, {gold}, {client_name}, {region}, {client_locations_values}, {segments_values}
-- dim_customer.segment_key is the customer's latest segment; fact_transaction.segment_key is the segment of each sale.

-- analysis_year: 12-month periods (365 days) ending on the latest transaction date.
-- The latest one is the highest number (Year 3 with 3 years of data) and matches the
-- "last 12 months" window of the Atlas views. month_in_year orders calendar months
-- starting with the month after the latest date's month (Dec..Nov when data ends in November);
-- month_in_year_date puts that month in a fixed reference year (for a shared chart axis).
CREATE OR REPLACE TABLE {gold}.dim_date AS
WITH bounds AS (
    SELECT CAST(min(invoice_date) AS DATE) AS first_date, CAST(max(invoice_date) AS DATE) AS as_of
    FROM {silver_table}
),
days AS (
    SELECT CAST(d AS DATE) AS d
    FROM generate_series(
        (SELECT min(invoice_date) FROM {silver_table})::TIMESTAMP,
        (SELECT max(invoice_date) FROM {silver_table})::TIMESTAMP,
        INTERVAL 1 DAY) AS t(d)
)
SELECT
    '{client_name}'                                   AS client_name,
    CAST(strftime(d, '%Y%m%d') AS INTEGER)            AS date_key,
    d                                                 AS date,
    month(d)                                          AS month,
    quarter(d)                                        AS quarter,
    year(d)                                           AS year,
    dayname(d)                                        AS day_of_week,
    CAST((b.as_of - b.first_date) // 365 - (b.as_of - d) // 365 + 1 AS INTEGER) AS analysis_year,
    'Year ' || CAST((b.as_of - b.first_date) // 365 - (b.as_of - d) // 365 + 1 AS VARCHAR) AS analysis_year_label,
    (b.as_of - d) < 365                               AS is_last_12_months,
    CAST((month(d) - month(b.as_of) + 11) % 12 + 1 AS INTEGER) AS month_in_year,
    strftime(d, '%b')                                 AS month_name,
    -- The same month in one fixed reference year, so every analysis year shares a Dec..Nov axis in charts.
    CAST(make_date(2000, month(b.as_of) % 12 + 1, 1)
         + to_months(CAST((month(d) - month(b.as_of) + 11) % 12 AS INTEGER)) AS DATE) AS month_in_year_date
FROM days CROSS JOIN bounds b
ORDER BY date_key;

-- Segments from the client config (any names, in the configured order), then any segment found in the data
-- that the config does not list (value basis customer; silver warns about it). value_basis = the unit of ARC and CD:
-- customer, transaction or project (docs/build/step-03-segments-arc-penetration.md).
CREATE OR REPLACE TABLE {gold}.dim_customer_segment AS
WITH configured AS (
    SELECT CAST(segment_order AS INTEGER) AS segment_order, segment_name, segment_description, value_basis
    FROM (VALUES {segments_values}) AS s(segment_order, segment_name, segment_description, value_basis)
),
unlisted AS (
    SELECT DISTINCT customer_segment AS segment_name FROM {silver_table}
    WHERE customer_segment NOT IN (SELECT segment_name FROM configured)
)
SELECT
    '{client_name}'                                   AS client_name,
    CAST(segment_order AS INTEGER)                    AS segment_key,
    segment_name, segment_description, value_basis
FROM configured
UNION ALL
SELECT '{client_name}', CAST((SELECT count(*) FROM configured) + ROW_NUMBER() OVER (ORDER BY segment_name) AS INTEGER),
       segment_name, upper(segment_name), 'customer'
FROM unlisted
ORDER BY segment_key;

-- The client's own locations (from the client config).
CREATE OR REPLACE TEMP TABLE client_location_config AS
SELECT * FROM (VALUES {client_locations_values})
    AS c(location_name, location_type, address, zip_code, city, state, radius_miles);

-- Customer and client addresses share one location dimension.
CREATE OR REPLACE TABLE {gold}.dim_location AS
WITH addresses AS (
    SELECT DISTINCT analytic_address AS address, zipcode AS zip_code, city, state,
           latitude, longitude, geocode_level
    FROM {silver_table}
    UNION
    SELECT DISTINCT c.address, c.zip_code, c.city, c.state, s.client_latitude, s.client_longitude,
           CASE WHEN s.client_latitude IS NOT NULL THEN 'zip' ELSE 'none' END
    FROM client_location_config AS c
    LEFT JOIN (SELECT DISTINCT client_address, client_latitude, client_longitude FROM {silver_table}) AS s
           ON s.client_address = c.address
)
SELECT
    '{client_name}'                                   AS client_name,
    CAST(ROW_NUMBER() OVER (ORDER BY address) AS INTEGER) AS location_key,
    address, zip_code, city, state,
    '{region}'                                        AS region,
    latitude, longitude, geocode_level
FROM addresses
ORDER BY location_key;

CREATE OR REPLACE TABLE {gold}.dim_client_location AS
SELECT
    '{client_name}'                                   AS client_name,
    CAST(ROW_NUMBER() OVER (ORDER BY c.location_name) AS INTEGER) AS client_location_key,
    c.location_name,
    c.location_type,
    l.location_key,
    CAST(c.radius_miles AS DOUBLE)                    AS radius_miles  -- confirmed operating radius (radius file); NULL = not yet
FROM client_location_config AS c
JOIN {gold}.dim_location AS l ON l.address = c.address
ORDER BY client_location_key;

CREATE OR REPLACE TABLE {gold}.dim_customer AS
WITH latest AS (
    SELECT customer_id,
           arg_max(customer_name, invoice_date)    AS customer_name,
           arg_max(customer_segment, invoice_date) AS customer_segment,
           arg_max(customer_type, invoice_date)    AS customer_type,
           arg_max(analytic_address, invoice_date) AS address
    FROM {silver_table}
    GROUP BY customer_id
)
SELECT
    '{client_name}'                                   AS client_name,
    CAST(ROW_NUMBER() OVER (ORDER BY c.customer_id) AS INTEGER) AS customer_key,
    c.customer_id,
    c.customer_name,
    s.segment_key,
    -- the client's own customer type (Grocer, Restaurant...), title case; NULL when the client has none
    array_to_string(list_transform(string_split(c.customer_type, ' '), lambda w: upper(w[1]) || w[2:]), ' ')
                                                      AS customer_type,
    l.location_key
FROM latest AS c
JOIN {gold}.dim_customer_segment AS s ON s.segment_name = c.customer_segment
JOIN {gold}.dim_location AS l ON l.address = c.address
ORDER BY customer_key;

CREATE OR REPLACE TABLE {gold}.dim_product_services AS
SELECT
    '{client_name}'                                   AS client_name,
    CAST(ROW_NUMBER() OVER (ORDER BY product_service_category) AS INTEGER) AS product_key,
    product_service_category                          AS category
FROM (SELECT DISTINCT product_service_category FROM {silver_table}) AS p
ORDER BY product_key;

CREATE OR REPLACE TABLE {gold}.fact_transaction AS
SELECT
    '{client_name}'                                   AS client_name,
    t.invoice_number || '-' || CAST(t.line_id AS VARCHAR) AS transaction_id,
    t.invoice_number                                  AS invoice_id,
    CAST(strftime(t.invoice_date, '%Y%m%d') AS INTEGER) AS date_key,
    c.customer_key,
    p.product_key,
    cl.client_location_key,
    s.segment_key,                                    -- the segment of this sale (a customer can buy in several)
    t.project_id,                                     -- degenerate: groups instalment invoices into a project
    t.revenue                                         AS amount,
    t.quantity
FROM {silver_table} AS t
JOIN {gold}.dim_customer AS c ON c.customer_id = t.customer_id
JOIN {gold}.dim_customer_segment AS s ON s.segment_name = t.customer_segment
JOIN {gold}.dim_product_services AS p ON p.category = t.product_service_category
JOIN {gold}.dim_client_location AS cl ON cl.location_name = t.client_location
ORDER BY date_key, transaction_id;

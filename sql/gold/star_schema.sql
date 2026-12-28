-- Gold star schema: one fact table (a row per invoice line) and its dimensions, from the silver table.
-- Products are categories; sub-category stays out of gold until it is confirmed. Keys are numbered in the order of
-- the natural key, so the same data always gives the same keys.
-- Placeholders: {silver_table}, {gold}, {client_name}, {region}, {client_locations_values}, {segments_values}
-- dim_customer.segment_key is the customer's latest segment; fact_transaction.segment_key is the segment of each sale.

-- One row per day from the first sale to the last. Reports use analysis years: periods of 365 days counted back from
-- the last sale, the latest having the highest number (Year 3 with three years of data) and is_last_12_months.
-- month_in_year puts the months in the order of an analysis year (Dec to Nov when the data ends in November), and
-- month_in_year_date gives each a date in one fixed year, so charts can lay the years over each other.
CREATE OR REPLACE TABLE {gold}.dim_date AS
WITH span AS (
    SELECT min(invoice_date) AS first_day, max(invoice_date) AS last_day FROM {silver_table}
),
calendar AS (
    SELECT CAST(unnest(generate_series(first_day, last_day, INTERVAL 1 DAY)) AS DATE) AS day, first_day, last_day
    FROM span
),
placed AS (
    SELECT day,
           CAST((last_day - first_day) // 365 - (last_day - day) // 365 + 1 AS INTEGER) AS analysis_year,
           last_day - day < 365                                                         AS is_last_12_months,
           CAST((month(day) - month(last_day) + 11) % 12 AS INTEGER)                    AS months_in,
           make_date(2000, month(last_day) % 12 + 1, 1)                                 AS axis_start
    FROM calendar
)
SELECT '{client_name}' AS client_name,
       CAST(strftime(day, '%Y%m%d') AS INTEGER) AS date_key, day AS date,
       month(day) AS month, quarter(day) AS quarter, year(day) AS year, dayname(day) AS day_of_week,
       analysis_year, format('Year {{}}', analysis_year) AS analysis_year_label, is_last_12_months,
       months_in + 1 AS month_in_year, strftime(day, '%b') AS month_name,
       CAST(axis_start + to_months(months_in) AS DATE) AS month_in_year_date
FROM placed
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

-- The client's own places, from the client config. radius_miles is the operating radius the analyst confirmed in the
-- radius file, NULL until then.
CREATE OR REPLACE TEMP TABLE own_places AS
SELECT p.*, s.client_latitude AS latitude, s.client_longitude AS longitude
FROM (VALUES {client_locations_values})
     AS p(location_name, location_type, address, zip_code, city, state, radius_miles)
LEFT JOIN (SELECT DISTINCT client_address, client_latitude, client_longitude FROM {silver_table}) AS s
       ON s.client_address = p.address;

-- Every address, the customers' and the client's own.
CREATE OR REPLACE TABLE {gold}.dim_location AS
WITH places AS (
    SELECT analytic_address AS address, zipcode AS zip_code, city, state, latitude, longitude, geocode_level
    FROM {silver_table}
    UNION
    SELECT address, zip_code, city, state, latitude, longitude, if(latitude IS NULL, 'none', 'zip') FROM own_places
)
SELECT '{client_name}' AS client_name, CAST(row_number() OVER by_address AS INTEGER) AS location_key,
       address, zip_code, city, state, '{region}' AS region, latitude, longitude, geocode_level
FROM places
WINDOW by_address AS (ORDER BY address)
ORDER BY location_key;

CREATE OR REPLACE TABLE {gold}.dim_client_location AS
SELECT '{client_name}' AS client_name, CAST(row_number() OVER by_name AS INTEGER) AS client_location_key,
       o.location_name, o.location_type, l.location_key, CAST(o.radius_miles AS DOUBLE) AS radius_miles
FROM own_places AS o JOIN {gold}.dim_location AS l USING (address)
WINDOW by_name AS (ORDER BY o.location_name)
ORDER BY client_location_key;

-- A customer as they were on their latest purchase. customer_type is the client's own (Grocer, Food Bank...), with
-- capitals; NULL when the client has none.
CREATE OR REPLACE TABLE {gold}.dim_customer AS
WITH latest AS (
    SELECT DISTINCT ON (customer_id) customer_id, customer_name, customer_segment, customer_type, analytic_address
    FROM {silver_table}
    ORDER BY customer_id, invoice_date DESC, invoice_number DESC, line_id DESC
)
SELECT '{client_name}' AS client_name, CAST(row_number() OVER by_id AS INTEGER) AS customer_key,
       c.customer_id, c.customer_name, s.segment_key,
       list_aggregate([upper(word[1]) || word[2:] FOR word IN string_split(c.customer_type, ' ')], 'string_agg', ' ')
           AS customer_type,
       l.location_key
FROM latest AS c
JOIN {gold}.dim_customer_segment AS s ON s.segment_name = c.customer_segment
JOIN {gold}.dim_location AS l ON l.address = c.analytic_address
WINDOW by_id AS (ORDER BY c.customer_id)
ORDER BY customer_key;

CREATE OR REPLACE TABLE {gold}.dim_product_services AS
SELECT '{client_name}' AS client_name, CAST(row_number() OVER by_category AS INTEGER) AS product_key,
       product_service_category AS category
FROM {silver_table}
GROUP BY product_service_category
WINDOW by_category AS (ORDER BY product_service_category)
ORDER BY product_key;

-- One row per invoice line. A customer can buy in several segments, so the segment is that of the sale. project_id
-- groups the instalment invoices of one project.
CREATE OR REPLACE TABLE {gold}.fact_transaction AS
SELECT '{client_name}' AS client_name,
       concat(sale.invoice_number, '-', sale.line_id) AS transaction_id, sale.invoice_number AS invoice_id,
       d.date_key, c.customer_key, p.product_key, place.client_location_key, s.segment_key, sale.project_id,
       sale.revenue AS amount, sale.quantity
FROM {silver_table} AS sale
JOIN {gold}.dim_date AS d ON d.date = sale.invoice_date
JOIN {gold}.dim_customer AS c USING (customer_id)
JOIN {gold}.dim_customer_segment AS s ON s.segment_name = sale.customer_segment
JOIN {gold}.dim_product_services AS p ON p.category = sale.product_service_category
JOIN {gold}.dim_client_location AS place ON place.location_name = sale.client_location
ORDER BY d.date_key, transaction_id;

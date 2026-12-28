-- Customer Atlas views, built on the gold star schema. Products at category level only.
-- Per-customer views show the customer's latest segment (dim_customer); revenue split by segment uses the
-- segment of each sale (fact_transaction.segment_key).
-- "As of" date = the latest transaction date in the data. Buyers = customers with a positive line.
-- Placeholders: {gold}, {frequent_months}

-- ARC and CD: the one source, a gold fact table (docs/build/step-03-segments-arc-penetration.md).
-- Grain: one row per segment (of the sale)
-- and product category, for the whole client (all locations together), last 12 months (dim_date.is_last_12_months).
-- The unit follows the segment's value_basis: customer = the customer, transaction = the invoice, project = the
-- project (a line without a project ID counts its invoice). Units count positive lines only.
--   arc = product revenue / units with the product; cd_pct = units with the product / all units in the segment x 100
--   (customer, transaction or project distribution); revenue_per_unit = arc x cd_pct / 100 = revenue / all units.
-- One row per real segment only (every segment_key is in dim_customer_segment). The whole-client figure is an
-- aggregation, not a segment: it is worked out from the sales lines in vw_current_region_arc_cd, never stored here.
-- How much history the data covers is reported by vw_data_coverage, never changed here.
DROP VIEW IF EXISTS {gold}.vw_arc_cd;  -- the earlier view, now the table below
CREATE OR REPLACE TABLE {gold}.gold_fact_arc_cd AS
WITH lines AS (
    SELECT f.client_name, s.segment_key, s.segment_name, s.segment_description, s.value_basis, p.product_key,
           p.category, f.amount,
           CASE s.value_basis WHEN 'customer' THEN CAST(f.customer_key AS VARCHAR)
                              WHEN 'transaction' THEN f.invoice_id
                              ELSE coalesce(f.project_id, f.invoice_id) END AS unit_id
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_customer_segment s ON s.segment_key = f.segment_key
    JOIN {gold}.dim_product_services p USING (product_key)
    WHERE d.is_last_12_months
),
totals AS (
    SELECT segment_key, count(DISTINCT unit_id) FILTER (WHERE amount > 0) AS units_total
    FROM lines GROUP BY segment_key
),
products AS (
    SELECT client_name, segment_key, segment_name, segment_description, value_basis, product_key, category,
           sum(amount) AS revenue, count(DISTINCT unit_id) FILTER (WHERE amount > 0) AS units
    FROM lines
    GROUP BY client_name, segment_key, segment_name, segment_description, value_basis, product_key, category
),
window_dates AS (
    SELECT min(date) AS window_start, max(date) AS window_end FROM {gold}.dim_date WHERE is_last_12_months
)
SELECT p.client_name, p.segment_key, p.segment_name, p.segment_description, p.value_basis,
       CASE p.value_basis WHEN 'customer' THEN 'customer' WHEN 'transaction' THEN 'transaction'
                          ELSE 'project' END AS unit,
       p.product_key, p.category, p.revenue, p.units, t.units_total,
       p.revenue / nullif(p.units, 0)               AS arc,
       100.0 * p.units / nullif(t.units_total, 0)   AS cd_pct,
       p.revenue / nullif(t.units_total, 0)         AS revenue_per_unit,
       w.window_start, w.window_end
FROM products p JOIN totals t USING (segment_key) CROSS JOIN window_dates w
ORDER BY p.segment_key, p.category;

-- ARC and CD per product category for the whole client, all segments together (customer basis), last 12 months:
-- the Customer Atlas product view. An aggregation over the segments, worked out from the sales lines: ARC and CD
-- are ratios, so it can't be summed from gold_fact_arc_cd (a customer buying in two segments counts once here,
-- once in each segment there). Same rules as gold_fact_arc_cd: positive lines count, last 12 months.
CREATE OR REPLACE VIEW {gold}.vw_current_region_arc_cd AS
WITH lines AS (
    SELECT f.client_name, p.product_key, p.category, f.customer_key, f.amount
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_product_services p USING (product_key)
    WHERE d.is_last_12_months
),
total AS (SELECT count(DISTINCT customer_key) FILTER (WHERE amount > 0) AS customers FROM lines),
products AS (
    SELECT client_name, product_key, category, sum(amount) AS revenue,
           count(DISTINCT customer_key) FILTER (WHERE amount > 0) AS customers
    FROM lines GROUP BY client_name, product_key, category
),
window_dates AS (
    SELECT min(date) AS window_start, max(date) AS window_end FROM {gold}.dim_date WHERE is_last_12_months
)
SELECT p.client_name, p.product_key, p.category,
       p.revenue                                               AS category_revenue,
       p.customers                                             AS category_customers,
       t.customers                                             AS total_customers,
       round(p.revenue / nullif(p.customers, 0), 2)            AS arc,
       round(100.0 * p.customers / nullif(t.customers, 0), 2)  AS cd,
       round(p.revenue / nullif(t.customers, 0), 2)            AS arc_x_cd,
       w.window_start, w.window_end
FROM products p CROSS JOIN total t CROSS JOIN window_dates w
ORDER BY arc_x_cd DESC;

-- Who still buys, and who came back: one row per customer who bought in the last 3 years.
--   purchase_type:   Repeat = bought on two or more days (several invoices on one day are one purchase), else One-time.
--   customer_status: New = first bought in the last 12 months; Current = bought before that and since; Previous = has
--                    not bought in the last 12 months.
CREATE OR REPLACE VIEW {gold}.vw_customer_new_vs_repeat AS
WITH visits AS (   -- a customer's day of trading: net revenue, and whether anything was bought (not only returned)
    SELECT f.customer_key, d.date, sum(f.amount) AS revenue, bool_or(f.amount > 0) AS bought,
           max(d.date) OVER () AS last_day
    FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
    GROUP BY f.customer_key, d.date
),
history AS (
    SELECT customer_key, count(*) FILTER (WHERE bought) AS purchase_dates,
           min(date) FILTER (WHERE bought) AS first_purchase, max(date) FILTER (WHERE bought) AS last_purchase,
           CAST(sum(revenue) AS DECIMAL(38, 2)) AS revenue, any_value(last_day) - INTERVAL 12 MONTH AS year_ago
    FROM visits
    WHERE date > last_day - INTERVAL 3 YEAR
    GROUP BY customer_key
    HAVING bool_or(bought)
)
SELECT c.client_name, c.customer_id, c.customer_name, s.segment_name,
       h.purchase_dates, h.first_purchase, h.last_purchase, h.revenue,
       if(h.purchase_dates = 1, 'One-time', 'Repeat') AS purchase_type,
       CASE WHEN h.last_purchase <= h.year_ago THEN 'Previous'
            WHEN h.first_purchase <= h.year_ago THEN 'Current'
            ELSE 'New' END AS customer_status
FROM history h
JOIN {gold}.dim_customer c USING (customer_key)
JOIN {gold}.dim_customer_segment s USING (segment_key)
ORDER BY c.customer_id;

-- The rhythm of buying: one row per customer and analysis year in which they bought.
--   purchase_pattern: One-time = one day; Burst = several days in one month; Frequent = {frequent_months} or more
--   different months; Occasional = in between.
-- client_location is where the customer spent most that year.
CREATE OR REPLACE VIEW {gold}.vw_customer_purchase_frequency AS
WITH spending AS (
    SELECT f.customer_key, d.analysis_year, d.analysis_year_label, f.client_location_key, d.date, sum(f.amount) AS spent
    FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
    WHERE f.amount > 0
    GROUP BY ALL
),
rhythm AS (
    SELECT customer_key, analysis_year, analysis_year_label,
           count(DISTINCT date) AS purchase_dates, count(DISTINCT date_trunc('month', date)) AS active_months,
           min(date) AS first_purchase, max(date) AS last_purchase
    FROM spending
    GROUP BY customer_key, analysis_year, analysis_year_label
),
usual_place AS (
    SELECT customer_key, analysis_year, client_location_key
    FROM spending
    GROUP BY customer_key, analysis_year, client_location_key
    QUALIFY row_number() OVER (PARTITION BY customer_key, analysis_year
                               ORDER BY sum(spent) DESC, client_location_key) = 1
)
SELECT c.client_name, c.customer_id, c.customer_name, s.segment_name, place.location_name AS client_location,
       r.analysis_year, r.analysis_year_label, r.purchase_dates, r.active_months,
       round((r.last_purchase - r.first_purchase) / nullif(r.purchase_dates - 1, 0), 1) AS avg_days_between,
       r.first_purchase, r.last_purchase,
       CASE WHEN r.active_months >= {frequent_months} THEN 'Frequent'
            WHEN r.active_months > 1 THEN 'Occasional'
            WHEN r.purchase_dates > 1 THEN 'Burst'
            ELSE 'One-time' END AS purchase_pattern
FROM rhythm r
JOIN usual_place u USING (customer_key, analysis_year)
JOIN {gold}.dim_client_location place USING (client_location_key)
JOIN {gold}.dim_customer c USING (customer_key)
JOIN {gold}.dim_customer_segment s USING (segment_key)
ORDER BY c.customer_id, r.analysis_year;

-- New vs repeat revenue per analysis year.
-- New = the customer's first purchase (positive line) falls in that year; Repeat = they bought in an
-- earlier year. One row per customer, year and client location; revenue is net (refunds negative).
CREATE OR REPLACE VIEW {gold}.vw_customer_year_revenue AS
WITH lines AS (
    SELECT f.customer_key, f.client_location_key, f.amount, d.analysis_year, d.analysis_year_label
    FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
),
first_year AS (
    SELECT customer_key, min(analysis_year) FILTER (WHERE amount > 0) AS first_year
    FROM lines GROUP BY customer_key
)
SELECT
    c.client_name, c.customer_id, c.customer_name, s.segment_name, cl.location_name AS client_location,
    l.analysis_year, max(l.analysis_year_label) AS analysis_year_label,
    CASE WHEN l.analysis_year <= COALESCE(fy.first_year, l.analysis_year) THEN 'New' ELSE 'Repeat' END
        AS customer_type,
    sum(l.amount) AS revenue
FROM lines l
JOIN first_year fy USING (customer_key)
JOIN {gold}.dim_client_location cl USING (client_location_key)
JOIN {gold}.dim_customer c USING (customer_key)
JOIN {gold}.dim_customer_segment s USING (segment_key)
GROUP BY c.client_name, c.customer_id, c.customer_name, s.segment_name, cl.location_name, l.analysis_year,
         fy.first_year
ORDER BY c.customer_id, l.analysis_year;

-- The shape of the year: average revenue and customers per calendar month over the years of data, and seasonal_index
-- (the month against the average month; 1 = average). Per category and segment (of each sale), with 'All' for the
-- totals. A month without sales counts as zero.
CREATE OR REPLACE VIEW {gold}.vw_seasonality AS
WITH months AS (
    SELECT month, count(DISTINCT year) AS years_of_data FROM {gold}.dim_date GROUP BY month
),
sales AS (   -- each sale once for its own category and segment and once for each total it belongs to
    SELECT f.client_name, d.month, d.year, f.customer_key, f.amount,
           unnest([p.category, p.category, 'All', 'All'])           AS category,
           unnest([s.segment_name, 'All', s.segment_name, 'All'])   AS segment_name
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_product_services p USING (product_key)
    JOIN {gold}.dim_customer_segment s ON s.segment_key = f.segment_key
),
averages AS (
    SELECT g.client_name, g.category, g.segment_name, m.month, m.years_of_data,
           coalesce(sum(x.amount), 0) / m.years_of_data AS revenue,
           count(DISTINCT (x.customer_key, x.year)) FILTER (WHERE x.amount > 0) / m.years_of_data AS customers
    FROM (SELECT DISTINCT client_name, category, segment_name FROM sales) AS g
    CROSS JOIN months AS m
    LEFT JOIN sales AS x ON (x.category, x.segment_name, x.month) = (g.category, g.segment_name, m.month)
    GROUP BY g.client_name, g.category, g.segment_name, m.month, m.years_of_data
)
SELECT client_name, category, segment_name, month, years_of_data,
       round(revenue, 2) AS avg_monthly_revenue, round(customers, 1) AS avg_monthly_customers,
       round(revenue / nullif(avg(revenue) OVER (PARTITION BY category, segment_name), 0), 3) AS seasonal_index
FROM averages
ORDER BY category, segment_name, month;

-- Cross-selling (BRD vw_cross_selling): one row per product pair and segment ('All' = every segment), last 3 years.
-- Segment = the segment of each sale, so a customer buying in two segments counts in both.
-- Customers buying A, how many also buy B, the attach rate, and customers who buy A but not B.
-- No target or revenue figure is attached. Product = category (gold works on category only).
CREATE OR REPLACE VIEW {gold}.vw_cross_selling AS
WITH bounds AS (
    SELECT max(d.date) AS as_of FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
),
bought AS (
    SELECT DISTINCT s.segment_name, f.customer_key, p.category
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_product_services p USING (product_key)
    JOIN {gold}.dim_customer_segment s ON s.segment_key = f.segment_key
    CROSS JOIN bounds b
    WHERE f.amount > 0 AND d.date > b.as_of - INTERVAL 3 YEAR
),
per_segment AS (
    SELECT segment_name, customer_key, category FROM bought
    UNION ALL
    SELECT DISTINCT 'All', customer_key, category FROM bought
),
buyers AS (
    SELECT segment_name, category, count(*) AS customers FROM per_segment GROUP BY ALL
),
together AS (
    SELECT a.segment_name, a.category AS product_a, b.category AS product_b, count(*) AS customers_both
    FROM per_segment a
    JOIN per_segment b ON b.segment_name = a.segment_name AND b.customer_key = a.customer_key
                      AND b.category <> a.category
    GROUP BY ALL
)
SELECT (SELECT any_value(client_name) FROM {gold}.dim_customer) AS client_name,
       ba.segment_name, ba.category AS product_a, bb.category AS product_b,
       ba.customers AS customers_a, bb.customers AS customers_b,
       coalesce(t.customers_both, 0) AS customers_both,
       round(100.0 * coalesce(t.customers_both, 0) / ba.customers, 1) AS attach_rate_pct,
       ba.customers - coalesce(t.customers_both, 0) AS customers_a_not_b
FROM buyers ba
JOIN buyers bb ON bb.segment_name = ba.segment_name AND bb.category <> ba.category
LEFT JOIN together t ON t.segment_name = ba.segment_name AND t.product_a = ba.category AND t.product_b = bb.category
ORDER BY ba.segment_name, product_a, product_b;

-- The customer list behind cross-selling: each customer and a product they do not buy yet, next to one they
-- do (the product most often bought together with it). referral_tag from customer_status (BRD).
CREATE OR REPLACE VIEW {gold}.vw_cross_selling_customer AS
WITH bounds AS (
    SELECT max(d.date) AS as_of FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
),
bought AS (
    SELECT DISTINCT f.customer_key, p.category
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_product_services p USING (product_key)
    CROSS JOIN bounds b
    WHERE f.amount > 0 AND d.date > b.as_of - INTERVAL 3 YEAR
),
offers AS (
    -- for each customer and product they do not buy: the product they buy that leads to it most often
    SELECT b.customer_key, x.product_b AS product_to_offer,
           arg_max(x.product_a, x.attach_rate_pct) AS because_they_buy,
           max(x.attach_rate_pct) AS attach_rate_pct
    FROM bought b
    JOIN {gold}.dim_customer c USING (customer_key)
    JOIN {gold}.dim_customer_segment s USING (segment_key)
    JOIN {gold}.vw_cross_selling x ON x.segment_name = s.segment_name AND x.product_a = b.category
    WHERE NOT EXISTS (SELECT 1 FROM bought o WHERE o.customer_key = b.customer_key AND o.category = x.product_b)
    GROUP BY b.customer_key, x.product_b
)
SELECT c.client_name, c.customer_id, c.customer_name, s.segment_name, c.customer_type, n.customer_status,
       CASE WHEN n.customer_status = 'Previous' THEN 'Referral previous customer'
            ELSE 'Referral current customer' END AS referral_tag,
       CASE WHEN n.customer_status = 'Previous' THEN 'No purchase in 12 months'
            ELSE 'Bought in the last 12 months' END AS last_12_months,
       o.product_to_offer, o.because_they_buy, o.attach_rate_pct
FROM offers o
JOIN {gold}.dim_customer c USING (customer_key)
JOIN {gold}.dim_customer_segment s USING (segment_key)
JOIN {gold}.vw_customer_new_vs_repeat n ON n.customer_id = c.customer_id
ORDER BY c.customer_id, o.attach_rate_pct DESC;

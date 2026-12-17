-- Customer Atlas views, built on the gold star schema. Products at category level only.
-- Per-customer views show the customer's latest segment (dim_customer); revenue split by segment uses the
-- segment of each sale (fact_transaction.segment_key).
-- "As of" date = the latest transaction date in the data. Buyers = customers with a positive line.
-- Placeholders: {gold}, {frequent_months}

-- ARC and CD: the one source (docs/build/step-03-segments-arc-penetration.md). One row per segment (of the sale)
-- and product category, for the whole client (all locations together), last 12 months (dim_date.is_last_12_months).
-- The unit follows the segment's value_basis: customer = the customer, transaction = the invoice, project = the
-- project (a line without a project ID counts its invoice). Units count positive lines only.
--   arc = product revenue / units with the product; cd_pct = units with the product / all units in the segment x 100
--   (customer, transaction or project distribution); revenue_per_unit = arc x cd_pct / 100 = revenue / all units.
-- segment_key 0 'All segments' = every sale on the customer basis: the client-wide product view of the Atlas.
-- How much history the data covers is reported by vw_data_coverage, never changed here.
CREATE OR REPLACE VIEW {gold}.vw_arc_cd AS
WITH lines AS (
    SELECT f.client_name, s.segment_key, s.segment_name, s.segment_description, s.value_basis, p.category,
           f.amount,
           CASE s.value_basis WHEN 'customer' THEN CAST(f.customer_key AS VARCHAR)
                              WHEN 'transaction' THEN f.invoice_id
                              ELSE coalesce(f.project_id, f.invoice_id) END AS unit_id
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_customer_segment s ON s.segment_key = f.segment_key
    JOIN {gold}.dim_product_services p USING (product_key)
    WHERE d.is_last_12_months
    UNION ALL
    SELECT f.client_name, 0, 'All segments', 'All segments', 'customer', p.category, f.amount,
           CAST(f.customer_key AS VARCHAR)
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_product_services p USING (product_key)
    WHERE d.is_last_12_months
),
totals AS (
    SELECT segment_key, count(DISTINCT unit_id) FILTER (WHERE amount > 0) AS units_total
    FROM lines GROUP BY segment_key
),
products AS (
    SELECT client_name, segment_key, segment_name, segment_description, value_basis, category,
           sum(amount) AS revenue, count(DISTINCT unit_id) FILTER (WHERE amount > 0) AS units
    FROM lines
    GROUP BY client_name, segment_key, segment_name, segment_description, value_basis, category
),
window_dates AS (
    SELECT min(date) AS window_start, max(date) AS window_end FROM {gold}.dim_date WHERE is_last_12_months
)
SELECT p.client_name, p.segment_key, p.segment_name, p.segment_description, p.value_basis,
       CASE p.value_basis WHEN 'customer' THEN 'customer' WHEN 'transaction' THEN 'transaction'
                          ELSE 'project' END AS unit,
       p.category, p.revenue, p.units, t.units_total,
       p.revenue / nullif(p.units, 0)               AS arc,
       100.0 * p.units / nullif(t.units_total, 0)   AS cd_pct,
       p.revenue / nullif(t.units_total, 0)         AS revenue_per_unit,
       w.window_start, w.window_end
FROM products p JOIN totals t USING (segment_key) CROSS JOIN window_dates w;

-- ARC and CD per product category for the whole client and every segment (customer basis), last 12 months:
-- the Customer Atlas product view, read from vw_arc_cd (segment_key 0).
CREATE OR REPLACE VIEW {gold}.vw_current_region_arc_cd AS
SELECT client_name, category,
       revenue                       AS category_revenue,
       units                         AS category_customers,
       units_total                   AS total_customers,
       round(arc, 2)                 AS arc,
       round(cd_pct, 2)              AS cd,
       round(revenue_per_unit, 2)    AS arc_x_cd,
       window_start, window_end
FROM {gold}.vw_arc_cd
WHERE segment_key = 0
ORDER BY arc_x_cd DESC;

-- Purchase type and customer status per customer, last 3 years.
-- Repeat = purchases on 2+ distinct dates (several invoices on one day count once).
-- New = first purchase in the last 12 months; Current = bought in the last 12 months and earlier;
-- Previous = no purchase in the last 12 months.
CREATE OR REPLACE VIEW {gold}.vw_customer_new_vs_repeat AS
WITH bounds AS (
    SELECT max(d.date) AS as_of FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
),
purchases AS (
    SELECT f.customer_key, d.date, f.amount
    FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key) CROSS JOIN bounds b
    WHERE d.date > b.as_of - INTERVAL 3 YEAR
),
per_customer AS (
    SELECT customer_key,
           count(DISTINCT date) FILTER (WHERE amount > 0) AS purchase_dates,
           min(date) FILTER (WHERE amount > 0)            AS first_purchase,
           max(date) FILTER (WHERE amount > 0)            AS last_purchase,
           sum(amount)                                    AS revenue
    FROM purchases GROUP BY customer_key
)
SELECT
    c.client_name, c.customer_id, c.customer_name, s.segment_name,
    p.purchase_dates, p.first_purchase, p.last_purchase, p.revenue,
    CASE WHEN p.purchase_dates >= 2 THEN 'Repeat' ELSE 'One-time' END AS purchase_type,
    CASE WHEN p.first_purchase > b.as_of - INTERVAL 12 MONTH THEN 'New'
         WHEN p.last_purchase  > b.as_of - INTERVAL 12 MONTH THEN 'Current'
         ELSE 'Previous' END                                         AS customer_status
FROM per_customer p
JOIN {gold}.dim_customer c USING (customer_key)
JOIN {gold}.dim_customer_segment s USING (segment_key)
CROSS JOIN bounds b
WHERE p.purchase_dates > 0
ORDER BY c.customer_id;

-- How purchases spread across each analysis year (12 months ending on the latest date), per customer.
-- One-time: 1 date; Burst: 2+ dates in one month; Occasional: 2 months; Frequent: {frequent_months}+ months.
-- client_location = where the customer spent most that year (one row per customer and year).
CREATE OR REPLACE VIEW {gold}.vw_customer_purchase_frequency AS
WITH lines AS (
    SELECT f.customer_key, f.client_location_key, f.amount, d.date, d.analysis_year, d.analysis_year_label,
           date_trunc('month', d.date) AS month_start
    FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
    WHERE f.amount > 0
),
per_year AS (
    SELECT customer_key, analysis_year, max(analysis_year_label) AS analysis_year_label,
           count(DISTINCT date)        AS purchase_dates,
           count(DISTINCT month_start) AS active_months,
           min(date)                   AS first_purchase,
           max(date)                   AS last_purchase
    FROM lines GROUP BY customer_key, analysis_year
),
main_location AS (
    SELECT customer_key, analysis_year, arg_max(client_location_key, revenue) AS client_location_key
    FROM (SELECT customer_key, analysis_year, client_location_key, sum(amount) AS revenue
          FROM lines GROUP BY ALL) AS t
    GROUP BY customer_key, analysis_year
)
SELECT
    c.client_name, c.customer_id, c.customer_name, s.segment_name, cl.location_name AS client_location,
    y.analysis_year, y.analysis_year_label,
    y.purchase_dates, y.active_months,
    CASE WHEN y.purchase_dates > 1
         THEN round((y.last_purchase - y.first_purchase) / (y.purchase_dates - 1), 1) END AS avg_days_between,
    y.first_purchase, y.last_purchase,
    CASE WHEN y.purchase_dates = 1 THEN 'One-time'
         WHEN y.active_months = 1 THEN 'Burst'
         WHEN y.active_months >= {frequent_months} THEN 'Frequent'
         ELSE 'Occasional' END AS purchase_pattern
FROM per_year y
JOIN main_location m USING (customer_key, analysis_year)
JOIN {gold}.dim_client_location cl USING (client_location_key)
JOIN {gold}.dim_customer c USING (customer_key)
JOIN {gold}.dim_customer_segment s USING (segment_key)
ORDER BY c.customer_id, y.analysis_year;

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

-- Revenue and customers by calendar month, averaged across the years of data,
-- with a seasonal index (month average / average month). Split by category and segment (of each sale);
-- 'All' rows give the totals. Months with no sales count as zero.
CREATE OR REPLACE VIEW {gold}.vw_seasonality AS
WITH years_per_month AS (
    SELECT month, count(DISTINCT year) AS years FROM {gold}.dim_date GROUP BY month
),
monthly AS (
    SELECT d.month,
           COALESCE(p.category, 'All')     AS category,
           COALESCE(s.segment_name, 'All') AS segment_name,
           sum(f.amount)                   AS revenue,
           count(DISTINCT CASE WHEN f.amount > 0 THEN f.customer_key || '-' || d.year END) AS customer_years
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_product_services p USING (product_key)
    JOIN {gold}.dim_customer_segment s ON s.segment_key = f.segment_key
    GROUP BY GROUPING SETS ((d.month, p.category, s.segment_name), (d.month, p.category),
                            (d.month, s.segment_name), (d.month))
),
groups AS (SELECT DISTINCT category, segment_name FROM monthly),
grid AS (
    SELECT g.category, g.segment_name, y.month, y.years,
           COALESCE(m.revenue, 0) AS revenue, COALESCE(m.customer_years, 0) AS customer_years
    FROM groups g CROSS JOIN years_per_month y
    LEFT JOIN monthly m ON m.category = g.category AND m.segment_name = g.segment_name AND m.month = y.month
),
averaged AS (
    SELECT *, revenue / years AS avg_revenue, customer_years / years AS avg_customers FROM grid
)
SELECT
    (SELECT max(client_name) FROM {gold}.fact_transaction) AS client_name,
    category, segment_name, month, years AS years_of_data,
    round(avg_revenue, 2)   AS avg_monthly_revenue,
    round(avg_customers, 1) AS avg_monthly_customers,
    round(avg_revenue / NULLIF(avg(avg_revenue) OVER (PARTITION BY category, segment_name), 0), 3)
                            AS seasonal_index
FROM averaged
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

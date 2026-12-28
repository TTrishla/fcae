-- Industry Analysis and Expansion Blueprint views, on the gold market tables (market_tables.sql) and the
-- star schema. Gold computes every number; the semantic model only sums and filters these rows.
-- Client level (docs/build/step-03-segments-arc-penetration.md): the market area = the zip codes inside any client
-- location's operating radius, each zip code once (its nearest location and distance band kept as attributes);
-- one benchmark per segment for the whole client. Customers = buyers (a positive line) in the last {penetration_months}
-- months (0 = all the data; config market.benchmark.penetration_months, default 12, so customers and revenue cover
-- the same year), placed by their own zip code, in the segment of each sale (a customer who buys in two segments counts
-- in both). Customers are counted in the segment's value basis, the same unit as ARC: customer basis = customers,
-- transaction basis = invoices (customers can't be identified, so each sale is one customer), project basis =
-- projects. Revenue = net, last 12 months. Penetration = customers / target market in a zip code, as a percent.
-- ARC and CD: gold_fact_arc_cd. Customers per zip code: gold_fact_zip_penetration.
-- Benchmark (approved 2026-12-12): percentiles of penetration over the zip codes with customers, after
-- excluding unusually high ones (above Q3 + {iqr} x IQR). Zip codes with no customers stay in for potential.
-- Placeholders: {gold}, {zbp_year}, {prev_year}, {first_year}, {iqr}, {levels_values}, {percentiles},
-- {average_level}, {years}, {goal}, {coverage_values}, {rec_miles}, {rec_level}, {cmp_miles}, {cmp_level},
-- {scenario_values}

-- Benchmark levels from the client config: level_order 1 = the highest.
CREATE OR REPLACE VIEW {gold}.vw_benchmark_level_setting AS
SELECT CAST(level_order AS INTEGER) AS level_order, level, CAST(percentile AS DOUBLE) AS percentile
FROM (VALUES {levels_values}) AS l(level_order, level, percentile);

-- Views of the earlier per-location model, replaced by the client-level views below.
DROP VIEW IF EXISTS {gold}.vw_product_value;
DROP VIEW IF EXISTS {gold}.vw_segment_window;
DROP VIEW IF EXISTS {gold}.vw_benchmark_level_scope;
DROP VIEW IF EXISTS {gold}.vw_penetration_zip_scope;
DROP VIEW IF EXISTS {gold}.vw_market_zip_scope;
DROP VIEW IF EXISTS {gold}.vw_market_scope;

-- Revenue and buyers per segment (of each sale), last 12 months, and the value of one new customer in the segment:
-- buyers_12m = units on the segment's value basis (customers, invoices or projects), as in gold_fact_zip_penetration.
-- revenue_per_customer = the sum over products of ARC x CD (gold_fact_arc_cd.revenue_per_unit), on the segment's value basis
-- (one new customer = one customer, one transaction or one project). Potential = level % x target market x this.
CREATE OR REPLACE VIEW {gold}.vw_revenue_per_customer AS
WITH last_12m AS (
    SELECT f.client_name, s.segment_key, s.segment_name, sum(f.amount) AS revenue_12m,
           count(DISTINCT CASE s.value_basis WHEN 'customer' THEN CAST(f.customer_key AS VARCHAR)
                                             WHEN 'transaction' THEN f.invoice_id
                                             ELSE coalesce(f.project_id, f.invoice_id) END)
               FILTER (WHERE f.amount > 0) AS buyers_12m
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_customer_segment s ON s.segment_key = f.segment_key
    WHERE d.is_last_12_months
    GROUP BY ALL
),
value AS (
    SELECT segment_key, any_value(value_basis) AS value_basis, sum(revenue_per_unit) AS revenue_per_customer
    FROM {gold}.gold_fact_arc_cd GROUP BY segment_key
)
SELECT r.client_name, r.segment_key, r.segment_name, v.value_basis, r.revenue_12m, r.buyers_12m, v.revenue_per_customer
FROM last_12m r LEFT JOIN value v USING (segment_key);

-- Zip code penetration, a gold fact table. Grain: one row per zip code of the client's market area and segment:
-- target market, customers (counted in the segment's value basis, see above), revenue (last 12 months). Each zip
-- code once, with its nearest client location, the distance to it and that location's distance band. Segments
-- without a target market get target_market 0.
DROP VIEW IF EXISTS {gold}.vw_market_zip;  -- the earlier view, now the table below
CREATE OR REPLACE TABLE {gold}.gold_fact_zip_penetration AS
WITH area AS (
    SELECT client_name, zip_code, arg_min(client_location_key, distance_miles) AS client_location_key,
           any_value(city) AS city, any_value(state) AS state, any_value(latitude) AS latitude,
           any_value(longitude) AS longitude, min(distance_miles) AS distance_miles,
           count(*) AS locations_in_reach
    FROM {gold}.fact_market_area_zip WHERE area_type = 'Client location'
    GROUP BY client_name, zip_code
),
segments AS (SELECT segment_key, segment_name FROM {gold}.dim_customer_segment),
market AS (
    SELECT t.zip_code, a.segment_key, sum(t.count) AS target_market
    FROM {gold}.fact_target_market_count t JOIN {gold}.dim_target_market_attribute a USING (attribute_key)
    WHERE t.is_current GROUP BY ALL
),
sales AS (
    SELECT l.zip_code, f.segment_key, f.amount, d.is_last_12_months,
           CASE s.value_basis WHEN 'customer' THEN CAST(f.customer_key AS VARCHAR)
                              WHEN 'transaction' THEN f.invoice_id
                              ELSE coalesce(f.project_id, f.invoice_id) END AS unit_id,
           -- 12 months = the same days as revenue (is_last_12_months)
           CASE WHEN {penetration_months} = 0 THEN true
                WHEN {penetration_months} = 12 THEN d.is_last_12_months
                ELSE d.date > (SELECT max(date) FROM {gold}.dim_date) - INTERVAL ({penetration_months}) MONTH END
               AS in_penetration_window
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_customer c USING (customer_key)
    JOIN {gold}.dim_location l ON l.location_key = c.location_key
    JOIN {gold}.dim_customer_segment s ON s.segment_key = f.segment_key
),
buyers AS (
    SELECT zip_code, segment_key, count(DISTINCT unit_id) AS customers FROM sales
    WHERE amount > 0 AND in_penetration_window GROUP BY ALL
),
revenue AS (
    SELECT zip_code, segment_key, sum(amount) AS revenue_12m FROM sales WHERE is_last_12_months GROUP BY ALL
)
SELECT a.client_name, a.zip_code, s.segment_key, a.client_location_key, cl.location_name AS client_location,
       a.city, a.state,
       a.zip_code || ' ' || coalesce(a.city, '') AS zip_label, a.latitude, a.longitude, a.distance_miles,
       a.locations_in_reach, b.band_order, b.band_label, s.segment_name,
       coalesce(m.target_market, 0) AS target_market,
       coalesce(u.customers, 0) AS customers,
       coalesce(r.revenue_12m, 0) AS revenue_12m
FROM area a
JOIN {gold}.dim_client_location cl USING (client_location_key)
CROSS JOIN segments s
LEFT JOIN market m ON m.zip_code = a.zip_code AND m.segment_key = s.segment_key
LEFT JOIN buyers u ON u.zip_code = a.zip_code AND u.segment_key = s.segment_key
LEFT JOIN revenue r ON r.zip_code = a.zip_code AND r.segment_key = s.segment_key
LEFT JOIN {gold}.vw_distance_bands b ON b.client_location_key = a.client_location_key
     AND (a.distance_miles > b.min_miles OR b.band_order = 1)
     AND (b.max_miles IS NULL OR a.distance_miles <= b.max_miles)
ORDER BY s.segment_key, a.zip_code;

-- Penetration per zip code and segment, and how each zip code is used by the benchmark.
CREATE OR REPLACE VIEW {gold}.vw_penetration_zip AS
WITH p AS (
    SELECT *, CASE WHEN target_market > 0 THEN 100.0 * customers / target_market END AS penetration_pct
    FROM {gold}.gold_fact_zip_penetration
),
spread AS (
    SELECT segment_key, quantile_cont(penetration_pct, 0.25) AS q1, quantile_cont(penetration_pct, 0.75) AS q3
    FROM p WHERE customers > 0 AND target_market > 0 GROUP BY ALL
)
SELECT p.*,
       CASE WHEN p.target_market = 0 THEN 'No target market'
            WHEN p.customers = 0 THEN 'Excluded: no customers'
            WHEN p.penetration_pct > s.q3 + {iqr} * (s.q3 - s.q1) THEN 'Excluded: unusually high'
            ELSE 'In the benchmark' END AS zip_group,
       CASE WHEN p.target_market = 0 THEN 4 WHEN p.customers = 0 THEN 3
            WHEN p.penetration_pct > s.q3 + {iqr} * (s.q3 - s.q1) THEN 2 ELSE 1 END AS zip_group_order
FROM p LEFT JOIN spread s USING (segment_key);

-- The benchmark per segment, for the whole client: penetration at each level's percentile, over the zip codes in
-- the benchmark.
CREATE OR REPLACE VIEW {gold}.vw_benchmark_level AS
WITH q AS (
    SELECT client_name, segment_key, segment_name, quantile_cont(penetration_pct, [{percentiles}]) AS cuts
    FROM {gold}.vw_penetration_zip WHERE zip_group = 'In the benchmark' GROUP BY ALL
)
SELECT q.client_name, q.segment_key, q.segment_name, l.level_order, l.level, l.percentile,
       round(100 * l.percentile) AS percentile_rank, q.cuts[l.level_order] AS penetration_pct
FROM q CROSS JOIN {gold}.vw_benchmark_level_setting l;

-- Level each zip code reaches (the highest level at or below its penetration).
CREATE OR REPLACE VIEW {gold}.vw_penetration_zip_level AS
SELECT p.*,
       CASE WHEN p.zip_group <> 'In the benchmark' THEN p.zip_group
            ELSE coalesce((SELECT b.level FROM {gold}.vw_benchmark_level b
                           WHERE b.segment_key = p.segment_key AND p.penetration_pct >= b.penetration_pct
                           ORDER BY b.level_order LIMIT 1),
                          'Below ' || (SELECT max_by(level, level_order) FROM {gold}.vw_benchmark_level_setting)) END
           AS level_reached
FROM {gold}.vw_penetration_zip p;

-- Penetration by distance band (of each zip code's nearest location; customers and market summed) next to the
-- average benchmark.
CREATE OR REPLACE VIEW {gold}.vw_penetration_band AS
SELECT p.client_name, p.client_location_key, p.client_location, p.segment_key, p.segment_name, p.band_order, p.band_label,
       count(*) AS zip_codes, sum(p.customers) AS customers, sum(p.target_market) AS target_market,
       100.0 * sum(p.customers) / nullif(sum(p.target_market), 0) AS penetration_pct,
       any_value(b.penetration_pct) AS average_benchmark_pct
FROM {gold}.vw_penetration_zip p
LEFT JOIN {gold}.vw_benchmark_level b ON b.segment_key = p.segment_key AND b.level = '{average_level}'
WHERE p.band_order IS NOT NULL
GROUP BY ALL;

-- Potential revenue a year per zip code, segment and level: what reaching the level would add.
-- level penetration x target market x revenue per customer (sum of ARC x CD) - revenue already earned there
-- (last 12 months), never below 0.
CREATE OR REPLACE VIEW {gold}.vw_potential_zip AS
SELECT p.client_name, p.client_location_key, p.client_location, p.zip_code, p.zip_label, p.city, p.state,
       p.distance_miles, p.band_label, p.segment_key, p.segment_name, p.target_market, p.customers, p.penetration_pct,
       p.zip_group, p.revenue_12m, b.level_order, b.level, b.penetration_pct AS level_penetration_pct,
       r.value_basis, r.revenue_per_customer,
       greatest(0, b.penetration_pct / 100 * p.target_market * r.revenue_per_customer - p.revenue_12m) AS potential
FROM {gold}.vw_penetration_zip p
JOIN {gold}.vw_benchmark_level b ON b.segment_key = p.segment_key
JOIN {gold}.vw_revenue_per_customer r ON r.segment_key = p.segment_key;

-- Potential per product, zip code, segment and level, a year: level penetration % x target market x ARC x CD
-- (gold_fact_arc_cd) - the product's revenue already earned in that zip code and segment (last 12 months), never below 0.
-- Level % x target market counts customers; the value basis decides what one new customer is worth.
-- Summed over products this can exceed vw_potential_zip: a product already above its level adds 0 instead of
-- offsetting the others.
CREATE OR REPLACE VIEW {gold}.vw_product_potential_zip AS
WITH earned AS (
    SELECT l.zip_code, f.segment_key, f.product_key, sum(f.amount) AS revenue_12m
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_customer c USING (customer_key)
    JOIN {gold}.dim_location l ON l.location_key = c.location_key
    WHERE d.is_last_12_months
    GROUP BY ALL
)
SELECT z.client_name, z.client_location_key, z.client_location, z.zip_code, z.zip_label, z.city, z.state,
       z.distance_miles, z.band_label, z.segment_key, z.segment_name, v.value_basis, v.unit, v.product_key,
       v.category, z.target_market,
       z.customers, z.penetration_pct, z.zip_group, b.level_order, b.level, b.penetration_pct AS level_penetration_pct,
       v.arc, v.cd_pct, v.revenue_per_unit,
       b.penetration_pct / 100 * z.target_market AS customers_at_level,
       coalesce(e.revenue_12m, 0) AS revenue_12m,
       greatest(0, b.penetration_pct / 100 * z.target_market * v.revenue_per_unit - coalesce(e.revenue_12m, 0))
           AS potential
FROM {gold}.vw_penetration_zip z
JOIN {gold}.vw_benchmark_level b ON b.segment_key = z.segment_key
JOIN {gold}.gold_fact_arc_cd v ON v.segment_key = z.segment_key
LEFT JOIN earned e ON e.zip_code = z.zip_code AND e.segment_key = z.segment_key AND e.product_key = v.product_key;

-- Potential per product, segment and level for the whole client: ARC, CD, what the product earns in the market
-- area today (last 12 months) and what each level would add a year.
CREATE OR REPLACE VIEW {gold}.vw_product_potential AS
SELECT client_name, segment_key, segment_name, value_basis, unit, product_key, category, level_order, level,
       any_value(arc) AS arc, any_value(cd_pct) AS cd_pct, any_value(revenue_per_unit) AS revenue_per_unit,
       sum(customers_at_level) AS customers_at_level, sum(revenue_12m) AS revenue_12m, sum(potential) AS potential
FROM {gold}.vw_product_potential_zip
GROUP BY client_name, segment_key, segment_name, value_basis, unit, product_key, category, level_order, level;

-- Competitors within the radius, by year (Grocery and Related Product Merchant Wholesalers).
CREATE OR REPLACE VIEW {gold}.vw_competitor_trend AS
SELECT a.client_name, cl.location_name AS client_location, c.year, CAST(c.year AS VARCHAR) AS year_label,
       sum(c.businesses) AS competitors, c.year = {zbp_year} AS is_latest
FROM {gold}.fact_competitor_count c
JOIN {gold}.fact_market_area_zip a ON a.zip_code = c.zip_code AND a.area_type = 'Client location'
JOIN {gold}.dim_client_location cl USING (client_location_key)
GROUP BY ALL;

-- Change in competitors: latest year against the previous one and the first one.
CREATE OR REPLACE VIEW {gold}.vw_competitor_change AS
SELECT client_name, client_location,
       sum(competitors) FILTER (WHERE year = {zbp_year}) AS competitors_latest,
       sum(competitors) FILTER (WHERE year = {prev_year}) AS competitors_previous,
       sum(competitors) FILTER (WHERE year = {first_year}) AS competitors_first,
       100.0 * sum(competitors) FILTER (WHERE year = {zbp_year})
             / nullif(sum(competitors) FILTER (WHERE year = {prev_year}), 0) - 100 AS change_last_year_pct,
       100.0 * sum(competitors) FILTER (WHERE year = {zbp_year})
             / nullif(sum(competitors) FILTER (WHERE year = {first_year}), 0) - 100 AS change_since_first_pct
FROM {gold}.vw_competitor_trend GROUP BY ALL;

-- Competitors per zip code (latest year), with the client's customers there, for the map.
CREATE OR REPLACE VIEW {gold}.vw_competitor_zip AS
SELECT a.client_name, cl.location_name AS client_location, a.zip_code, a.city, a.state, a.latitude, a.longitude,
       a.distance_miles, c.businesses AS competitors,
       (SELECT sum(m.customers) FROM {gold}.gold_fact_zip_penetration m
        WHERE m.zip_code = a.zip_code) AS customers
FROM {gold}.fact_competitor_count c
JOIN {gold}.fact_market_area_zip a ON a.zip_code = c.zip_code AND a.area_type = 'Client location'
JOIN {gold}.dim_client_location cl USING (client_location_key)
WHERE c.year = {zbp_year};

-- Competitors by type in the metro area (Economic Census 2022), with the client as the last row.
CREATE OR REPLACE VIEW {gold}.vw_competitor_type AS
SELECT client_name, figure_order, label || ' (' || code || ')' AS competitor_type, code AS naics, is_closest,
       geography, businesses, sales, sales / nullif(businesses, 0) AS sales_per_business, employees
FROM {gold}.ref_industry_figure WHERE figure_group = 'Competitors'
UNION ALL
SELECT r.client_name, 99, 'You', NULL, false, NULL, 1, sum(r.revenue_12m), sum(r.revenue_12m), NULL
FROM {gold}.vw_revenue_per_customer r GROUP BY r.client_name;

-- Industry standard: what a business like the client makes a year, and the client's gap to it.
CREATE OR REPLACE VIEW {gold}.vw_industry_standard AS
WITH you AS (SELECT client_name, sum(revenue_12m) AS revenue FROM {gold}.vw_revenue_per_customer GROUP BY ALL),
standards AS (
    SELECT client_name, 10 + figure_order AS standard_order, label AS standard,
           '2025 National Food Hub Survey (MSU)' AS source, sales AS revenue, code = 'median_revenue' AS is_target
    FROM {gold}.ref_industry_figure WHERE figure_group = 'Food hub survey'
    UNION ALL
    SELECT client_name, 20 + figure_order, label, source || ', ' || geography, sales / nullif(businesses, 0), false
    FROM {gold}.ref_industry_figure WHERE figure_group = 'Business size'
    UNION ALL
    SELECT client_name, 30, 'Average produce wholesaler, ' || '{metro_name}', source, sales / nullif(businesses, 0), false
    FROM {gold}.ref_industry_figure WHERE figure_group = 'Competitors' AND is_closest
)
SELECT s.client_name, s.standard_order, s.standard, s.source, s.revenue, s.is_target, y.revenue AS your_revenue,
       greatest(0, s.revenue - y.revenue) AS gap_a_year, {years} * greatest(0, s.revenue - y.revenue) AS gap_over_years
FROM standards s JOIN you y USING (client_name)
UNION ALL
SELECT client_name, 0, 'You (last 12 months)', 'Your own data', revenue, false, revenue, 0, 0 FROM you;

-- Market share: the market in dollars a year against the client's revenue in that segment.
-- B2B: sales of wholesalers in the metro area (Economic Census). B2C: households in the radius x spending.
CREATE OR REPLACE VIEW {gold}.vw_market_share AS
WITH rev AS (SELECT client_name, segment_name, sum(revenue_12m) AS revenue FROM {gold}.vw_revenue_per_customer GROUP BY ALL),
households AS (
    SELECT h.client_name, sum(h.households * s.food_at_home) AS food_at_home,
           sum(h.households * s.fruits_and_vegetables) AS fruits_and_vegetables, sum(h.households) AS households
    FROM {gold}.fact_household_income h
    JOIN {gold}.ref_household_spending s USING (acs_column)
    JOIN (SELECT DISTINCT zip_code FROM {gold}.fact_market_area_zip WHERE area_type = 'Client location') z USING (zip_code)
    GROUP BY ALL
),
markets AS (
    SELECT client_name, 'b2b' AS segment_name, figure_order AS market_order,
           CASE WHEN is_closest THEN 'Fresh produce wholesalers, ' ELSE 'All grocery wholesalers, ' END || '{metro_name}' AS market,
           sales AS market_dollars, is_closest AS is_main
    FROM {gold}.ref_industry_figure
    WHERE figure_group = 'Competitors' AND (is_closest OR code = '{zbp_naics}')
    UNION ALL
    SELECT client_name, 'b2c', 10, 'Fruits and vegetables bought for home', fruits_and_vegetables, true FROM households
    UNION ALL
    SELECT client_name, 'b2c', 11, 'All food bought for home', food_at_home, false FROM households
)
SELECT m.client_name, m.segment_name, m.market_order, m.market, m.market_dollars, m.is_main,
       r.revenue AS your_revenue, 100.0 * r.revenue / nullif(m.market_dollars, 0) AS share_pct,
       m.market_dollars / nullif(r.revenue, 0) AS market_dollars_per_your_dollar,
       m.market_dollars / 1000 AS value_per_tenth_pct
FROM markets m JOIN rev r USING (client_name, segment_name);

-- What each share of the main B2B market (fresh produce wholesale) is worth a year.
CREATE OR REPLACE VIEW {gold}.vw_share_scenario AS
WITH m AS (SELECT * FROM {gold}.vw_market_share WHERE segment_name = 'b2b' AND is_main),
median AS (SELECT revenue FROM {gold}.vw_industry_standard WHERE is_target)
SELECT m.client_name, 1 AS scenario_order, 'You today' AS scenario, m.share_pct, m.your_revenue AS revenue FROM m
UNION ALL
SELECT m.client_name, 1 + s.scenario_order, printf('%g%% of the market', s.pct), s.pct, s.pct / 100 * m.market_dollars
FROM m CROSS JOIN (VALUES {scenario_values}) AS s(scenario_order, pct)
UNION ALL
SELECT m.client_name, 50, 'Median food hub', 100.0 * md.revenue / m.market_dollars, md.revenue FROM m CROSS JOIN median md;

-- Expansion Blueprint: each candidate city at each coverage, level and segment, with the client's benchmark
-- (vw_benchmark_level) and revenue per customer (sum of ARC x CD). Year 1 = level penetration x target market x
-- revenue per customer. Growth a year = the city's change in target businesses (ZIP Code Business Patterns,
-- previous year to latest), for every segment.
-- Rows marked is_today: each client location's own area, at coverages inside its radius, for comparison.
CREATE OR REPLACE VIEW {gold}.vw_expansion_city_segment AS
WITH coverage AS (SELECT CAST(miles AS DOUBLE) AS miles FROM (VALUES {coverage_values}) AS c(miles)),
zips AS (
    SELECT a.area_name AS city, a.area_order, a.chosen, false AS is_today, c.miles, a.zip_code
    FROM {gold}.fact_market_area_zip a JOIN coverage c ON a.distance_miles <= c.miles
    WHERE a.area_type = 'Expansion city'
    UNION ALL
    SELECT cl.location_name || ' (today)', 0, false, true, c.miles, a.zip_code
    FROM {gold}.fact_market_area_zip a
    JOIN {gold}.dim_client_location cl USING (client_location_key)
    JOIN {gold}.vw_operating_radius_setting r USING (client_location_key)
    JOIN coverage c ON a.distance_miles <= c.miles AND c.miles <= r.radius_miles
    WHERE a.area_type = 'Client location'
),
counts AS (
    SELECT z.city, z.area_order, z.chosen, z.is_today, z.miles, ta.segment_key, ta.segment_name,
           sum(t.count) FILTER (WHERE t.is_current) AS target_market,
           sum(t.count) FILTER (WHERE ta.source = 'ZIP Code Business Patterns' AND t.year = {zbp_year}) AS businesses,
           sum(t.count) FILTER (WHERE ta.source = 'ZIP Code Business Patterns' AND t.year = {prev_year})
               AS businesses_previous,
           sum(t.count) FILTER (WHERE ta.source = 'American Community Survey' AND t.is_current) AS households
    FROM zips z
    JOIN {gold}.fact_target_market_count t USING (zip_code)
    JOIN {gold}.dim_target_market_attribute ta USING (attribute_key)
    GROUP BY ALL
),
growth AS (
    SELECT city, miles, sum(businesses) / nullif(sum(businesses_previous), 0) - 1 AS growth_rate
    FROM counts GROUP BY ALL
),
levels AS (SELECT segment_key, level_order, level, penetration_pct FROM {gold}.vw_benchmark_level),
rpc AS (SELECT segment_key, value_basis, revenue_per_customer FROM {gold}.vw_revenue_per_customer)
SELECT (SELECT any_value(client_name) FROM {gold}.dim_client_location) AS client_name,
       c.city, c.area_order, coalesce(c.chosen, false) AS chosen, c.is_today, c.miles,
       CAST(c.miles AS INTEGER) || ' miles' AS coverage, c.segment_key, c.segment_name, r.value_basis, l.level_order, l.level,
       coalesce(c.target_market, 0) AS target_market, coalesce(c.businesses, 0) AS businesses,
       coalesce(c.businesses_previous, 0) AS businesses_previous, coalesce(c.households, 0) AS households,
       l.penetration_pct AS level_penetration_pct, r.revenue_per_customer,
       l.penetration_pct / 100 * c.target_market AS customers_needed,
       l.penetration_pct / 100 * c.target_market * r.revenue_per_customer AS year1_revenue,
       100 * g.growth_rate AS growth_pct
FROM counts c
JOIN levels l USING (segment_key)
JOIN rpc r USING (segment_key)
JOIN growth g USING (city, miles);

-- Expansion Blueprint: each candidate city at each coverage and level, all segments together.
-- Full level = the sum over segments of vw_expansion_city_segment (level penetration x target market x revenue per
-- customer), growing each year by the city's industry growth rate (target businesses, previous year to latest).
-- Ramp-up: a new city does not start at the full level. Year 1 starts at the share of the full level the client
-- reaches in its own area today (its revenue, last 12 months, against its own area at the recommended coverage and
-- level) and rises in equal steps to the full level by year {ramp_years}.
-- b2b_ / b2c_ columns are kept for the current reports (NULL when the client has no such segment).
CREATE OR REPLACE VIEW {gold}.vw_expansion_city AS
WITH full_level AS (
    SELECT client_name, city, area_order, chosen, is_today, miles, coverage, level_order, level,
           sum(businesses) AS businesses, sum(households) AS households, any_value(growth_pct) / 100 AS growth_rate,
           sum(customers_needed) FILTER (WHERE segment_name = 'b2b') AS b2b_customers_needed,
           sum(customers_needed) FILTER (WHERE segment_name = 'b2c') AS b2c_customers_needed,
           sum(year1_revenue) FILTER (WHERE segment_name = 'b2b') AS year1_b2b,
           sum(year1_revenue) FILTER (WHERE segment_name = 'b2c') AS year1_b2c,
           sum(year1_revenue) AS full_level_revenue
    FROM {gold}.vw_expansion_city_segment
    GROUP BY client_name, city, area_order, chosen, is_today, miles, coverage, level_order, level
),
ramp AS (
    SELECT coalesce(least(1.0, (SELECT sum(revenue_12m) FROM {gold}.vw_revenue_per_customer)
                    / nullif(sum(full_level_revenue) FILTER (WHERE is_today AND miles = {rec_miles}
                                                             AND level = '{rec_level}'), 0)),
                    1.0 / {ramp_years}) AS start_share
    FROM full_level
),
years AS (
    SELECT CAST(y AS INTEGER) AS plan_year,
           least(1.0, ramp.start_share + (1 - ramp.start_share) * (y - 1) / greatest(1, {ramp_years} - 1)) AS ramp_share
    FROM range(1, {years} + 1) AS r(y) CROSS JOIN ramp
),
yearly AS (
    SELECT f.*, (SELECT start_share FROM ramp) AS ramp_start_share,
           f.full_level_revenue * (SELECT ramp_share FROM years WHERE plan_year = 1) AS year1_ramped,
           (SELECT sum(f.full_level_revenue * power(1 + coalesce(f.growth_rate, 0), y.plan_year - 1) * y.ramp_share)
            FROM years y) AS five_year_ramped
    FROM full_level f
)
SELECT client_name, city, area_order, chosen, is_today, miles, coverage,
       level_order, level, businesses, households, 100 * growth_rate AS growth_pct,
       b2b_customers_needed, b2c_customers_needed, year1_b2b, year1_b2c, full_level_revenue,
       100 * ramp_start_share AS ramp_start_pct, year1_ramped AS year1_revenue, five_year_ramped AS five_year_revenue,
       full_level_revenue * (CASE WHEN coalesce(growth_rate, 0) = 0 THEN {years}
                                  ELSE (power(1 + growth_rate, {years}) - 1) / growth_rate END) AS five_year_revenue_full_level,
       miles = {cmp_miles} AND level = '{cmp_level}' AS is_comparison,
       miles = {rec_miles} AND level = '{rec_level}' AS is_recommended
FROM yearly;

-- Expansion Blueprint: the path to the goal for the chosen cities at the recommended coverage and level,
-- with the same ramp-up as vw_expansion_city (so the years add up to its 5-year total).
CREATE OR REPLACE VIEW {gold}.vw_expansion_path AS
WITH chosen AS (SELECT * FROM {gold}.vw_expansion_city WHERE chosen AND is_recommended),
years AS (
    SELECT DISTINCT CAST(y AS INTEGER) AS plan_year,
           least(1.0, c.ramp_start_pct / 100 + (1 - c.ramp_start_pct / 100) * (y - 1) / greatest(1, {ramp_years} - 1))
               AS ramp_share
    FROM range(1, {years} + 1) AS r(y) CROSS JOIN (SELECT max(ramp_start_pct) AS ramp_start_pct FROM chosen) c
),
rows AS (
    SELECT c.client_name, c.city, c.area_order, y.plan_year, 'Year ' || y.plan_year AS year_label,
           100 * y.ramp_share AS ramp_pct,
           c.full_level_revenue * power(1 + c.growth_pct / 100, y.plan_year - 1) * y.ramp_share AS revenue
    FROM chosen c CROSS JOIN years y
),
path AS (SELECT r.*,
       sum(r.revenue) OVER (PARTITION BY r.plan_year) AS year_revenue_all_cities,
       sum(r.revenue) OVER (ORDER BY r.plan_year RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS running_total,
       CAST({goal} AS DOUBLE) AS goal_revenue
FROM rows r)
SELECT p.*, (SELECT min(p2.plan_year) FROM path p2 WHERE p2.running_total >= p2.goal_revenue) AS goal_reached_year
FROM path p;

-- Personas (BRD: segments and personas), step 1: ideal customers proposed from the data.
-- Ideal = purchase type {ideal_purchase_type} and in the top {ideal_share} of the segment by revenue (last 3 years);
-- the rule is agreed with the client on the strategy approval form (config personas.ideal_customer).
CREATE OR REPLACE VIEW {gold}.vw_ideal_customer AS
WITH bounds AS (
    SELECT max(d.date) AS as_of FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
),
last_12m AS (
    SELECT f.customer_key, sum(f.amount) AS revenue_12m
    FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key) CROSS JOIN bounds b
    WHERE d.date > b.as_of - INTERVAL 12 MONTH GROUP BY 1
),
top_product AS (
    SELECT customer_key, arg_max(category, revenue) AS top_category
    FROM (SELECT f.customer_key, p.category, sum(f.amount) AS revenue
          FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
          JOIN {gold}.dim_product_services p USING (product_key) CROSS JOIN bounds b
          WHERE d.date > b.as_of - INTERVAL 3 YEAR GROUP BY ALL) AS t
    GROUP BY 1
),
latest_pattern AS (
    SELECT customer_id, purchase_pattern FROM {gold}.vw_customer_purchase_frequency
    WHERE analysis_year = (SELECT max(analysis_year) FROM {gold}.vw_customer_purchase_frequency)
),
ranked AS (
    SELECT n.client_name, n.customer_id, n.customer_name, n.segment_name, c.customer_type, l.zip_code,
           cd.distance_miles, n.revenue AS revenue_3y, coalesce(r.revenue_12m, 0) AS revenue_12m, n.purchase_type,
           n.customer_status, coalesce(lp.purchase_pattern, 'No purchase this year') AS purchase_pattern,
           tp.top_category,
           cume_dist() OVER (PARTITION BY n.segment_name ORDER BY n.revenue DESC) AS revenue_rank_share
    FROM {gold}.vw_customer_new_vs_repeat n
    JOIN {gold}.dim_customer c ON c.customer_id = n.customer_id
    JOIN {gold}.dim_location l ON l.location_key = c.location_key
    LEFT JOIN {gold}.vw_customer_distance cd ON cd.customer_id = n.customer_id
    LEFT JOIN last_12m r ON r.customer_key = c.customer_key
    LEFT JOIN top_product tp ON tp.customer_key = c.customer_key
    LEFT JOIN latest_pattern lp ON lp.customer_id = n.customer_id
)
SELECT *, round(revenue_rank_share, 3) AS revenue_rank_pct,
       revenue_rank_share <= {ideal_share} AND purchase_type = '{ideal_purchase_type}' AS is_ideal
FROM ranked
ORDER BY segment_name, revenue_3y DESC;

-- Personas, steps 3 to 5: how the ideal customers buy, who they are (American Community Survey, for the zip
-- codes they live in, next to every zip code in the radius), and a one-line description. One row per segment.
CREATE OR REPLACE VIEW {gold}.vw_persona AS
WITH ic AS (SELECT * FROM {gold}.vw_ideal_customer),
bounds AS (
    SELECT max(d.date) AS as_of FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
),
ideal_lines AS (
    SELECT ic.segment_name, p.category, strftime(d.date, '%B') AS month_name, f.amount
    FROM ic
    JOIN {gold}.dim_customer c ON c.customer_id = ic.customer_id
    JOIN {gold}.fact_transaction f ON f.customer_key = c.customer_key
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_product_services p USING (product_key)
    CROSS JOIN bounds b
    WHERE ic.is_ideal AND d.date > b.as_of - INTERVAL 3 YEAR
),
products AS (
    SELECT segment_name, arg_max(category, revenue) AS top_category,
           max(revenue) / sum(revenue) * 100 AS top_category_share_pct
    FROM (SELECT segment_name, category, sum(amount) AS revenue FROM ideal_lines GROUP BY ALL) AS t GROUP BY 1
),
months AS (
    SELECT segment_name, arg_max(month_name, revenue) AS busiest_month
    FROM (SELECT segment_name, month_name, sum(amount) AS revenue FROM ideal_lines GROUP BY ALL) AS t GROUP BY 1
),
types AS (
    SELECT segment_name, string_agg(customer_type || ' (' || n || ')', ', ' ORDER BY n DESC, customer_type) AS customer_types
    FROM (SELECT segment_name, customer_type, count(*) AS n FROM ic WHERE is_ideal AND customer_type IS NOT NULL
          GROUP BY ALL) AS t GROUP BY 1
),
buying AS (
    SELECT segment_name, count(*) AS customers, count(*) FILTER (WHERE is_ideal) AS ideal_customers,
           100.0 * sum(revenue_3y) FILTER (WHERE is_ideal) / nullif(sum(revenue_3y), 0) AS ideal_revenue_share_pct,
           -- a year's spend per customer who bought in the last 12 months (the same rule as vw_revenue_per_customer)
           sum(revenue_12m) FILTER (WHERE is_ideal) / nullif(count(*) FILTER (WHERE is_ideal AND revenue_12m > 0), 0)
               AS ideal_revenue_per_customer_12m,
           sum(revenue_12m) / nullif(count(*) FILTER (WHERE revenue_12m > 0), 0) AS revenue_per_customer_12m,
           median(distance_miles) FILTER (WHERE is_ideal) AS ideal_median_miles,
           median(distance_miles) AS median_miles,
           mode(purchase_pattern) FILTER (WHERE is_ideal) AS ideal_purchase_pattern
    FROM ic GROUP BY 1
),
who_ideal AS (
    SELECT ic.segment_name, median(z.median_household_income) AS income, median(z.median_home_value) AS home_value,
           100.0 * sum(z.owner_households) / nullif(sum(z.occupied_households), 0) AS owner_pct,
           median(z.median_age) AS age, median(z.avg_household_size) AS household_size
    FROM ic JOIN {gold}.fact_zip_profile z USING (zip_code) WHERE ic.is_ideal GROUP BY 1
),
who_area AS (
    SELECT median(median_household_income) AS income, median(median_home_value) AS home_value,
           100.0 * sum(owner_households) / nullif(sum(occupied_households), 0) AS owner_pct,
           median(median_age) AS age, median(avg_household_size) AS household_size
    FROM {gold}.fact_zip_profile
    WHERE zip_code IN (SELECT zip_code FROM {gold}.fact_market_area_zip WHERE area_type = 'Client location')
)
SELECT '{client_name}' AS client_name, b.segment_name, b.customers, b.ideal_customers, b.ideal_revenue_share_pct,
       b.ideal_revenue_per_customer_12m, b.revenue_per_customer_12m, b.ideal_median_miles, b.median_miles,
       b.ideal_purchase_pattern, p.top_category AS ideal_top_category, p.top_category_share_pct, m.busiest_month,
       t.customer_types AS ideal_customer_types,
       wi.income AS ideal_zip_income, wa.income AS area_zip_income,
       wi.home_value AS ideal_zip_home_value, wa.home_value AS area_zip_home_value,
       wi.owner_pct AS ideal_zip_owner_pct, wa.owner_pct AS area_zip_owner_pct,
       wi.age AS ideal_zip_age, wa.age AS area_zip_age,
       wi.household_size AS ideal_zip_household_size, wa.household_size AS area_zip_household_size,
       CASE WHEN b.segment_name = 'b2c' THEN
                'Households in zip codes where the typical household earns $' || format('{{:,}}', round(wi.income)::BIGINT)
                || ' and homes are worth about $' || format('{{:,}}', round(wi.home_value, -3)::BIGINT)
                || ' (' || round(wi.owner_pct)::INTEGER || '% own their home). '
            ELSE 'Businesses: ' || coalesce(lower(t.customer_types), 'all types') || '. ' END
       || 'They are ' || lower(b.ideal_purchase_pattern) || ' buyers spending about $'
       || format('{{:,}}', round(b.ideal_revenue_per_customer_12m)::BIGINT) || ' a year, mostly on '
       || p.top_category || ', busiest in ' || m.busiest_month || ', within '
       || round(b.ideal_median_miles, 1) || ' miles.' AS persona_text
FROM buying b
LEFT JOIN products p USING (segment_name)
LEFT JOIN months m USING (segment_name)
LEFT JOIN types t USING (segment_name)
LEFT JOIN who_ideal wi USING (segment_name)
CROSS JOIN who_area wa
ORDER BY b.segment_name;

-- The persona as a written profile: one row per segment and section (heading, sentences), every sentence
-- built from vw_persona and vw_ideal_customer. segment_name 'All' holds the introduction (the rule in words).
CREATE OR REPLACE VIEW {gold}.vw_persona_story AS
WITH p AS (SELECT * FROM {gold}.vw_persona),
type_counts AS (
    SELECT segment_name, lower(customer_type) AS t, count(*) AS n,
           row_number() OVER (PARTITION BY segment_name ORDER BY count(*) DESC, lower(customer_type)) AS r
    FROM {gold}.vw_ideal_customer WHERE is_ideal AND customer_type IS NOT NULL GROUP BY 1, 2
),
types AS (
    SELECT segment_name,
           string_agg(t, ' or ' ORDER BY r) FILTER (WHERE r <= 2) AS top_types,
           string_agg(n || ' ' || CASE WHEN n = 1 THEN 'is a ' || t ELSE 'are ' || t || 's' END, ', ' ORDER BY r)
               AS type_sentence
    FROM type_counts GROUP BY 1
),
s AS (
    SELECT p.*, t.top_types, t.type_sentence,
           CASE WHEN segment_name = 'b2b' THEN 'business customer' ELSE 'household' END AS noun,
           CASE WHEN segment_name = 'b2b' THEN 'business' ELSE 'household' END AS seg_word,
           round(ideal_revenue_per_customer_12m / nullif(revenue_per_customer_12m, 0), 1) AS times,
           '$' || format('{{:,}}', round(ideal_revenue_per_customer_12m)::BIGINT) AS spend,
           lower(ideal_purchase_pattern) AS pattern,
           CASE WHEN segment_name = 'b2b' THEN coalesce(t.top_types, 'business') ELSE 'household' END AS who
    FROM p LEFT JOIN types t USING (segment_name)
),
rows AS (
    SELECT client_name, 'All' AS segment_name, 'Your ideal customers' AS persona_name, 0 AS section_order,
           'What makes a customer ideal' AS heading,
           'An ideal customer comes back to buy again and is in the top '
           || round(100 * {ideal_share})::INTEGER || '% of their segment by what they spend over the last 3 years. '
           || 'They are the customers worth finding more of. Here is who they are, in words.' AS body
    FROM p WHERE segment_name = (SELECT min(segment_name) FROM p)
    UNION ALL
    SELECT client_name, segment_name,
           CASE WHEN segment_name = 'b2b' THEN 'Your best business customer: the ' || split_part(who, ' or ', 1)
                ELSE 'Your best household customer' END,
           1, 'In one line',
           CASE WHEN left(who, 1) IN ('a', 'e', 'i', 'o', 'u') THEN 'An ' ELSE 'A ' END || who
           || ' about ' || round(ideal_median_miles)::INTEGER || ' miles from you that buys ' || ideal_top_category
           || ' again and again and spends ' || times || ' times what an average ' || noun || ' spends in a year.'
    FROM s
    UNION ALL
    SELECT client_name, segment_name, NULL, 2, 'How they buy',
           'They are ' || pattern || ' buyers, busiest in ' || busiest_month || '. ' || ideal_top_category || ' is '
           || round(top_category_share_pct)::INTEGER || '% of what they spend. Each spent about ' || spend
           || ' in the last 12 months. Over the last 3 years, these ' || ideal_customers || ' customers, out of '
           || customers || ', brought in ' || round(ideal_revenue_share_pct)::INTEGER || '% of your ' || seg_word
           || ' revenue.'
    FROM s
    UNION ALL
    SELECT client_name, segment_name, NULL, 3, 'Who they are',
           CASE WHEN segment_name = 'b2b' THEN
                    'Of the ' || ideal_customers || ', '
                    || coalesce(regexp_replace(type_sentence, ', ([^,]*)$', ' and \1'), 'types are not recorded') || '.'
                ELSE 'They live in zip codes where the typical household earns $'
                     || format('{{:,}}', round(ideal_zip_income, -3)::BIGINT) || ' and homes are worth about $'
                     || format('{{:,}}', round(ideal_zip_home_value, -3)::BIGINT) || ', '
                     || CASE WHEN ideal_zip_income < area_zip_income THEN 'below' ELSE 'above' END
                     || ' your area as a whole ($' || format('{{:,}}', round(area_zip_income, -3)::BIGINT) || ' and $'
                     || format('{{:,}}', round(area_zip_home_value, -3)::BIGINT) || '). '
                     || round(ideal_zip_owner_pct)::INTEGER || '% own their home, households average '
                     || round(ideal_zip_household_size, 1) || ' people and the typical age is '
                     || round(ideal_zip_age)::INTEGER || '.' END
    FROM s
    UNION ALL
    SELECT client_name, segment_name, NULL, 4, 'Where they are',
           'Half of them are within ' || round(ideal_median_miles, 1) || ' miles of you, '
           || CASE WHEN round(ideal_median_miles, 1) = round(median_miles, 1)
                   THEN 'the same as for all your ' || seg_word || ' customers.'
                   ELSE 'against ' || round(median_miles, 1) || ' miles for all your ' || seg_word || ' customers.' END
    FROM s
    UNION ALL
    SELECT client_name, segment_name, NULL, 5, 'How to find more like them',
           CASE WHEN segment_name = 'b2b' THEN
                    'Look for more ' || replace(coalesce(top_types, 'businesses'), ' or ', 's and ') || 's within '
                    || round(ideal_median_miles)::INTEGER || ' miles. '
                ELSE 'Reach households in zip codes like theirs within ' || round(ideal_median_miles)::INTEGER
                     || ' miles. ' END
           || 'Lead with ' || ideal_top_category || ', and plan for ' || busiest_month || '.'
    FROM s
)
SELECT client_name, segment_name,
       max(persona_name) OVER (PARTITION BY segment_name) AS persona_name, section_order, heading, body
FROM rows
ORDER BY segment_name, section_order;

-- Partner candidates per zip code and kind inside each client location's radius, ranked: zip codes with the most
-- potential revenue at the top level (where the client is most underpenetrated) first, then ideal customers there.
CREATE OR REPLACE VIEW {gold}.vw_partner_zip AS
WITH area AS (
    SELECT client_location_key, zip_code, city, state, latitude, longitude, distance_miles
    FROM {gold}.fact_market_area_zip WHERE area_type = 'Client location'
),
counts AS (
    SELECT f.zip_code, t.partner_kind, sum(f.businesses) AS businesses,
           string_agg(t.official_name || ' (' || f.businesses || ')', ', ' ORDER BY f.businesses DESC) AS types
    FROM {gold}.fact_partner_count f JOIN {gold}.dim_partner_type t USING (partner_type_key)
    GROUP BY ALL
),
potential AS (
    SELECT zip_code, any_value(level) AS level, sum(potential) AS potential,
           sum(customers) AS customers
    FROM {gold}.vw_potential_zip WHERE level_order = 1 GROUP BY ALL
),
ideal AS (
    SELECT zip_code, count(*) AS ideal_customers FROM {gold}.vw_ideal_customer WHERE is_ideal GROUP BY 1
)
SELECT '{client_name}' AS client_name, a.client_location_key, cl.location_name AS client_location, c.partner_kind,
       a.zip_code, a.zip_code || ' ' || coalesce(a.city, '') AS zip_label, a.city, a.state, a.latitude, a.longitude,
       round(a.distance_miles, 1) AS distance_miles, c.businesses, c.types,
       coalesce(p.potential, 0) AS potential_at_top_level, p.level AS top_level,
       coalesce(p.customers, 0) AS customers, coalesce(i.ideal_customers, 0) AS ideal_customers,
       CAST(row_number() OVER (PARTITION BY a.client_location_key, c.partner_kind
            ORDER BY coalesce(p.potential, 0) DESC, coalesce(i.ideal_customers, 0) DESC, c.businesses DESC,
                     a.zip_code) AS INTEGER) AS priority_rank
FROM counts c
JOIN area a USING (zip_code)
JOIN {gold}.dim_client_location cl ON cl.client_location_key = a.client_location_key
LEFT JOIN potential p ON p.zip_code = a.zip_code
LEFT JOIN ideal i ON i.zip_code = a.zip_code
ORDER BY c.partner_kind, priority_rank;

-- Partner candidates by type inside the radius: how many, in how many zip codes, and how many sit in the
-- ten highest-priority zip codes.
CREATE OR REPLACE VIEW {gold}.vw_partner_type AS
SELECT '{client_name}' AS client_name, t.partner_kind, t.partner_type_key, t.naics, t.official_name,
       coalesce(sum(f.businesses), 0) AS businesses, count(DISTINCT f.zip_code) AS zip_codes,
       coalesce(sum(f.businesses) FILTER (WHERE z.priority_rank <= 10), 0) AS businesses_in_top_10_zips
FROM {gold}.dim_partner_type t
LEFT JOIN {gold}.fact_partner_count f USING (partner_type_key)
LEFT JOIN (SELECT DISTINCT partner_kind, zip_code, priority_rank FROM {gold}.vw_partner_zip) z
       ON z.partner_kind = t.partner_kind AND z.zip_code = f.zip_code
GROUP BY ALL
ORDER BY t.partner_kind DESC, businesses DESC;

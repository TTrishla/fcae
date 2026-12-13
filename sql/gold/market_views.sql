-- Industry Analysis and Expansion Blueprint views, on the gold market tables (market_tables.sql) and the
-- star schema. Gold computes every number; the semantic model only sums and filters these rows.
-- Customers = buyers (a positive line, any year) by their zip code. Revenue = net, last 12 months.
-- Penetration = customers / target market in a zip code, as a percent.
-- Benchmark (approved 2026-12-12): percentiles of penetration over the zip codes with customers, after
-- excluding unusually high ones (above Q3 + {iqr} x IQR). Zip codes with no customers stay in for potential.
-- Placeholders: {gold}, {zbp_year}, {prev_year}, {first_year}, {iqr}, {levels_values}, {percentiles},
-- {average_level}, {years}, {goal}, {coverage_values}, {rec_miles}, {rec_level}, {cmp_miles}, {cmp_level},
-- {scenario_values}

-- Benchmark levels from the client config: level_order 1 = the highest.
CREATE OR REPLACE VIEW {gold}.vw_benchmark_level_setting AS
SELECT CAST(level_order AS INTEGER) AS level_order, level, CAST(percentile AS DOUBLE) AS percentile
FROM (VALUES {levels_values}) AS l(level_order, level, percentile);

-- Revenue per customer by segment, last 12 months (= the sum of ARC x CD over product categories).
CREATE OR REPLACE VIEW {gold}.vw_revenue_per_customer AS
SELECT f.client_name, f.client_location_key, s.segment_name,
       sum(f.amount) AS revenue_12m,
       count(DISTINCT f.customer_key) FILTER (WHERE f.amount > 0) AS buyers_12m,
       sum(f.amount) / nullif(count(DISTINCT f.customer_key) FILTER (WHERE f.amount > 0), 0) AS revenue_per_customer
FROM {gold}.fact_transaction f
JOIN {gold}.dim_date d USING (date_key)
JOIN {gold}.dim_customer c USING (customer_key)
JOIN {gold}.dim_customer_segment s USING (segment_key)
WHERE d.is_last_12_months
GROUP BY ALL;

-- One row per client location, zip code inside its radius, and segment: target market, customers, revenue.
CREATE OR REPLACE VIEW {gold}.vw_market_zip AS
WITH area AS (
    SELECT a.*, cl.location_name AS client_location
    FROM {gold}.fact_market_area_zip a JOIN {gold}.dim_client_location cl USING (client_location_key)
    WHERE a.area_type = 'Client location'
),
segments AS (SELECT DISTINCT segment_name FROM {gold}.dim_target_market_attribute),
market AS (
    SELECT t.zip_code, a.segment_name, sum(t.count) AS target_market
    FROM {gold}.fact_target_market_count t JOIN {gold}.dim_target_market_attribute a USING (attribute_key)
    WHERE t.is_current GROUP BY ALL
),
buyers AS (
    SELECT f.client_location_key, l.zip_code, s.segment_name, count(DISTINCT f.customer_key) AS customers
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_customer c USING (customer_key)
    JOIN {gold}.dim_location l ON l.location_key = c.location_key
    JOIN {gold}.dim_customer_segment s USING (segment_key)
    WHERE f.amount > 0 GROUP BY ALL
),
revenue AS (
    SELECT f.client_location_key, l.zip_code, s.segment_name, sum(f.amount) AS revenue_12m
    FROM {gold}.fact_transaction f
    JOIN {gold}.dim_date d USING (date_key)
    JOIN {gold}.dim_customer c USING (customer_key)
    JOIN {gold}.dim_location l ON l.location_key = c.location_key
    JOIN {gold}.dim_customer_segment s USING (segment_key)
    WHERE d.is_last_12_months GROUP BY ALL
)
SELECT a.client_name, a.client_location_key, a.client_location, a.zip_code, a.city, a.state,
       a.zip_code || ' ' || coalesce(a.city, '') AS zip_label, a.latitude, a.longitude, a.distance_miles,
       b.band_order, b.band_label, s.segment_name,
       coalesce(m.target_market, 0) AS target_market,
       coalesce(u.customers, 0) AS customers,
       coalesce(r.revenue_12m, 0) AS revenue_12m
FROM area a
CROSS JOIN segments s
LEFT JOIN market m ON m.zip_code = a.zip_code AND m.segment_name = s.segment_name
LEFT JOIN buyers u ON u.zip_code = a.zip_code AND u.segment_name = s.segment_name
     AND u.client_location_key = a.client_location_key
LEFT JOIN revenue r ON r.zip_code = a.zip_code AND r.segment_name = s.segment_name
     AND r.client_location_key = a.client_location_key
LEFT JOIN {gold}.vw_distance_bands b ON b.client_location_key = a.client_location_key
     AND a.distance_miles >= b.min_miles AND (b.max_miles IS NULL OR a.distance_miles < b.max_miles);

-- Penetration per zip code and segment, and how each zip code is used by the benchmark.
CREATE OR REPLACE VIEW {gold}.vw_penetration_zip AS
WITH p AS (
    SELECT *, CASE WHEN target_market > 0 THEN 100.0 * customers / target_market END AS penetration_pct
    FROM {gold}.vw_market_zip
),
spread AS (
    SELECT client_location_key, segment_name,
           quantile_cont(penetration_pct, 0.25) AS q1, quantile_cont(penetration_pct, 0.75) AS q3
    FROM p WHERE customers > 0 AND target_market > 0 GROUP BY ALL
)
SELECT p.*,
       CASE WHEN p.target_market = 0 THEN 'No target market'
            WHEN p.customers = 0 THEN 'Excluded: no customers'
            WHEN p.penetration_pct > s.q3 + {iqr} * (s.q3 - s.q1) THEN 'Excluded: unusually high'
            ELSE 'In the benchmark' END AS zip_group,
       CASE WHEN p.target_market = 0 THEN 4 WHEN p.customers = 0 THEN 3
            WHEN p.penetration_pct > s.q3 + {iqr} * (s.q3 - s.q1) THEN 2 ELSE 1 END AS zip_group_order
FROM p LEFT JOIN spread s USING (client_location_key, segment_name);

-- The benchmark: penetration at each level's percentile, over the zip codes in the benchmark.
CREATE OR REPLACE VIEW {gold}.vw_benchmark_level AS
WITH q AS (
    SELECT client_name, client_location_key, client_location, segment_name,
           quantile_cont(penetration_pct, [{percentiles}]) AS cuts
    FROM {gold}.vw_penetration_zip WHERE zip_group = 'In the benchmark' GROUP BY ALL
)
SELECT q.client_name, q.client_location_key, q.client_location, q.segment_name, l.level_order, l.level,
       l.percentile, round(100 * l.percentile) AS percentile_rank, q.cuts[l.level_order] AS penetration_pct
FROM q CROSS JOIN {gold}.vw_benchmark_level_setting l;

-- Level each zip code reaches (the highest level at or below its penetration).
CREATE OR REPLACE VIEW {gold}.vw_penetration_zip_level AS
SELECT p.*,
       CASE WHEN p.zip_group <> 'In the benchmark' THEN p.zip_group
            ELSE coalesce((SELECT b.level FROM {gold}.vw_benchmark_level b
                           WHERE b.client_location_key = p.client_location_key AND b.segment_name = p.segment_name
                             AND p.penetration_pct >= b.penetration_pct ORDER BY b.level_order LIMIT 1),
                          'Below ' || (SELECT max_by(level, level_order) FROM {gold}.vw_benchmark_level_setting)) END
           AS level_reached
FROM {gold}.vw_penetration_zip p;

-- Penetration by distance band (all zip codes in the band, customers and market summed) next to the
-- average benchmark.
CREATE OR REPLACE VIEW {gold}.vw_penetration_band AS
SELECT p.client_name, p.client_location_key, p.client_location, p.segment_name, p.band_order, p.band_label,
       count(*) AS zip_codes, sum(p.customers) AS customers, sum(p.target_market) AS target_market,
       100.0 * sum(p.customers) / nullif(sum(p.target_market), 0) AS penetration_pct,
       any_value(b.penetration_pct) AS average_benchmark_pct
FROM {gold}.vw_penetration_zip p
LEFT JOIN {gold}.vw_benchmark_level b ON b.client_location_key = p.client_location_key
     AND b.segment_name = p.segment_name AND b.level = '{average_level}'
WHERE p.band_order IS NOT NULL
GROUP BY ALL;

-- Potential revenue a year per zip code, segment and level: what reaching the level would add.
-- level penetration x target market x revenue per customer - revenue already earned there (never below 0).
CREATE OR REPLACE VIEW {gold}.vw_potential_zip AS
SELECT p.client_name, p.client_location_key, p.client_location, p.zip_code, p.zip_label, p.city, p.state,
       p.distance_miles, p.band_label, p.segment_name, p.target_market, p.customers, p.penetration_pct,
       p.zip_group, p.revenue_12m, b.level_order, b.level, b.penetration_pct AS level_penetration_pct,
       r.revenue_per_customer,
       greatest(0, b.penetration_pct / 100 * p.target_market * r.revenue_per_customer - p.revenue_12m) AS potential
FROM {gold}.vw_penetration_zip p
JOIN {gold}.vw_benchmark_level b USING (client_location_key, segment_name)
JOIN {gold}.vw_revenue_per_customer r USING (client_location_key, segment_name);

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
       (SELECT sum(m.customers) FROM {gold}.vw_market_zip m
        WHERE m.zip_code = a.zip_code AND m.client_location_key = a.client_location_key) AS customers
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

-- Expansion Blueprint: each candidate city at each coverage and level. Uses the client's own benchmark and
-- revenue per customer (first client location). Year 1 = level penetration x target market x revenue per
-- customer; each later year grows by the city's industry growth rate (target businesses, previous year to latest).
CREATE OR REPLACE VIEW {gold}.vw_expansion_city AS
WITH coverage AS (SELECT CAST(miles AS DOUBLE) AS miles FROM (VALUES {coverage_values}) AS c(miles)),
zips AS (
    SELECT a.area_name AS city, a.area_order, a.chosen, false AS is_today, c.miles, a.zip_code
    FROM {gold}.fact_market_area_zip a JOIN coverage c ON a.distance_miles <= c.miles
    WHERE a.area_type = 'Expansion city'
    UNION ALL
    -- today's area, for comparison: only at coverages inside the client's own radius
    SELECT cl.location_name || ' (today)', 0, false, true, c.miles, a.zip_code
    FROM {gold}.fact_market_area_zip a
    JOIN {gold}.dim_client_location cl USING (client_location_key)
    JOIN coverage c ON a.distance_miles <= c.miles AND c.miles <= {radius_miles}
    WHERE a.area_type = 'Client location'
),
counts AS (
    SELECT z.city, z.area_order, z.chosen, z.is_today, z.miles,
           sum(t.count) FILTER (WHERE ta.segment_name = 'b2b' AND t.year = {zbp_year}) AS businesses,
           sum(t.count) FILTER (WHERE ta.segment_name = 'b2b' AND t.year = {prev_year}) AS businesses_previous,
           sum(t.count) FILTER (WHERE ta.segment_name = 'b2c') AS households
    FROM zips z
    JOIN {gold}.fact_target_market_count t USING (zip_code)
    JOIN {gold}.dim_target_market_attribute ta USING (attribute_key)
    GROUP BY ALL
),
home AS (SELECT min(client_location_key) AS client_location_key FROM {gold}.dim_client_location),
levels AS (
    SELECT b.level_order, b.level,
           max(b.penetration_pct) FILTER (WHERE b.segment_name = 'b2b') AS b2b_pct,
           max(b.penetration_pct) FILTER (WHERE b.segment_name = 'b2c') AS b2c_pct
    FROM {gold}.vw_benchmark_level b JOIN home USING (client_location_key) GROUP BY ALL
),
rpc AS (
    SELECT max(revenue_per_customer) FILTER (WHERE segment_name = 'b2b') AS b2b,
           max(revenue_per_customer) FILTER (WHERE segment_name = 'b2c') AS b2c
    FROM {gold}.vw_revenue_per_customer JOIN home USING (client_location_key)
),
yearly AS (
    SELECT c.*, l.level_order, l.level, c.businesses / nullif(c.businesses_previous, 0) - 1 AS growth_rate,
           l.b2b_pct / 100 * c.businesses AS b2b_customers_needed,
           l.b2c_pct / 100 * c.households AS b2c_customers_needed,
           l.b2b_pct / 100 * c.businesses * r.b2b AS year1_b2b,
           l.b2c_pct / 100 * c.households * r.b2c AS year1_b2c
    FROM counts c CROSS JOIN levels l CROSS JOIN rpc r
)
SELECT (SELECT any_value(client_name) FROM {gold}.dim_client_location) AS client_name,
       city, area_order, coalesce(chosen, false) AS chosen, is_today, miles, CAST(miles AS INTEGER) || ' miles' AS coverage,
       level_order, level, businesses, households, 100 * growth_rate AS growth_pct,
       b2b_customers_needed, b2c_customers_needed, year1_b2b, year1_b2c, year1_b2b + year1_b2c AS year1_revenue,
       (year1_b2b + year1_b2c) * (CASE WHEN growth_rate = 0 THEN {years}
                                        ELSE (power(1 + growth_rate, {years}) - 1) / growth_rate END) AS five_year_revenue,
       miles = {cmp_miles} AND level = '{cmp_level}' AS is_comparison,
       miles = {rec_miles} AND level = '{rec_level}' AS is_recommended
FROM yearly;

-- Expansion Blueprint: the path to the goal for the chosen cities at the recommended coverage and level.
CREATE OR REPLACE VIEW {gold}.vw_expansion_path AS
WITH chosen AS (SELECT * FROM {gold}.vw_expansion_city WHERE chosen AND is_recommended),
years AS (SELECT CAST(y AS INTEGER) AS plan_year FROM range(1, {years} + 1) AS r(y)),
rows AS (
    SELECT c.client_name, c.city, c.area_order, y.plan_year, 'Year ' || y.plan_year AS year_label,
           c.year1_revenue * power(1 + c.growth_pct / 100, y.plan_year - 1) AS revenue
    FROM chosen c CROSS JOIN years y
),
path AS (SELECT r.*,
       sum(r.revenue) OVER (PARTITION BY r.plan_year) AS year_revenue_all_cities,
       sum(r.revenue) OVER (ORDER BY r.plan_year RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS running_total,
       CAST({goal} AS DOUBLE) AS goal_revenue
FROM rows r)
SELECT p.*, (SELECT min(p2.plan_year) FROM path p2 WHERE p2.running_total >= p2.goal_revenue) AS goal_reached_year
FROM path p;

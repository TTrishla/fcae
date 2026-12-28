-- Home page story: every number the story shows, from the gold views (one row per fact), and the
-- customer points for its map. The website reads the export (pipelines/gold/build.py, home_story.json);
-- it computes nothing. Placeholders: {gold}
-- fact: key; value: the number (NULL for text facts); text: the words (NULL for numbers).

CREATE OR REPLACE VIEW {gold}.vw_home_story AS
WITH foundation AS (SELECT metric, value FROM {gold}.vw_data_foundation_summary),
status AS (SELECT customer_status, count(*) AS n FROM {gold}.vw_customer_new_vs_repeat GROUP BY 1),
radius AS (SELECT * FROM {gold}.vw_operating_radius WHERE scope = 'All customers'),
segments AS (SELECT scope_value, customers FROM {gold}.vw_operating_radius WHERE scope = 'Segment'),
standard AS (SELECT * FROM {gold}.vw_industry_standard),
plan AS (SELECT plan_year, max(running_total) AS running_total, max(goal_revenue) AS goal,
                max(goal_reached_year) AS goal_year
         FROM {gold}.vw_expansion_path GROUP BY 1),
cities AS (SELECT city, five_year_revenue, row_number() OVER (ORDER BY five_year_revenue) AS n
           FROM {gold}.vw_expansion_city WHERE is_recommended AND chosen),
persona AS (SELECT p.*, s.body FROM {gold}.vw_persona p
            LEFT JOIN {gold}.vw_persona_story s ON s.segment_name = p.segment_name AND s.section_order = 1),
top_type AS (
    SELECT segment_name, lower(customer_type) AS customer_type,
           row_number() OVER (PARTITION BY segment_name ORDER BY count(*) DESC, lower(customer_type)) AS r
    FROM {gold}.vw_ideal_customer WHERE is_ideal AND customer_type IS NOT NULL GROUP BY 1, 2
),
partners AS (
    SELECT partner_kind, zip_code, city, types, row_number() OVER (PARTITION BY partner_kind ORDER BY priority_rank) AS r
    FROM {gold}.vw_partner_zip
)
SELECT fact, value, text FROM (
    SELECT 'lines_received' AS fact, CAST(value AS DOUBLE) AS value, NULL AS text FROM foundation WHERE metric = 'lines_received'
    UNION ALL SELECT 'sources', value, NULL FROM foundation WHERE metric = 'sources'
    UNION ALL SELECT 'clean_lines', value, NULL FROM foundation WHERE metric = 'clean_lines'
    UNION ALL SELECT 'customers', value, NULL FROM foundation WHERE metric = 'customers'
    UNION ALL SELECT 'categories', value, NULL FROM foundation WHERE metric = 'categories'
    UNION ALL SELECT 'years', count(DISTINCT analysis_year), NULL FROM {gold}.dim_date
              WHERE date_key IN (SELECT date_key FROM {gold}.fact_transaction)
    UNION ALL SELECT 'revenue_12m', revenue, NULL FROM standard WHERE standard_order = 0
    UNION ALL SELECT 'half_miles', half_miles, NULL FROM radius
    UNION ALL SELECT 'reach_miles', reach_miles, NULL FROM radius
    UNION ALL SELECT 'b2b_customers', customers, NULL FROM segments WHERE scope_value = 'B2B'
    UNION ALL SELECT 'b2c_customers', customers, NULL FROM segments WHERE scope_value = 'B2C'
    UNION ALL SELECT 'current_customers', n, NULL FROM status WHERE customer_status = 'Current'
    UNION ALL SELECT 'new_customers', n, NULL FROM status WHERE customer_status = 'New'
    UNION ALL SELECT 'previous_customers', n, NULL FROM status WHERE customer_status = 'Previous'
    UNION ALL SELECT 'competitors', competitors_latest, NULL FROM {gold}.vw_competitor_change
    UNION ALL SELECT 'market_dollars', market_dollars, NULL FROM {gold}.vw_market_share
              WHERE segment_name = 'b2b' AND is_main
    UNION ALL SELECT 'median_food_hub', revenue, NULL FROM standard WHERE is_target
    UNION ALL SELECT 'times_smaller', round(s.revenue / nullif(y.revenue, 0)), NULL
              FROM standard s, standard y WHERE s.is_target AND y.standard_order = 0
    UNION ALL SELECT 'home_potential', sum(potential), NULL FROM {gold}.vw_potential_zip WHERE level_order = 1
    UNION ALL SELECT 'goal', max(goal), NULL FROM plan
    UNION ALL SELECT 'goal_year', max(goal_year), NULL FROM plan
    UNION ALL SELECT 'goal_share_pct', round(100 * max(running_total) / nullif(max(goal), 0)), NULL FROM plan
    UNION ALL SELECT 'five_year_total', max(running_total), NULL FROM plan
    UNION ALL SELECT 'year_' || plan_year, running_total, NULL FROM plan
    UNION ALL SELECT 'city_' || n, five_year_revenue, NULL FROM cities
    UNION ALL SELECT 'city_' || n || '_name', NULL, city FROM cities
    UNION ALL SELECT segment_name || '_ideal_miles', round(ideal_median_miles), NULL FROM persona
    UNION ALL SELECT segment_name || '_ideal_times', round(ideal_revenue_per_customer_12m / nullif(revenue_per_customer_12m, 0), 1), NULL
              FROM persona
    UNION ALL SELECT segment_name || '_ideal_month', NULL, busiest_month FROM persona
    UNION ALL SELECT segment_name || '_ideal_category', NULL, lower(ideal_top_category) FROM persona
    UNION ALL SELECT segment_name || '_ideal_type', NULL, customer_type FROM top_type WHERE r = 1
    UNION ALL SELECT segment_name || '_ideal_line', NULL, body FROM persona
    UNION ALL SELECT CASE WHEN partner_kind LIKE 'Strategic%' THEN 'strategic_' ELSE 'acquisition_' END || r, NULL,
                     zip_code || ' ' || coalesce(city, '') || '|' || types
              FROM partners WHERE r <= 2
) AS t
ORDER BY fact;

-- Customer points for the story map: zip code centre, segment and status, with the client location.
CREATE OR REPLACE VIEW {gold}.vw_home_story_points AS
SELECT d.latitude, d.longitude, d.client_latitude, d.client_longitude, round(d.distance_miles, 2) AS distance_miles,
       r.segment_name, r.customer_status
FROM {gold}.vw_customer_distance d
JOIN {gold}.vw_customer_new_vs_repeat r USING (customer_id)
WHERE d.latitude IS NOT NULL
ORDER BY d.customer_id;

-- Short money for sentences: $67.6K, $631K, $19.6M.
CREATE OR REPLACE MACRO {gold}.short_money(x) AS
    CASE WHEN abs(x) >= 1e6 THEN '$' || printf('%.1f', x / 1e6) || 'M'
         WHEN abs(x) >= 1e5 THEN '$' || printf('%.0f', x / 1e3) || 'K'
         WHEN abs(x) >= 1e3 THEN '$' || printf('%.1f', x / 1e3) || 'K'
         ELSE '$' || printf('%.0f', x) END;

-- A large number rounded to two significant figures, with commas: 6,780 -> 6,800.
CREATE OR REPLACE MACRO {gold}.round2(x) AS
    format('{{:,}}', CAST(round(x, CAST(1 - floor(log10(greatest(x, 1))) AS INTEGER)) AS BIGINT));

-- The takeaway: one plain sentence at the top of each report page, saying what the page means. One row per
-- report (report_slug = the page address). Every number comes from the gold views; the website shows it as is.
CREATE OR REPLACE VIEW {gold}.vw_report_takeaway AS
WITH yr AS (
    SELECT d.analysis_year AS y, sum(f.amount) AS revenue
    FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key) GROUP BY 1
),
last2 AS (
    SELECT max(revenue) FILTER (WHERE y = (SELECT max(y) FROM yr)) AS this_year,
           max(revenue) FILTER (WHERE y = (SELECT max(y) FROM yr) - 1) AS last_year
    FROM yr
),
repeat_share AS (
    SELECT 100.0 * sum(revenue) FILTER (WHERE customer_type = 'Repeat') / nullif(sum(revenue), 0) AS pct
    FROM {gold}.vw_customer_year_revenue WHERE analysis_year = (SELECT max(y) FROM yr)
),
status AS (
    SELECT count(*) AS total, count(*) FILTER (WHERE customer_status = 'Current') AS cur,
           count(*) FILTER (WHERE customer_status = 'New') AS new,
           count(*) FILTER (WHERE customer_status = 'Previous') AS prev
    FROM {gold}.vw_customer_new_vs_repeat
),
zips AS (
    SELECT zip_code, any_value(city) AS city, count(DISTINCT customer_id) AS customers, sum(revenue) AS revenue
    FROM {gold}.vw_customer_geography WHERE geography_level = 'Zip code' GROUP BY 1
),
top_zip AS (SELECT * FROM zips ORDER BY customers DESC, revenue DESC LIMIT 1),
radius AS (SELECT * FROM {gold}.vw_operating_radius WHERE scope = 'All customers' ORDER BY client_location LIMIT 1),
persona AS (
    SELECT max(round(ideal_revenue_per_customer_12m / nullif(revenue_per_customer_12m, 0), 1)) FILTER (WHERE segment_name = 'b2b') AS b2b,
           max(round(ideal_revenue_per_customer_12m / nullif(revenue_per_customer_12m, 0), 1)) FILTER (WHERE segment_name = 'b2c') AS b2c
    FROM {gold}.vw_persona
),
cross_sell AS (
    SELECT count(DISTINCT customer_id) AS customers,
           count(DISTINCT customer_id) FILTER (WHERE customer_status = 'Previous') AS previous
    FROM {gold}.vw_cross_selling_customer
),
comp AS (SELECT *, (SELECT min(year) FROM {gold}.vw_competitor_trend) AS first_year
         FROM {gold}.vw_competitor_change LIMIT 1),
std AS (
    SELECT max(revenue) FILTER (WHERE standard_order = 0) AS you, max(revenue) FILTER (WHERE is_target) AS median
    FROM {gold}.vw_industry_standard
),
share AS (SELECT * FROM {gold}.vw_market_share WHERE segment_name = 'b2b' AND is_main),
pen AS (
    SELECT sum(target_market) FILTER (WHERE segment_name = 'b2b') / nullif(sum(customers) FILTER (WHERE segment_name = 'b2b'), 0) AS b2b,
           sum(target_market) FILTER (WHERE segment_name = 'b2c') / nullif(sum(customers) FILTER (WHERE segment_name = 'b2c'), 0) AS b2c
    FROM {gold}.gold_fact_zip_penetration
),
goal AS (
    SELECT string_agg(city, ' and ' ORDER BY area_order) AS cities, sum(five_year_revenue) AS total,
           max(ramp_start_pct) AS ramp_start_pct
    FROM {gold}.vw_expansion_city WHERE chosen AND is_recommended
),
path AS (
    SELECT max(running_total) AS total, max(goal_revenue) AS goal, max(goal_reached_year) AS goal_year,
           max(plan_year) AS years
    FROM {gold}.vw_expansion_path
),
partners AS (
    SELECT sum(businesses) FILTER (WHERE partner_kind = 'Strategic partner') AS strategic,
           sum(businesses) FILTER (WHERE partner_kind = 'Acquisition partner') AS acquisition
    FROM {gold}.vw_partner_type
)
SELECT (SELECT any_value(client_name) FROM {gold}.dim_customer) AS client_name, report_slug, takeaway
FROM (
    SELECT 'data-foundation-summary' AS report_slug,
           'Revenue in the last 12 months was ' || {gold}.short_money(this_year) || ', '
           || CASE WHEN this_year < last_year THEN 'down ' ELSE 'up ' END
           || round(abs(100.0 * this_year / nullif(last_year, 0) - 100))::INTEGER || '% on the year before ('
           || {gold}.short_money(last_year) || '). Customers who had bought before brought in '
           || round((SELECT pct FROM repeat_share))::INTEGER || '% of it.' AS takeaway
    FROM last2
    UNION ALL
    SELECT 'customer-atlas-summary',
           'You have ' || total || ' customers: ' || cur || ' bought again in the last 12 months, ' || new
           || ' bought for the first time, and ' || prev || ' have not bought in the last 12 months.'
    FROM status
    UNION ALL
    SELECT 'customer-atlas-geography',
           'Your customers are in ' || (SELECT count(*) FROM zips) || ' zip codes. The most are in '
           || zip_code || ' ' || coalesce(city, '') || ', with ' || customers || ' customers.'
    FROM top_zip
    UNION ALL
    SELECT 'customer-atlas-radius',
           'Half of your customers are within ' || half_miles || ' miles of you, and 85% within ' || reach_miles
           || ' miles.'
    FROM radius
    UNION ALL
    SELECT 'customer-atlas-personas',
           'Your best business customers spend ' || b2b || ' times what an average business customer spends, and '
           || 'your best households ' || b2c || ' times the average household.'
    FROM persona
    UNION ALL
    SELECT 'customer-atlas-cross-selling',
           customers || ' customers buy one product but not yet another. ' || previous
           || ' of them have not bought in the last 12 months, so an offer is also a reason to call them back.'
    FROM cross_sell
    UNION ALL
    SELECT 'industry-competitors',
           'There are ' || competitors_latest || ' food and grocery wholesalers inside your radius, '
           || round(abs(change_since_first_pct))::INTEGER || '% '
           || CASE WHEN change_since_first_pct < 0 THEN 'fewer' ELSE 'more' END || ' than in ' || first_year || '.'
    FROM comp
    UNION ALL
    SELECT 'industry-standard',
           'In the last 12 months you made ' || {gold}.short_money(you) || '. The median food hub makes '
           || {gold}.short_money(median) || ' a year, about ' || round(median / nullif(you, 0))::INTEGER
           || ' times as much.'
    FROM std
    UNION ALL
    SELECT 'industry-share',
           'Your business sales are about $1 of every $' || {gold}.round2(market_dollars_per_your_dollar)
           || ' spent with fresh produce wholesalers in your metro area. Each 0.1% more of that market is worth '
           || {gold}.short_money(value_per_tenth_pct) || ' a year.'
    FROM share
    UNION ALL
    SELECT 'industry-penetration',
           'You reach about 1 in ' || {gold}.round2(b2b) || ' target businesses and 1 in ' || {gold}.round2(b2c)
           || ' target households inside your radius, counting customers who bought in the last 12 months.'
    FROM pen
    UNION ALL
    SELECT 'expansion-goal',
           cities || ' together could bring ' || {gold}.short_money(total) || ' over the next 5 years, against your goal of '
           || {gold}.short_money((SELECT goal FROM path)) || ', starting at ' || round(ramp_start_pct)::INTEGER
           || '% of the full level in year 1.'
    FROM goal
    UNION ALL
    SELECT 'expansion-path',
           CASE WHEN goal_year IS NOT NULL
                THEN 'With a gradual start, the chosen cities reach the goal of ' || {gold}.short_money(goal)
                     || ' in year ' || goal_year || ' of the plan.'
                ELSE 'With a gradual start, the chosen cities bring ' || {gold}.short_money(total) || ' in '
                     || years || ' years, short of the ' || {gold}.short_money(goal)
                     || ' goal.' END
    FROM path
    UNION ALL
    SELECT 'expansion-partners',
           'Inside your radius there are ' || format('{{:,}}', strategic::BIGINT) || ' businesses you could team up with and '
           || format('{{:,}}', acquisition::BIGINT) || ' wholesalers you could buy.'
    FROM partners
) AS t;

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

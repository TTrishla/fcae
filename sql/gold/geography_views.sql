-- Customer Atlas, where customers are: distance from each client location, distance bands, and
-- customers by geography (zip code, city, state). Built on the gold star schema.
-- Customer points are zip centres (dim_location.geocode_level), so distances are zip-centre
-- distances in straight-line miles. A customer counts in a year if they bought (a positive line) that year.
-- Placeholders: {gold}, {band_edges} (VALUES rows of candidate edges in miles), {coverage_target}

-- One row per customer and client location they bought from, with the distance between them.
CREATE OR REPLACE VIEW {gold}.vw_customer_distance AS
WITH pairs AS (
    SELECT DISTINCT customer_key, client_location_key FROM {gold}.fact_transaction WHERE amount > 0
)
SELECT
    c.client_name, c.customer_id, p.customer_key, p.client_location_key, cl.location_name AS client_location,
    cust.latitude, cust.longitude,
    home.latitude  AS client_latitude,
    home.longitude AS client_longitude,
    round(3958.8 * 2 * asin(sqrt(
          power(sin(radians(cust.latitude - home.latitude) / 2), 2)
        + cos(radians(home.latitude)) * cos(radians(cust.latitude))
        * power(sin(radians(cust.longitude - home.longitude) / 2), 2))), 2) AS distance_miles
FROM pairs p
JOIN {gold}.dim_customer c USING (customer_key)
JOIN {gold}.dim_location cust ON cust.location_key = c.location_key
JOIN {gold}.dim_client_location cl USING (client_location_key)
JOIN {gold}.dim_location home ON home.location_key = cl.location_key
ORDER BY c.customer_id, p.client_location_key;

-- Distance bands per client location, from all customers ever (bands stay fixed when report filters change).
-- Outer edge: the smallest candidate edge that covers {coverage_target} of customers; if none does, the
-- largest edge (coverage then shows below target). Inner edges: the 20/40/60/80% customer distances, each
-- rounded up to a candidate edge, kept below the outer edge. Fewer than 3 bands: thirds of the outer edge.
-- A last open band ("Over N miles") holds anyone beyond the outer edge.
-- ring_polygon: the band as polygon rings of [longitude, latitude] points ([[outer]] or [[outer], [hole]]),
-- for map layers. band_area_sq_mi: the ring's area, for customer density.
CREATE OR REPLACE VIEW {gold}.vw_distance_bands AS
WITH d AS (
    SELECT client_location_key, distance_miles FROM {gold}.vw_customer_distance WHERE distance_miles IS NOT NULL
),
edges AS (
    SELECT CAST(edge AS DOUBLE) AS edge FROM (VALUES {band_edges}) AS e(edge)
),
coverage AS (
    SELECT d.client_location_key, e.edge,
           avg(CASE WHEN d.distance_miles <= e.edge THEN 1.0 ELSE 0.0 END) AS share
    FROM d CROSS JOIN edges e
    GROUP BY d.client_location_key, e.edge
),
outer_edge AS (
    SELECT client_location_key,
           COALESCE(min(edge) FILTER (WHERE share >= {coverage_target}), max(edge)) AS outer_miles
    FROM coverage GROUP BY client_location_key
),
quintiles AS (
    SELECT client_location_key,
           quantile_cont(distance_miles, 0.2) AS q1, quantile_cont(distance_miles, 0.4) AS q2,
           quantile_cont(distance_miles, 0.6) AS q3, quantile_cont(distance_miles, 0.8) AS q4
    FROM d GROUP BY client_location_key
),
quintile_points AS (
    SELECT client_location_key, q1 AS miles FROM quintiles
    UNION ALL SELECT client_location_key, q2 FROM quintiles
    UNION ALL SELECT client_location_key, q3 FROM quintiles
    UNION ALL SELECT client_location_key, q4 FROM quintiles
),
inner_edges AS (
    SELECT DISTINCT q.client_location_key, min(e.edge) AS edge
    FROM quintile_points q JOIN edges e ON e.edge >= q.miles
    GROUP BY q.client_location_key, q.miles
),
picked AS (
    SELECT i.client_location_key, i.edge
    FROM inner_edges i JOIN outer_edge o USING (client_location_key)
    WHERE i.edge < o.outer_miles
    UNION
    SELECT client_location_key, outer_miles FROM outer_edge
),
picked_count AS (
    SELECT client_location_key, count(*) AS bands FROM picked GROUP BY client_location_key
),
final_edges AS (
    SELECT p.client_location_key, p.edge
    FROM picked p JOIN picked_count c USING (client_location_key) WHERE c.bands >= 3
    UNION
    SELECT o.client_location_key, round(o.outer_miles * t.f, 1)
    FROM outer_edge o JOIN picked_count c USING (client_location_key)
    CROSS JOIN (VALUES (1.0 / 3), (2.0 / 3), (1.0)) AS t(f)
    WHERE c.bands < 3
),
closed_bands AS (
    SELECT client_location_key,
           CAST(ROW_NUMBER() OVER (PARTITION BY client_location_key ORDER BY edge) AS INTEGER) AS band_order,
           COALESCE(lag(edge) OVER (PARTITION BY client_location_key ORDER BY edge), 0.0) AS min_miles,
           edge AS max_miles
    FROM final_edges
),
all_bands AS (
    SELECT client_location_key, band_order, min_miles, max_miles FROM closed_bands
    UNION ALL
    SELECT client_location_key, CAST(max(band_order) + 1 AS INTEGER), max(max_miles), CAST(NULL AS DOUBLE)
    FROM closed_bands GROUP BY client_location_key
),
labelled AS (
    SELECT b.*,
           CASE WHEN min_miles = floor(min_miles) THEN CAST(CAST(min_miles AS INTEGER) AS VARCHAR)
                ELSE CAST(round(min_miles, 1) AS VARCHAR) END AS min_text,
           CASE WHEN max_miles = floor(max_miles) THEN CAST(CAST(max_miles AS INTEGER) AS VARCHAR)
                ELSE CAST(round(max_miles, 1) AS VARCHAR) END AS max_text
    FROM all_bands b
),
homes AS (
    SELECT cl.client_location_key, cl.location_name, cl.client_name, l.latitude, l.longitude
    FROM {gold}.dim_client_location cl JOIN {gold}.dim_location l USING (location_key)
),
ring_points AS (
    -- A circle every 5 degrees (73 points, first = last): the outer edge, and the inner edge (a hole)
    -- when the band does not start at the client location. GeoJSON-style rings: [[outer], [inner]].
    SELECT b.client_location_key, b.band_order, s.seq, p.part,
           CASE WHEN p.part = 'outer' THEN b.max_miles ELSE b.min_miles END AS r,
           h.latitude AS lat0, h.longitude AS lon0
    FROM all_bands b
    JOIN homes h USING (client_location_key)
    CROSS JOIN generate_series(0, 72) AS s(seq)
    CROSS JOIN (VALUES ('outer'), ('inner')) AS p(part)
    WHERE b.max_miles IS NOT NULL AND (p.part = 'outer' OR b.min_miles > 0)
),
ring_parts AS (
    SELECT client_location_key, band_order, part,
           '[' || string_agg(
               '[' || CAST(round(lon0 + r / (69.0 * cos(radians(lat0))) * sin(radians(seq * 5)), 5) AS VARCHAR)
               || ',' || CAST(round(lat0 + r / 69.0 * cos(radians(seq * 5)), 5) AS VARCHAR) || ']',
               ',' ORDER BY seq) || ']' AS ring
    FROM ring_points GROUP BY client_location_key, band_order, part
),
rings AS (
    SELECT o.client_location_key, o.band_order,
           '[' || o.ring || COALESCE(',' || i.ring, '') || ']' AS ring_polygon
    FROM ring_parts o
    LEFT JOIN ring_parts i
      ON i.client_location_key = o.client_location_key AND i.band_order = o.band_order AND i.part = 'inner'
    WHERE o.part = 'outer'
)
SELECT
    h.client_name, b.client_location_key, h.location_name AS client_location,
    b.band_order,
    CASE WHEN b.max_miles IS NULL THEN 'Over ' || b.min_text || ' miles'
         ELSE b.min_text || '–' || b.max_text || ' miles' END AS band_label,
    b.min_miles, b.max_miles,
    round(pi() * (power(b.max_miles, 2) - power(b.min_miles, 2)), 2) AS band_area_sq_mi,
    h.latitude AS client_latitude, h.longitude AS client_longitude,
    r.ring_polygon
FROM labelled b
JOIN homes h USING (client_location_key)
LEFT JOIN rings r USING (client_location_key, band_order)
ORDER BY b.client_location_key, b.band_order;

-- Customers by distance band, for density and coverage. One row per customer, analysis year, client
-- location and band the customer is INSIDE (distance <= the band's outer edge), so counting customers by
-- band gives "customers within": the running coverage. in_band marks the band the customer falls in.
-- revenue = the customer's net revenue that year at that client location (count it on in_band rows only).
CREATE OR REPLACE VIEW {gold}.vw_customer_distance_band AS
WITH customer_years AS (
    SELECT f.customer_key, f.client_location_key, d.analysis_year,
           max(d.analysis_year_label) AS analysis_year_label, sum(f.amount) AS revenue
    FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
    GROUP BY f.customer_key, f.client_location_key, d.analysis_year
    HAVING max(f.amount) > 0
)
SELECT
    c.client_name, c.customer_id, s.segment_name, b.client_location,
    y.analysis_year, y.analysis_year_label,
    b.band_order, b.band_label, b.min_miles, b.max_miles, b.band_area_sq_mi,
    b.client_latitude, b.client_longitude, b.ring_polygon,
    dist.distance_miles,
    (dist.distance_miles > b.min_miles OR b.band_order = 1) AS in_band,
    y.revenue
FROM customer_years y
JOIN {gold}.vw_customer_distance dist USING (customer_key, client_location_key)
JOIN {gold}.vw_distance_bands b
  ON b.client_location_key = y.client_location_key
 AND (b.max_miles IS NULL OR dist.distance_miles <= b.max_miles)
JOIN {gold}.dim_customer c ON c.customer_key = y.customer_key
JOIN {gold}.dim_customer_segment s USING (segment_key)
ORDER BY c.customer_id, y.analysis_year, b.band_order;

-- Customers by geography. One row per customer, analysis year, client location and geography level
-- (Zip code, City, State): pick one level to count customers by zip code, city or state.
-- Revenue = the customer's net revenue that year at that client location.
CREATE OR REPLACE VIEW {gold}.vw_customer_geography AS
WITH customer_years AS (
    SELECT f.customer_key, f.client_location_key, d.analysis_year,
           max(d.analysis_year_label) AS analysis_year_label, sum(f.amount) AS revenue
    FROM {gold}.fact_transaction f JOIN {gold}.dim_date d USING (date_key)
    GROUP BY f.customer_key, f.client_location_key, d.analysis_year
    HAVING max(f.amount) > 0
),
base AS (
    SELECT c.client_name, c.customer_id, c.customer_name, s.segment_name, cl.location_name AS client_location,
           y.analysis_year, y.analysis_year_label, l.zip_code, l.city, l.state, l.latitude, l.longitude,
           l.geocode_level, dist.distance_miles, y.revenue
    FROM customer_years y
    JOIN {gold}.dim_customer c USING (customer_key)
    JOIN {gold}.dim_customer_segment s USING (segment_key)
    JOIN {gold}.dim_location l ON l.location_key = c.location_key
    JOIN {gold}.dim_client_location cl USING (client_location_key)
    LEFT JOIN {gold}.vw_customer_distance dist USING (customer_key, client_location_key)
)
SELECT client_name, customer_id, customer_name, segment_name, client_location, analysis_year,
       analysis_year_label, 'Zip code' AS geography_level, 1 AS geography_level_order,
       zip_code AS geography_name, zip_code, city, state, latitude, longitude, geocode_level,
       distance_miles, revenue
FROM base
UNION ALL
SELECT client_name, customer_id, customer_name, segment_name, client_location, analysis_year,
       analysis_year_label, 'City', 2, city || ', ' || state, zip_code, city, state, latitude, longitude,
       geocode_level, distance_miles, revenue
FROM base
UNION ALL
SELECT client_name, customer_id, customer_name, segment_name, client_location, analysis_year,
       analysis_year_label, 'State', 3, state, zip_code, city, state, latitude, longitude, geocode_level,
       distance_miles, revenue
FROM base;

-- Operating radius: how far a client location's customers are, for all customers, each segment and each
-- analysis year (scope). half_miles / reach_miles = distance within which 50% / 85% of the scope's
-- customers are; revenue_inside_half_pct = share of the scope's revenue from customers within half_miles.
CREATE OR REPLACE VIEW {gold}.vw_operating_radius AS
WITH zip_rows AS (
    SELECT * FROM {gold}.vw_customer_geography WHERE geography_level = 'Zip code' AND distance_miles IS NOT NULL
),
scoped AS (
    SELECT client_name, client_location, 'All customers' AS scope, 'All customers' AS scope_value,
           0 AS scope_order, customer_id, max(distance_miles) AS distance_miles, sum(revenue) AS revenue,
           max(city || ', ' || zip_code) AS place
    FROM zip_rows GROUP BY client_name, client_location, customer_id
    UNION ALL
    SELECT client_name, client_location, 'Segment', upper(segment_name), 1, customer_id,
           max(distance_miles), sum(revenue), max(city || ', ' || zip_code)
    FROM zip_rows GROUP BY client_name, client_location, segment_name, customer_id
    UNION ALL
    SELECT client_name, client_location, 'Year', analysis_year_label, 1 + analysis_year, customer_id,
           max(distance_miles), sum(revenue), max(city || ', ' || zip_code)
    FROM zip_rows GROUP BY client_name, client_location, analysis_year, analysis_year_label, customer_id
),
radius AS (
    SELECT client_name, client_location, scope, scope_value, scope_order,
           count(DISTINCT customer_id)                AS customers,
           sum(revenue)                               AS revenue,
           round(quantile_cont(distance_miles, 0.5), 1)  AS half_miles,
           round(quantile_cont(distance_miles, 0.85), 1) AS reach_miles,
           round(avg(distance_miles), 1)              AS average_miles,
           round(max(distance_miles), 1)              AS furthest_miles,
           arg_max(place, distance_miles)             AS furthest_place
    FROM scoped GROUP BY client_name, client_location, scope, scope_value, scope_order
)
SELECT r.*,
       round(100.0 * (SELECT sum(s.revenue) FROM scoped s
                      WHERE s.client_location = r.client_location AND s.scope = r.scope
                        AND s.scope_value = r.scope_value AND s.distance_miles <= r.half_miles)
             / NULLIF(r.revenue, 0), 1) AS revenue_inside_half_pct
FROM radius r
ORDER BY client_location, scope_order, scope_value;

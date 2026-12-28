-- Industry Analysis and Expansion Blueprint: the market tables in gold, from public reference data
-- (pipelines/reference/market.py) and the client config. Rebuilt on every gold run.
-- dim_target_market_attribute / fact_target_market_count follow the BRD data model.
-- Placeholders: {gold}, {client_name}, files {zcta_file} {zbp_file} {acs_file} {ec_file} {susb_file} {acs_profile_file},
-- VALUES lists {attributes_values} {acs_values} {cities_values} {competitor_types} {size_class_values}
-- {survey_values} {spending_values} {partner_types_values}, and {city_max_miles} {zbp_year} {zbp_naics}
-- {metro_geo_id} {state_code} {closest_naics}

CREATE OR REPLACE TEMP VIEW market_zip_centres AS
SELECT trim(GEOID) AS zip_code,
       TRY_CAST(trim(INTPTLAT) AS DOUBLE)  AS latitude,
       TRY_CAST(trim(INTPTLONG) AS DOUBLE) AS longitude
FROM read_csv('{zcta_file}', delim = '\t', header = true, all_varchar = true);

-- Operating radius per client location: the suggested radius (the smallest distance band edge that covers 85% of the
-- location's customers, vw_distance_bands), the analyst's confirmed radius (the radius file, dim_client_location),
-- and the radius used for the market area: confirmed when set, otherwise suggested.
CREATE OR REPLACE VIEW {gold}.vw_operating_radius_setting AS
SELECT cl.client_name, cl.client_location_key, cl.location_name,
       b.suggested_miles,
       cl.radius_miles                                                   AS confirmed_miles,
       coalesce(cl.radius_miles, b.suggested_miles)                     AS radius_miles,
       CASE WHEN cl.radius_miles IS NOT NULL THEN 'Confirmed radius'
            ELSE 'Suggested radius, not yet confirmed' END              AS radius_status
FROM {gold}.dim_client_location cl
LEFT JOIN (SELECT client_location_key, max(max_miles) AS suggested_miles
           FROM {gold}.vw_distance_bands GROUP BY client_location_key) b USING (client_location_key);

-- Who counts as a potential customer, per segment (client config market.target_market).
CREATE OR REPLACE TABLE {gold}.dim_target_market_attribute AS
SELECT '{client_name}' AS client_name, CAST(a.attribute_key AS INTEGER) AS attribute_key, s.segment_key,
       a.segment_name, a.attribute_type, a.source, a.code, a.official_name
FROM (VALUES {attributes_values}) AS a(attribute_key, segment_name, attribute_type, source, code, official_name)
JOIN {gold}.dim_customer_segment s USING (segment_name)  -- the config's segment name resolved to its key once, here
ORDER BY attribute_key;

-- Areas the market is measured in: each client location's own operating radius (vw_operating_radius_setting), and
-- each candidate expansion city (out to the widest coverage). One row per area and zip code whose centre is inside.
-- The client's market area = the distinct zip codes of its locations' rows (penetration counts each zip code once).
CREATE OR REPLACE TABLE {gold}.fact_market_area_zip AS
WITH centres AS (
    SELECT 'Client location' AS area_type, cl.location_name AS area_name, cl.client_location_key,
           l.latitude AS lat0, l.longitude AS lon0, r.radius_miles AS max_miles,
           CAST(NULL AS BOOLEAN) AS chosen, CAST(NULL AS INTEGER) AS area_order
    FROM {gold}.dim_client_location cl JOIN {gold}.dim_location l USING (location_key)
    JOIN {gold}.vw_operating_radius_setting r USING (client_location_key)
    UNION ALL
    SELECT 'Expansion city', c.city, CAST(NULL AS INTEGER), z.latitude, z.longitude,
           CAST({city_max_miles} AS DOUBLE), c.chosen, CAST(c.area_order AS INTEGER)
    FROM (VALUES {cities_values}) AS c(area_order, city, center_zip, chosen)
    JOIN market_zip_centres z ON z.zip_code = c.center_zip
),
places AS (
    SELECT zip_code, any_value(city) AS city, any_value(state) AS state
    FROM read_parquet('{zbp_file}') GROUP BY zip_code
),
measured AS (
    SELECT c.*, z.zip_code, z.latitude, z.longitude,
           3958.8 * 2 * asin(sqrt(power(sin(radians(z.latitude - c.lat0) / 2), 2)
               + cos(radians(c.lat0)) * cos(radians(z.latitude))
               * power(sin(radians(z.longitude - c.lon0) / 2), 2))) AS distance_miles
    FROM centres c JOIN market_zip_centres z
      ON abs(z.latitude - c.lat0) < c.max_miles / 60.0 AND abs(z.longitude - c.lon0) < c.max_miles / 40.0
)
SELECT '{client_name}' AS client_name, m.area_type, m.area_name, m.area_order, m.chosen, m.client_location_key,
       m.zip_code, array_to_string(list_transform(string_split(lower(p.city), ' '),
           lambda w: upper(w[1]) || w[2:]), ' ') AS city, p.state, m.latitude, m.longitude,
       round(m.distance_miles, 2) AS distance_miles
FROM measured m LEFT JOIN places p USING (zip_code)
WHERE m.distance_miles <= m.max_miles;

-- Households by income band per zip code, for every zip code in an area (American Community Survey B19001).
CREATE OR REPLACE TABLE {gold}.fact_household_income AS
SELECT '{client_name}' AS client_name, zip_code, acs_column, CAST(households AS INTEGER) AS households
FROM (UNPIVOT (SELECT a.* FROM read_parquet('{acs_file}') a
               WHERE a.zip_code IN (SELECT zip_code FROM {gold}.fact_market_area_zip))
      ON COLUMNS('B19001_E.*') INTO NAME acs_column VALUE households);

-- Potential customers per zip code: businesses by industry per year (ZIP Code Business Patterns) and
-- households by income (American Community Survey). is_current marks the counts the reports use.
CREATE OR REPLACE TABLE {gold}.fact_target_market_count AS
WITH zips AS (SELECT DISTINCT zip_code FROM {gold}.fact_market_area_zip),
attrs AS (SELECT * FROM {gold}.dim_target_market_attribute)
SELECT '{client_name}' AS client_name, b.zip_code, a.attribute_key, CAST(b.year AS INTEGER) AS year,
       CAST(b.businesses AS INTEGER) AS count, b.year = {zbp_year} AS is_current
FROM read_parquet('{zbp_file}') b
JOIN zips z USING (zip_code)
JOIN attrs a ON a.source = 'ZIP Code Business Patterns' AND a.code = b.naics
UNION ALL
SELECT '{client_name}', h.zip_code, CAST(v.attribute_key AS INTEGER), CAST(v.year AS INTEGER),
       CAST(sum(h.households) AS INTEGER), true
FROM {gold}.fact_household_income h
JOIN (VALUES {acs_values}) AS v(attribute_key, acs_column, year) USING (acs_column)
GROUP BY h.zip_code, v.attribute_key, v.year;

-- Competitors per zip code and year (ZIP Code Business Patterns, 4-digit industry), around each client location.
CREATE OR REPLACE TABLE {gold}.fact_competitor_count AS
SELECT '{client_name}' AS client_name, b.zip_code, b.year, b.naics, b.businesses
FROM read_parquet('{zbp_file}') b
JOIN (SELECT DISTINCT zip_code FROM {gold}.fact_market_area_zip WHERE area_type = 'Client location') z USING (zip_code)
WHERE b.naics = '{zbp_naics}';

-- Published industry figures used by the reports: competitors by type in the metro area (Economic Census),
-- sales by business size in the state (Statistics of US Businesses), and the food hub survey.
CREATE OR REPLACE TABLE {gold}.ref_industry_figure AS
SELECT '{client_name}' AS client_name, 'Competitors' AS figure_group, e.naics AS code,
       t.official_name AS label, '2022 Economic Census' AS source, e.geo_label AS geography,
       e.businesses, e.sales, e.employees, e.naics = '{closest_naics}' AS is_closest,
       CAST(t.type_order AS INTEGER) AS figure_order
FROM read_parquet('{ec_file}') e
JOIN (VALUES {competitor_types}) AS t(type_order, naics, official_name) USING (naics)
WHERE e.geo_id = '{metro_geo_id}'
UNION ALL
SELECT '{client_name}', 'Business size', s.size_code, c.label, 'Statistics of US Businesses 2022', s.state_name,
       s.firms, s.sales, NULL, true, CAST(c.class_order AS INTEGER)
FROM read_parquet('{susb_file}') s
JOIN (VALUES {size_class_values}) AS c(class_order, size_code, label) USING (size_code)
WHERE s.state_code = '{state_code}' AND s.naics = '{closest_naics}'
UNION ALL
SELECT '{client_name}', 'Food hub survey', key, label, source, 'United States', 1, value, NULL, false,
       CAST(figure_order AS INTEGER)
FROM (VALUES {survey_values}) AS f(figure_order, key, label, source, value);

-- Household spending a year by income (BLS Consumer Expenditure Surveys), per ACS income band.
CREATE OR REPLACE TABLE {gold}.ref_household_spending AS
SELECT '{client_name}' AS client_name, bls_class, acs_column,
       CAST(food_at_home AS DOUBLE) AS food_at_home, CAST(fruits_and_vegetables AS DOUBLE) AS fruits_and_vegetables
FROM (VALUES {spending_values}) AS s(bls_class, acs_column, food_at_home, fruits_and_vegetables);

-- Partner types from the client config (market.partners): strategic partners serve the same customers with
-- complementary products; acquisition partners are businesses the client could buy.
CREATE OR REPLACE TABLE {gold}.dim_partner_type AS
SELECT '{client_name}' AS client_name, CAST(partner_type_key AS INTEGER) AS partner_type_key, partner_kind,
       naics, official_name
FROM (VALUES {partner_types_values}) AS t(partner_type_key, partner_kind, naics, official_name)
WHERE partner_type_key > 0;

-- Partner candidates per zip code inside each client location's radius (ZIP Code Business Patterns, latest year).
CREATE OR REPLACE TABLE {gold}.fact_partner_count AS
SELECT '{client_name}' AS client_name, b.zip_code, t.partner_type_key, CAST(b.year AS INTEGER) AS year,
       CAST(b.businesses AS INTEGER) AS businesses
FROM read_parquet('{zbp_file}') b
JOIN {gold}.dim_partner_type t ON t.naics = b.naics
WHERE b.year = {zbp_year}
  AND b.zip_code IN (SELECT zip_code FROM {gold}.fact_market_area_zip WHERE area_type = 'Client location');

-- Who lives in each zip code area (American Community Survey): for personas.
CREATE OR REPLACE TABLE {gold}.fact_zip_profile AS
SELECT '{client_name}' AS client_name, a.*
FROM read_parquet('{acs_profile_file}') a
WHERE a.zip_code IN (SELECT DISTINCT zip_code FROM {gold}.fact_market_area_zip);

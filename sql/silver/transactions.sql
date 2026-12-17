-- Silver: one clean table, only rows that passed every reject check.
-- Placeholders: {silver_table}, {ops}, {run_id}, {client_name}
CREATE OR REPLACE TABLE {silver_table} AS
WITH kept AS (
    SELECT s.*
    FROM staged AS s
    WHERE NOT EXISTS (
        SELECT 1 FROM {ops}.dq_rejected_rows AS r
        WHERE r.run_id = '{run_id}' AND r.source_file = s.source_file
          AND r.file_row_number = s.file_row_number)
),
addressed AS (
    SELECT k.*,
        -- Split "123 Main St Apt. 4" / "... Suite 300" into line 1 and line 2.
        CASE WHEN regexp_matches(k.street, '^(.*?)\s+((Apt\.|Suite|Unit)\s+\S+)$')
             THEN regexp_extract(k.street, '^(.*?)\s+((Apt\.|Suite|Unit)\s+\S+)$', 1)
             ELSE NULLIF(k.street, '') END AS address_1,
        CASE WHEN regexp_matches(k.street, '^(.*?)\s+((Apt\.|Suite|Unit)\s+\S+)$')
             THEN regexp_extract(k.street, '^(.*?)\s+((Apt\.|Suite|Unit)\s+\S+)$', 2) END AS address_2
    FROM kept AS k
)
SELECT
    '{client_name}'                                  AS client_name,
    cl.client_location,
    cl.client_address,
    cl.client_latitude,
    cl.client_longitude,
    a.customer_id,
    a.customer_name,
    a.customer_segment,
    a.customer_type,
    a.address_1,
    a.address_2,
    a.zipcode,
    a.city,
    a.state,
    concat_ws(', ', a.address_1, a.address_2, a.city, a.state || ' ' || a.zipcode) AS analytic_address,
    z.latitude,
    z.longitude,
    CASE WHEN z.latitude IS NOT NULL THEN 'zip' ELSE 'none' END AS geocode_level,
    a.invoice_id                                     AS invoice_number,
    a.project_id,
    a.line_id,
    a.invoice_date,
    a.product_service_category,
    a.product_service_sub_category,
    a.revenue,
    a.quantity
FROM addressed AS a
JOIN client_locations AS cl ON cl.client_location_id = a.client_location_id
LEFT JOIN zip_centroids AS z ON z.zipcode = a.zipcode
ORDER BY a.invoice_date, a.invoice_id, a.line_id;

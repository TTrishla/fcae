-- Bronze -> typed, trimmed rows. One row per bronze row; nothing dropped here.
-- Placeholders: {bronze_table}, {channel_case}, {customer_type}, {project_id}
CREATE OR REPLACE TEMP VIEW staged AS
SELECT
    b._source_file                                   AS source_file,
    b._file_row_number                               AS file_row_number,
    b._source_system                                 AS source_system,
    b._row_hash                                      AS row_hash,
    ROW_NUMBER() OVER (PARTITION BY b._row_hash, b._source_system
                       ORDER BY b._source_file, b._file_row_number) AS dup_rank,
    trim(b.invoice_id)                               AS invoice_id,
    {project_id}                                     AS project_id,
    trim(b.line_id)                                  AS line_id_text,
    TRY_CAST(trim(b.line_id) AS INTEGER)             AS line_id,
    trim(b.invoice_date)                             AS invoice_date_text,
    TRY_CAST(trim(b.invoice_date) AS DATE)           AS invoice_date,
    trim(b.customer_id)                              AS customer_id,
    trim(b.customer_name)                            AS customer_name,
    {channel_case}                                   AS customer_segment,
    {customer_type}                                  AS customer_type,
    trim(b.client_location_id)                       AS client_location_id,
    trim(b.quantity)                                 AS quantity_text,
    TRY_CAST(trim(b.quantity) AS INTEGER)            AS quantity,
    trim(b.amount)                                   AS amount_text,
    TRY_CAST(trim(b.amount) AS DECIMAL(12, 2))       AS revenue,
    NULLIF(trim(b.original_invoice_id), '')          AS original_invoice_id,
    trim(b.category)                                 AS product_service_category,
    trim(b.sub_category)                             AS product_service_sub_category,
    -- Delivery address is where the customer is served; billing is the fallback.
    CASE WHEN NULLIF(trim(b.delivery_zip), '') IS NOT NULL THEN 'delivery' ELSE 'billing' END AS address_source,
    CASE WHEN NULLIF(trim(b.delivery_zip), '') IS NOT NULL THEN trim(b.delivery_street) ELSE trim(b.billing_street) END AS street,
    CASE WHEN NULLIF(trim(b.delivery_zip), '') IS NOT NULL THEN trim(b.delivery_city)   ELSE trim(b.billing_city)   END AS city,
    CASE WHEN NULLIF(trim(b.delivery_zip), '') IS NOT NULL THEN trim(b.delivery_state)  ELSE trim(b.billing_state)  END AS state,
    CASE WHEN NULLIF(trim(b.delivery_zip), '') IS NOT NULL THEN trim(b.delivery_zip)    ELSE trim(b.billing_zip)    END AS zipcode,
    -- Any business value that had leading/trailing spaces in the raw text.
    (b.invoice_id <> trim(b.invoice_id) OR b.customer_id <> trim(b.customer_id)
        OR b.customer_name <> trim(b.customer_name) OR b.category <> trim(b.category)
        OR b.sub_category <> trim(b.sub_category) OR b.delivery_street <> trim(b.delivery_street)
        OR b.amount <> trim(b.amount))               AS had_whitespace
FROM {bronze_table} AS b;

-- Zip code centers from the Census Gazetteer.
CREATE OR REPLACE TEMP VIEW zip_centroids AS
SELECT trim(GEOID) AS zipcode,
       TRY_CAST(trim(INTPTLAT) AS DOUBLE)  AS latitude,
       TRY_CAST(trim(INTPTLONG) AS DOUBLE) AS longitude
FROM read_csv('{zcta_file}', delim = '\t', header = true, all_varchar = true);

-- The client's own locations, from the client config.
CREATE OR REPLACE TEMP VIEW client_locations AS
SELECT l.*, z.latitude AS client_latitude, z.longitude AS client_longitude
FROM (VALUES {client_locations_values})
     AS l(client_location_id, client_location, location_type, client_address, client_zip)
LEFT JOIN zip_centroids AS z ON z.zipcode = l.client_zip;

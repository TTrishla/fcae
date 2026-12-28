-- Bronze -> staged lines: every bronze line, trimmed and typed, matched to its places, with the rules it breaks.
-- Placeholders: {bronze_table}, {segment}, {customer_type}, {project_id}, {zcta_file}, {client_locations_values},
-- {problems}

-- Zip code center points from the Census Gazetteer.
CREATE OR REPLACE TEMP VIEW zip_centers AS
SELECT trim(GEOID) AS zipcode, TRY_CAST(trim(INTPTLAT) AS DOUBLE) AS latitude, TRY_CAST(trim(INTPTLONG) AS DOUBLE) AS longitude
FROM read_csv('{zcta_file}', delim = '\t', header = true, all_varchar = true);

CREATE OR REPLACE TEMP TABLE staged_lines AS
WITH typed AS (
    SELECT
        b._source_file AS source_file, b._file_row_number AS file_row_number,
        row_number() OVER (PARTITION BY b._source_system, b._row_hash ORDER BY b._source_file, b._file_row_number)
                                                       AS copy_number,
        trim(b.invoice_id)                             AS invoice_id,
        trim(b.line_id)                                AS line_id_text,
        TRY_CAST(line_id_text AS INTEGER)              AS line_id,
        trim(b.invoice_date)                           AS invoice_date_text,
        TRY_CAST(invoice_date_text AS DATE)            AS invoice_date,
        trim(b.quantity)                               AS quantity_text,
        TRY_CAST(quantity_text AS INTEGER)             AS quantity,
        trim(b.amount)                                 AS amount_text,
        TRY_CAST(amount_text AS DECIMAL(12, 2))        AS revenue,
        nullif(trim(b.original_invoice_id), '')        AS original_invoice_id,
        coalesce(trim(b.original_invoice_id), '') <> '' AS is_refund,
        {project_id}                                   AS project_id,
        trim(b.customer_id)                            AS customer_id,
        trim(b.customer_name)                          AS customer_name,
        {segment}                                      AS customer_segment,
        {customer_type}                                AS customer_type,
        trim(b.category)                               AS product_service_category,
        trim(b.sub_category)                           AS product_service_sub_category,
        trim(b.client_location_id)                     AS client_location_id,
        -- Where the customer is served: the delivery address, or billing when delivery has no zip code.
        CASE WHEN coalesce(trim(b.delivery_zip), '') = ''
             THEN struct_pack(origin := 'billing',  street := trim(b.billing_street),  city := trim(b.billing_city),
                              state := trim(b.billing_state),  zip := trim(b.billing_zip))
             ELSE struct_pack(origin := 'delivery', street := trim(b.delivery_street), city := trim(b.delivery_city),
                              state := trim(b.delivery_state), zip := trim(b.delivery_zip)) END AS place,
        list_contains(list_transform([b.invoice_id, b.customer_id, b.customer_name, b.category, b.sub_category,
                                      b.delivery_street, b.amount], lambda v: v <> trim(v)), true) AS had_outer_spaces
    FROM {bronze_table} AS b
),
locations AS (   -- the client's own locations, from the client config
    SELECT l.*, z.latitude AS client_latitude, z.longitude AS client_longitude
    FROM (VALUES {client_locations_values})
         AS l(client_location_id, client_location, location_type, client_address, client_zip)
    LEFT JOIN zip_centers AS z ON z.zipcode = l.client_zip
),
matched AS (
    SELECT t.* EXCLUDE (place), t.place.origin AS address_source, t.place.street AS street, t.place.city AS city,
           t.place.state AS state, t.place.zip AS zipcode, z.latitude, z.longitude,
           l.client_location, l.client_address, l.client_latitude, l.client_longitude,
           t.original_invoice_id IN (SELECT invoice_id FROM typed WHERE invoice_id IS NOT NULL) AS original_invoice_found
    FROM typed AS t
    LEFT JOIN locations AS l USING (client_location_id)
    LEFT JOIN zip_centers AS z ON z.zipcode = t.place.zip
)
SELECT *, {problems} AS problems FROM matched;

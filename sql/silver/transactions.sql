-- Staged lines -> the rule results and the silver table (only lines that broke no reject rule).
-- Placeholders: {silver_table}, {ops}, {run_id}, {client_name}, {rules_values}
CREATE OR REPLACE TEMP VIEW line_rules AS
SELECT * FROM (VALUES {rules_values}) AS r(rule_order, check_name, action, outcome, description);

CREATE OR REPLACE TEMP VIEW broken_rules AS
SELECT r.*, s.source_file, s.file_row_number, s.invoice_id, s.line_id_text
FROM (SELECT *, unnest(problems) AS check_name FROM staged_lines) AS s JOIN line_rules AS r USING (check_name);

INSERT INTO {ops}.dq_rejected_rows
SELECT '{run_id}', '{client_name}', check_name, source_file, file_row_number, invoice_id, line_id_text
FROM broken_rules WHERE action = 'reject'
ORDER BY rule_order, source_file, file_row_number;

-- checked_at rises with the rule's order, so reports list the rules in that order.
INSERT INTO {ops}.dq_results
SELECT '{run_id}', '{client_name}', r.check_name, r.action, count(b.check_name),
       CASE WHEN count(b.check_name) = 0 THEN 'pass' ELSE r.outcome END, r.description,
       CAST(now() AT TIME ZONE 'UTC' AS TIMESTAMP) + to_microseconds(r.rule_order)
FROM line_rules AS r LEFT JOIN broken_rules AS b USING (check_name)
GROUP BY r.rule_order, r.check_name, r.action, r.outcome, r.description
ORDER BY r.rule_order;

CREATE OR REPLACE TABLE {silver_table} AS
WITH accepted AS (
    -- "123 Main St Apt. 4": the unit at the end is the second address line.
    SELECT *, nullif(regexp_extract(street, '\s((Apt\.|Suite|Unit)\s+\S+)$', 1), '') AS unit
    FROM staged_lines
    WHERE NOT list_has_any(problems, (SELECT list(check_name) FROM line_rules WHERE action = 'reject'))
),
addressed AS (
    SELECT *, nullif(CASE WHEN unit IS NULL THEN street
                          ELSE rtrim(left(street, length(street) - length(unit))) END, '') AS address_1,
           unit AS address_2
    FROM accepted
)
SELECT
    '{client_name}' AS client_name,
    client_location, client_address, client_latitude, client_longitude,
    customer_id, customer_name, customer_segment, customer_type,
    address_1, address_2, zipcode, city, state,
    concat_ws(', ', address_1, address_2, city, state || ' ' || zipcode) AS analytic_address,
    latitude, longitude, CASE WHEN latitude IS NULL THEN 'none' ELSE 'zip' END AS geocode_level,
    invoice_id AS invoice_number, project_id, line_id, invoice_date,
    product_service_category, product_service_sub_category,
    revenue, quantity
FROM addressed
ORDER BY invoice_date, invoice_number, line_id;

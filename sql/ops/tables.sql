-- One schema per layer, and the tables that record what each run did.
-- Placeholders: {bronze}, {silver}, {gold}, {ops}
CREATE SCHEMA IF NOT EXISTS {bronze};
CREATE SCHEMA IF NOT EXISTS {silver};
CREATE SCHEMA IF NOT EXISTS {gold};
CREATE SCHEMA IF NOT EXISTS {ops};

-- One row per step of a run: a file loaded, or a layer built.
CREATE TABLE IF NOT EXISTS {ops}.run_log (
    run_id        VARCHAR,
    pipeline      VARCHAR,
    client_name   VARCHAR,
    source_system VARCHAR,
    source_file   VARCHAR,
    started_at    TIMESTAMP,
    ended_at      TIMESTAMP,
    status        VARCHAR,   -- success | skipped | failed
    rows_in       BIGINT,
    rows_loaded   BIGINT,
    error_message VARCHAR
);

-- Files already in bronze, known by their content.
CREATE TABLE IF NOT EXISTS {ops}.loaded_files (
    client_name   VARCHAR,
    source_system VARCHAR,
    source_file   VARCHAR,
    file_sha256   VARCHAR,
    batch_id      VARCHAR,
    run_id        VARCHAR,
    rows_loaded   BIGINT,
    loaded_at     TIMESTAMP
);

-- The outcome of every data quality rule in every run.
CREATE TABLE IF NOT EXISTS {ops}.dq_results (
    run_id        VARCHAR,
    client_name   VARCHAR,
    check_name    VARCHAR,
    action        VARCHAR,   -- reject | warn | fix
    rows_affected BIGINT,
    status        VARCHAR,   -- pass | rejected | warning | fixed
    description   VARCHAR,
    checked_at    TIMESTAMP
);

-- Lines kept out of silver, one row per line and rule.
CREATE TABLE IF NOT EXISTS {ops}.dq_rejected_rows (
    run_id          VARCHAR,
    client_name     VARCHAR,
    check_name      VARCHAR,
    source_file     VARCHAR,
    file_row_number BIGINT,
    invoice_id      VARCHAR,
    line_id         VARCHAR
);

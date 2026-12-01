// Cube configuration: an in-memory DuckDB that reads the client's gold layer from Parquet.
// FCAE_GOLD_DIR points at data/exports/<database>/gold (set in semantic/.env).
const fs = require('fs');
const path = require('path');
const { DuckDBDriver } = require('@cubejs-backend/duckdb-driver');

function goldInitSql() {
  const dir = process.env.FCAE_GOLD_DIR;
  if (!dir) throw new Error('FCAE_GOLD_DIR is not set (see semantic/README.md)');
  const abs = path.resolve(__dirname, dir);
  const files = fs.readdirSync(abs).filter((f) => f.endsWith('.parquet'));
  if (!files.length) throw new Error(`No gold Parquet files in ${abs}: run make gold first`);
  const views = files.map((f) => {
    const table = path.basename(f, '.parquet');
    const file = path.join(abs, f).replace(/'/g, "''");
    return `CREATE OR REPLACE VIEW gold.${table} AS SELECT * FROM read_parquet('${file}');`;
  });
  return ['CREATE SCHEMA IF NOT EXISTS gold;', ...views].join('\n');
}

module.exports = {
  driverFactory: () => new DuckDBDriver({ initSql: goldInitSql() }),
};

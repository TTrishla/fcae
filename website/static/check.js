// "Check your data" on the public website: the same checks as pipelines/check/upload.py, run in the
// visitor's browser with DuckDB-WASM. The file is never uploaded. The SQL comes from data/check_plan.json
// (written by website/static_site.py from upload.browser_plan), so both versions run identical checks.
import * as duckdb from "{{DUCKDB_WASM}}";

const here = (path) => new URL(path, import.meta.url).href;  // this file is in assets/, the data in data/
let ready = null;

async function start() {
  const bundle = await duckdb.selectBundle(duckdb.getJsDelivrBundles());
  const workerUrl = URL.createObjectURL(
    new Blob([`importScripts("${bundle.mainWorker}");`], { type: "text/javascript" }));
  const db = new duckdb.AsyncDuckDB(new duckdb.ConsoleLogger(duckdb.LogLevel.WARNING), new Worker(workerUrl));
  await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
  URL.revokeObjectURL(workerUrl);
  const [plan, zips] = await Promise.all([
    fetch(here("../data/check_plan.json")).then((r) => r.json()),
    fetch(here("../data/zips.txt")).then((r) => r.text()),
  ]);
  await db.registerFileText("zips.txt", zips);
  const con = await db.connect();
  await con.query("CREATE TABLE zips AS SELECT trim(zipcode) AS zipcode FROM read_csv('zips.txt', header = true, all_varchar = true)");
  await con.close();
  return { db, plan };
}

// Same rule as clean_name in upload.py.
const cleanName = (name) => name.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
const quote = (name) => '"' + name.replaceAll('"', '""') + '"';

// One row of text values: avoids BigInt, DECIMAL and DATE conversions in the browser.
async function firstRow(con, sql) {
  const table = await con.query(`WITH q AS (${sql}) SELECT COLUMNS(*)::VARCHAR FROM q`);
  return Object.values(table.toArray()[0].toJSON());
}

export async function check(file) {
  ready = ready || start();
  const { db, plan } = await ready;
  if (file && file.size > plan.max_megabytes * 1024 * 1024) {
    return { status: "too_large", message: `The file is larger than ${plan.max_megabytes} MB.` };
  }
  const text = file ? await file.text() : await fetch(here("../data/sample_upload.csv")).then((r) => r.text());
  if (!text.trim()) return { status: "error", message: "The file is empty." };
  await db.registerFileText("upload.csv", text);
  const con = await db.connect();
  try {
    for (const t of ["lines", "up", "raw"]) await con.query(`DROP TABLE IF EXISTS ${t}`);
    try {
      await con.query("CREATE TABLE raw AS SELECT * FROM read_csv('upload.csv', all_varchar = true, header = true, sample_size = -1)");
    } catch (err) {
      return { status: "unreadable", message: "The file could not be read as CSV: " + String(err.message).slice(0, 200) };
    }
    const names = {};
    for (const row of (await con.query("DESCRIBE raw")).toArray()) names[cleanName(row.toJSON().column_name)] = row.toJSON().column_name;
    const missing = plan.required.filter((c) => !(c in names));
    if (missing.length) {
      return { status: "missing_columns", missing, found: Object.keys(names).sort(),
               message: "Some required columns are missing." };
    }
    // Every template column; one the file lacks is NULL, so it never fails a check.
    const all = [...plan.required, ...plan.optional];
    const present = all.filter((c) => c in names);
    await con.query("CREATE TABLE up AS SELECT " +
      all.map((c) => (c in names ? `${quote(names[c])} AS ${c}` : `CAST(NULL AS VARCHAR) AS ${c}`)).join(", ") + " FROM raw");
    await con.query(plan.lines_sql);
    const checks = [];
    for (const c of plan.checks) {
      if (!c.needs.every((n) => present.includes(n))) continue;
      const rows = Number((await firstRow(con, c.sql))[0]);
      checks.push({ check: c.check, label: c.label, severity: c.severity, rows, status: rows === 0 ? "pass" : c.severity });
    }
    const [lines, customers, first, last, revenue, refunds] = await firstRow(con, plan.summary_sql);
    const categories = present.includes("product_category") ? Number((await firstRow(con, plan.categories_sql))[0]) : null;
    const blockers = checks.filter((c) => c.severity === "blocker").reduce((n, c) => n + c.rows, 0);
    return {
      status: blockers === 0 ? "ready" : "needs_work",
      summary: { lines: Number(lines), customers: Number(customers), first_date: first, last_date: last,
                 revenue: Number(revenue || 0), refund_lines: Number(refunds), categories },
      checks,
      optional_missing: plan.optional.filter((c) => !present.includes(c)),
    };
  } finally {
    for (const t of ["lines", "up", "raw"]) await con.query(`DROP TABLE IF EXISTS ${t}`);
    await con.close();
    await db.dropFile("upload.csv");
  }
}

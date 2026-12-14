// Website check in a real browser (headless Chrome): every page, link, button, chart and filter value.
//
//   node scripts/check_website.mjs http://localhost:3001/          public (static) site preview
//   node scripts/check_website.mjs http://localhost:3000/ --local  local site (Superset dashboards embedded)
//
// Pages are found by following the menu, tabs and Back / Next links from the start address. On each page:
// no script errors and no failed requests; every link answers (internal pages 200, #anchors exist); the
// buttons do what they say (Pause / Play, the sample upload check); every chart, table, map and number
// draws with data, for every value of every filter (public site) or inside the embedded dashboard
// (local site; its filters are checked by reporting/superset/check_dashboards.py). Exit code 1 on any problem.
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [start, ...flags] = process.argv.slice(2);
if (!start) { console.error("usage: node scripts/check_website.mjs <start address> [--local]"); process.exit(2); }
const LOCAL = flags.includes("--local");
const CHROME = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const PORT = 9400 + Math.floor(Math.random() * 400);
const root = new URL(start);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const problems = [];
const problem = (page, what) => { problems.push(`${page}: ${what}`); console.log(`  ✗ ${what}`); };

// ---------- Chrome over the DevTools protocol
const profile = mkdtempSync(join(tmpdir(), "fcae-check-"));
const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PORT}`, "--hide-scrollbars",
  `--user-data-dir=${profile}`, "--window-size=1280,900", "about:blank"], { stdio: "ignore" });
let tabs;
for (let i = 0; i < 80 && !tabs?.length; i++) {
  try { tabs = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json(); } catch { await sleep(250); }
}
const ws = new WebSocket(tabs.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let nextId = 0;
const pending = {};
const events = [];
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending[m.id]) { pending[m.id](m); delete pending[m.id]; } else if (m.method) events.push(m);
};
const send = (method, params = {}, ms = 60000) => new Promise((resolve, reject) => {
  const id = ++nextId;
  const timer = setTimeout(() => { delete pending[id]; reject(new Error(`${method}: no answer in ${ms / 1000} s`)); }, ms);
  pending[id] = (m) => { clearTimeout(timer); m.error ? reject(new Error(`${method}: ${m.error.message}`)) : resolve(m.result); };
  ws.send(JSON.stringify({ id, method, params }));
});
const withinTime = (promise, ms, what) => Promise.race([promise,
  new Promise((_, reject) => setTimeout(() => reject(new Error(`${what} took over ${ms / 1000} s`)), ms))]);
const evaluate = async (expression, contextId) => {
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, contextId });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
};
await send("Page.enable"); await send("DOM.enable"); await send("Runtime.enable"); await send("Network.enable"); await send("Log.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });

async function open(url, settle = 2500) {
  events.length = 0;
  await send("Page.navigate", { url });
  for (let i = 0; i < 60; i++) { if (events.some((e) => e.method === "Page.loadEventFired")) break; await sleep(250); }
  await sleep(settle);
}

function pageErrors() {
  const out = [];
  for (const e of events) {
    if (e.method === "Runtime.exceptionThrown") out.push("script error: " + (e.params.exceptionDetails.exception?.description || e.params.exceptionDetails.text).split("\n")[0]);
    if (e.method === "Log.entryAdded" && e.params.entry.level === "error" && !/favicon/.test(e.params.entry.url || ""))
      out.push("console: " + e.params.entry.text.slice(0, 160) + (e.params.entry.url ? ` (${e.params.entry.url})` : ""));
    if (e.method === "Network.responseReceived" && e.params.response.status >= 400 && !/favicon/.test(e.params.response.url))
      out.push(`request failed: ${e.params.response.status} ${e.params.response.url}`);
    if (e.method === "Network.loadingFailed" && !e.params.canceled && e.params.errorText !== "net::ERR_ABORTED")
      out.push(`request failed: ${e.params.errorText}`);
  }
  // Known Superset quirk, not the website: leaving a dashboard opened a second time, Superset tries to save its
  // colours (PUT .../colors) and the read-only guest role is refused. Nothing changes on screen. Only the
  // story round trips open a dashboard twice, so drop that one refusal and the rejected promise it leaves.
  const colours = out.some((o) => /\/dashboard\/\d+\/colors\?mark_updated/.test(o));
  return [...new Set(out.filter((o) => !/\/dashboard\/\d+\/colors\?mark_updated/.test(o) && !(colours && o === "script error: Response")))];
}

// ---------- checks
const LINKS = `[...document.querySelectorAll('a[href]')].map(a => ({href: a.getAttribute('href'), abs: a.href, text: (a.innerText || a.getAttribute('aria-label') || '').trim().slice(0, 40)}))`;

async function checkLinks(page, seen) {
  const links = await evaluate(LINKS);
  const found = [];
  for (const l of links) {
    if (l.href === "#") continue;  // map zoom buttons and other script-driven links
    if (l.href.startsWith("#")) {
      const ok = await evaluate(`!!document.getElementById(${JSON.stringify(l.href.slice(1))})`);
      if (!ok) problem(page, `link "${l.text}" points to missing ${l.href}`);
      continue;
    }
    const u = new URL(l.abs);
    if (u.origin === root.origin && u.pathname.startsWith(root.pathname)) {
      const key = u.origin + u.pathname;
      if (!seen.has(key)) {
        const r = await fetch(key).catch((e) => ({ status: String(e) }));
        seen.set(key, r.status);
        if (r.status === 200 && !/\.(csv|js|json|txt)$/.test(u.pathname)) found.push(key);
      }
      if (seen.get(key) !== 200) problem(page, `link "${l.text}" → ${u.pathname} answers ${seen.get(key)}`);
    } else if (u.protocol === "https:" && !seen.has(u.href)) {
      const r = await fetch(u.href, { method: "GET", redirect: "follow" }).catch((e) => ({ status: String(e.cause?.code || e) }));
      seen.set(u.href, r.status);
      if (!(r.status >= 200 && r.status < 400)) problem(page, `outside link "${l.text}" → ${u.href} answers ${r.status}`);
    }
  }
  return found;
}

// A drawn report cell: a number, table rows, a chart canvas or map markers; never "No data".
const CELLS = `(() => [...document.querySelectorAll('#report .r-card')].map((card, i) => {
  const t = card.innerText.trim();
  const kpi = card.querySelector('.r-kpi');
  return {i, title: card.dataset.key + (card.querySelector('h4') ? ' "' + card.querySelector('h4').innerText.slice(0, 40) + '"' : ''),
    nodata: /No data for this selection/.test(t), kpi: kpi ? kpi.innerText.trim() : null,
    rows: card.querySelectorAll('tbody tr').length, canvas: card.querySelectorAll('canvas, svg').length,
    markers: card.querySelectorAll('.leaflet-interactive').length, text: t.length,
    raw: (t.match(/\\b[a-z]+_[a-z0-9_]+\\b/) || [''])[0],
    isTable: !!card.querySelector('table'), isMap: !!card.querySelector('.leaflet-container'),
    isChart: !!card.querySelector('[_echarts_instance_]')};
}))()`;

function judge(page, cells, where) {
  let bad = 0;
  for (const c of cells) {
    const name = `${c.title || "card " + (c.i + 1)}${where}`;
    let why = "";
    if (c.nodata) why = "shows No data";
    else if (c.kpi !== null && (c.kpi === "–" || c.kpi === "")) why = "number is empty";
    else if (c.isTable && c.rows === 0) why = "table has no rows";
    else if (c.isMap && c.markers === 0) why = "map has no points";
    else if (c.isChart && c.canvas === 0) why = "chart did not draw";
    else if (!c.isTable && !c.isMap && !c.isChart && c.kpi === null && c.text < 20) why = "nothing drawn";
    else if (c.raw) why = `shows a raw column name (${c.raw})`;
    if (why) { problem(page, `${name}: ${why}`); bad++; }
  }
  return bad;
}

async function checkStaticReport(page) {
  for (let i = 0; i < 40; i++) { if (await evaluate(`document.querySelectorAll('#report .r-card').length > 0 || /could not load/.test(document.body.innerText)`)) break; await sleep(250); }
  if (await evaluate(`/could not load/.test(document.body.innerText)`)) return problem(page, "the report could not load");
  await sleep(1200);
  const cells = await evaluate(CELLS);
  judge(page, cells, "");
  const filters = await evaluate(`[...document.querySelectorAll('#report .r-filters select')].map((s, i) => ({i, label: s.parentElement.firstChild.textContent, options: [...s.options].map(o => o.value), value: s.value}))`);
  let combos = 0;
  for (const f of filters) {
    for (const v of f.options) {
      await evaluate(`(() => { const s = document.querySelectorAll('#report .r-filters select')[${f.i}]; s.value = ${JSON.stringify(v)}; s.dispatchEvent(new Event('change')); })()`);
      await sleep(700);
      judge(page, await evaluate(CELLS), ` [${f.label} = ${v}]`);
      combos++;
    }
    await evaluate(`(() => { const s = document.querySelectorAll('#report .r-filters select')[${f.i}]; s.value = ${JSON.stringify(f.value)}; s.dispatchEvent(new Event('change')); })()`);
    await sleep(400);
  }
  console.log(`  ${cells.length} charts and numbers; ${filters.length} filter(s), ${combos} value(s) tried`);
}

async function checkEmbeddedDashboard(page) {
  // The dashboard is in an iframe from Superset: read it through its own execution context.
  let ctx = null;
  for (let i = 0; i < 60 && !ctx; i++) {
    const tree = await send("Page.getFrameTree");
    const child = (tree.frameTree.childFrames || []).map((c) => c.frame).find((f) => /embedded/.test(f.url));
    if (child) ctx = (await send("Page.createIsolatedWorld", { frameId: child.id, worldName: "check" })).executionContextId;
    else await sleep(500);
  }
  if (!ctx) return problem(page, "the dashboard did not load (no Superset frame)");
  // Superset draws a chart when it scrolls into view: scroll the page down in steps.
  const height = await evaluate("document.body.scrollHeight");
  for (let y = 0; y < height; y += 500) { await evaluate(`window.scrollTo(0, ${y})`); await sleep(900); }
  await sleep(4000);
  const charts = await evaluate(`(() => [...document.querySelectorAll('.dashboard-component-chart-holder')].filter(h => h.querySelector('.chart-slice')).map(h => ({
      title: (h.querySelector('.header-title, [data-test="editable-title"], .editable-title')?.innerText || '').trim().slice(0, 50),
      error: !!h.querySelector('.alert-danger, [role="alert"]') || /Unexpected error|No results were returned|Error:/.test(h.innerText),
      drawn: h.querySelectorAll('canvas, svg, table, .big-number, .header-line, .markdown-container, .deckgl-overlay, iframe').length > 0,
      loading: !!h.querySelector('.loading, [aria-label="Loading"]'),
      nodata: /^\\s*No (data|results)/m.test(h.querySelector('.dashboard-chart')?.innerText || ''),
      tiny: [...h.querySelectorAll('.header-line')].some(e => parseFloat(getComputedStyle(e).fontSize) < 22),
      raw: ((h.querySelector('.dashboard-chart')?.innerText || '').match(/\\b[a-z]+_[a-z0-9_]+\\b/) || [''])[0],
      text: h.innerText.slice(0, 80)})))()`, ctx);
  if (!charts.length) return problem(page, "the dashboard has no charts");  // text blocks are not charts
  for (const c of charts) {
    const name = c.title || c.text.split("\n")[0] || "chart";
    if (c.error) problem(page, `${name}: shows an error (${c.text.replace(/\n/g, " ").slice(0, 70)})`);
    else if (c.loading) problem(page, `${name}: still loading after scrolling`);
    else if (!c.drawn) problem(page, `${name}: nothing drawn`);
    if (c.nodata) problem(page, `${name}: shows No data`);
    if (c.tiny) problem(page, `${name}: the number is too small to read`);
    if (c.raw) problem(page, `${name}: shows a raw column name (${c.raw})`);
  }
  console.log(`  ${charts.length} dashboard charts`);
}

async function checkStory(page) {
  const play = await evaluate(`(async () => {
    const b = document.getElementById('play'); if (!b) return 'no Pause / Play button';
    const before = b.textContent; b.click(); await new Promise(r => setTimeout(r, 300));
    const after = b.textContent; b.click(); await new Promise(r => setTimeout(r, 300));
    return before !== after ? '' : 'Pause / Play does not change';
  })()`);
  if (play) problem(page, play);
  // Pause, jump to each chapter and check its pieces show; the counters reach their numbers.
  await evaluate(`document.getElementById('play').textContent.includes('Pause') && document.getElementById('play').click()`);
  const scenes = await evaluate(`[...document.querySelectorAll('.scene')].map(s => s.id)`);
  for (const id of scenes) {
    await evaluate(`(() => { const s = document.getElementById('${id}'); scrollTo(0, s.offsetTop + 0.95 * Math.max(0, s.offsetHeight - innerHeight)); dispatchEvent(new Event('scroll')); })()`);
    await sleep(1300);
    const r = await evaluate(`(() => { const s = document.getElementById('${id}');
      const shown = s.querySelectorAll('[data-at].on').length, all = s.querySelectorAll('[data-at]').length;
      const zero = [...s.querySelectorAll('.count')].filter(c => c.closest('.on') && /^\\D*0\\D*$/.test(c.textContent)).length;
      return {shown, all, zero}; })()`);
    if (r.all && r.shown === 0) problem(page, `scene ${id}: nothing appears`);
    if (r.zero) problem(page, `scene ${id}: ${r.zero} counter(s) stay at 0`);
  }
  // Once the visitor has reached the end, every scene stays as its final picture: scrolling up and down
  // changes nothing (no piece appears or hides, nothing moves, every counter shows its number).
  await evaluate(`(() => { scrollTo(0, document.documentElement.scrollHeight); dispatchEvent(new Event('scroll')); })()`);
  await sleep(1500);
  const look = (id) => evaluate(`(() => { const s = document.getElementById('${id}');
    return [...s.querySelectorAll('[data-at]')].map(e => e.classList.contains('on') ? 1 : 0).join('') + '|' + getComputedStyle(s).getPropertyValue('--p').trim()
      + '|' + [...s.querySelectorAll('.count')].map(c => c.textContent).join(','); })()`);
  for (const id of scenes) {
    const seen = [];
    for (const at of [0.9, 0.1, 0.5]) {
      await evaluate(`(() => { const s = document.getElementById('${id}'); scrollTo(0, s.offsetTop + ${at} * Math.max(0, s.offsetHeight - innerHeight)); dispatchEvent(new Event('scroll')); })()`);
      await sleep(400);
      seen.push(await look(id));
    }
    if (new Set(seen).size > 1) problem(page, `scene ${id}: changes when scrolled back after the end (${seen.join(" / ")})`);
    const [, prog, counts] = seen[0].split("|");
    if (prog !== "1") problem(page, `scene ${id}: not at its final picture after the end (progress ${prog})`);
    if (counts.split(",").some((c) => c && /^\D*0\D*$/.test(c))) problem(page, `scene ${id}: a counter shows 0 after the end (${counts})`);
  }
  // Play at the end starts the story again, with its animations.
  await evaluate(`(() => { scrollTo(0, document.documentElement.scrollHeight); dispatchEvent(new Event('scroll')); })()`);
  await sleep(500);
  await evaluate(`document.getElementById('play').click()`);
  await sleep(800);
  const again = await evaluate(`(() => { const b = document.getElementById('play'); const r = {y: scrollY, played: document.querySelectorAll('.scene.played').length}; b.click(); return r; })()`);
  if (again.y > 2000 || again.played > 2) problem(page, `Play at the end does not start the story again (at ${again.y}, ${again.played} scenes still fixed)`);
  console.log(`  story: ${scenes.length} scenes, Pause / Play, still after the end, Play starts again`);
}

// Chapters 2 and 3: every "See the chart" link opens its report with "Back to the story", and that link
// lands on the next scene (and the story plays on from there, not from the top).
async function checkStoryRoundTrip(page, home) {
  const links = await evaluate(`[...document.querySelectorAll('.chartlink')].map(a => ({abs: a.href, text: a.innerText.trim(), back: a.dataset.story, scene: a.closest('.scene').id}))`);
  if (!links.length) return problem(page, "no See the chart links in the story");
  for (const l of links) {
    await open(l.abs, LOCAL ? 8000 : 1500);  // let an embedded dashboard finish loading, as a visitor would
    const r = await evaluate(`(() => { const a = document.getElementById('story-back');
      return a ? {shown: !a.hidden && a.offsetHeight > 0, href: a.href, text: a.innerText} : null; })()`);
    if (!r || !r.shown) { problem(page, `scene ${l.scene} "${l.text}": the report shows no Back to the story`); continue; }
    if (!r.href.endsWith("#" + l.back)) problem(page, `scene ${l.scene} "${l.text}": Back to the story goes to ${r.href}, not #${l.back}`);
    const tabs = await evaluate(`[...document.querySelectorAll('.tabs a, .flow a')].map(a => a.href)`);  // still offered on the next tab
    if (tabs.length) {
      await open(tabs[tabs.length - 1], LOCAL ? 8000 : 800);
      if (!(await evaluate(`!document.getElementById('story-back').hidden`))) problem(page, `scene ${l.scene} "${l.text}": Back to the story is lost on the next page`);
    }
    await open(r.href, 2600);
    const at = await evaluate(`(() => { const s = document.getElementById('${l.back}'); return {y: scrollY, top: s.offsetTop, bottom: s.offsetTop + s.offsetHeight}; })()`);
    if (!(at.y >= at.top - 5 && at.y < at.bottom)) problem(page, `scene ${l.scene} "${l.text}": back on Home at ${at.y}, not on scene ${l.back} (${at.top} to ${at.bottom})`);
    if (await evaluate(`!!sessionStorage.getItem('fcaeStory')`)) problem(page, "Home does not forget the report it came back from");
    for (const e of pageErrors()) problem(page, `round trip via ${l.text}: ${e}`);
  }
  // A report opened from the menu (not from the story) offers no way back to the story.
  await open(links[0].abs.split("?")[0], LOCAL ? 8000 : 800);
  if (await evaluate(`!document.getElementById('story-back').hidden`)) problem(page, "Back to the story shows on a report not opened from the story");
  await open(home, 1500);  // leave the last dashboard before the next page's checks start
  console.log(`  story: ${links.length} chart links, each there and back`);
}

// Two files for "Check my file": a good one, and one missing required columns (must explain, not break).
const GOOD = "invoice_number,line_id,invoice_date,customer_id,customer_type,zipcode,product_category,revenue,quantity\n"
  + Array.from({ length: 30 }, (_, i) => `INV-${1000 + i},1,2024-0${1 + (i % 9)}-1${i % 9},C-${100 + (i % 12)},${i % 3 ? "b2c" : "b2b"},44113,Produce,${20 + i}.50,${1 + (i % 4)}`).join("\n") + "\n";
const BROKEN = "customer,amount\nA,10\nB,20\n";

async function uploadFile(name, content) {
  const path = join(profile, name);
  writeFileSync(path, content);
  await evaluate(`(() => { document.getElementById('result').hidden = true; document.getElementById('result-body').innerHTML = ''; })()`);
  const { root: doc } = await send("DOM.getDocument");
  const { nodeId } = await send("DOM.querySelector", { nodeId: doc.nodeId, selector: "#file" });
  await send("DOM.setFileInputFiles", { nodeId, files: [path] });
  await evaluate(`document.querySelector('#upload button[type=submit]').click()`);
  for (let i = 0; i < 80; i++) { if (await evaluate(`!document.getElementById('result').hidden && document.getElementById('result-body').innerText.length > 20`)) break; await sleep(500); }
  return evaluate(`document.getElementById('result').hidden ? '' : document.getElementById('result-body').innerText`);
}

async function checkUpload(page) {
  if (!(await evaluate(`!!document.getElementById('sample')`))) return;
  const good = await uploadFile("good.csv", GOOD);
  if (!good) problem(page, "Check my file (good file): no result");
  else if (/could not run/i.test(good)) problem(page, `Check my file (good file) failed: ${good.slice(0, 100)}`);
  const broken = await uploadFile("broken.csv", BROKEN);
  if (!broken) problem(page, "Check my file (file missing columns): no message");
  else if (!/invoice_number|missing|required/i.test(broken)) problem(page, `Check my file (file missing columns) does not say what is missing: ${broken.slice(0, 100)}`);
  console.log("  upload: good file and broken file checked");
  await evaluate(`document.getElementById('sample').click()`);
  for (let i = 0; i < 80; i++) { if (await evaluate(`!document.getElementById('result').hidden && document.getElementById('result-body').innerText.length > 20`)) break; await sleep(500); }
  const text = await evaluate(`document.getElementById('result').hidden ? '' : document.getElementById('result-body').innerText`);
  if (!text) return problem(page, "the sample check showed no result");
  if (/could not run|error/i.test(text)) problem(page, `the sample check failed: ${text.slice(0, 100)}`);
  const next = await evaluate(`!document.getElementById('next').hidden`);
  if (!next) problem(page, "after the check, the next step cards stay hidden");
  console.log("  upload: sample file checked");
}

// ---------- crawl
const seen = new Map([[root.origin + root.pathname, 200]]);
const queue = [root.origin + root.pathname];
const done = new Set();
while (queue.length) {
  const url = queue.shift();
  if (done.has(url)) continue;
  done.add(url);
  const page = url.slice(root.origin.length) || "/";
  console.log(page);
  await open(url, LOCAL ? 4000 : 2500);
  try {
    await withinTime((async () => {
      if (await evaluate(`!!document.querySelector('.scene')`)) await checkStory(page);
      if (await evaluate(`!!document.getElementById('report')`)) await checkStaticReport(page);
      if (await evaluate(`!!document.getElementById('dashboard')`)) await checkEmbeddedDashboard(page);
      await checkUpload(page);
    })(), 240000, "the page checks");
    for (const next of await checkLinks(page, seen)) if (!done.has(next)) queue.push(next);
    if (await evaluate(`!!document.querySelector('.scene')`)) await withinTime(checkStoryRoundTrip(page, url), 240000, "the story round trips");
  } catch (err) {
    problem(page, `check stopped: ${err.message.split("\n")[0]}`);
  }
  for (const e of pageErrors()) problem(page, e);
}

ws.close(); chrome.kill(); await sleep(500);
try { rmSync(profile, { recursive: true, force: true }); } catch { /* Chrome may still be closing */ }
console.log(`\n${done.size} pages checked. ${problems.length ? problems.length + " problem(s):" : "No problems."}`);
problems.forEach((p) => console.log("  - " + p));
process.exit(problems.length ? 1 : 0);

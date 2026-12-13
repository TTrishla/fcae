// FCAE public website: draws a report page from data/<slug>.json (written by website/static_site.py).
// Every number in that file was answered by Cube; this script only shows it: it never adds, divides or ranks.
// Charts: ECharts (lines, bars). Maps: Leaflet on OpenStreetMap tiles. Tables and cards: plain HTML.
(function () {
  "use strict";
  const BLUE = "#1D4ED8", DEEP = "#1E3A8A", RED = "#991B1B", MUTED = "#5B6270", LINE = "#E3E6EB";
  const YEAR_COLOURS = { "Year 1": "#A9CBF5", "Year 2": "#0EA5E9", "Year 3": "#1D4ED8" };
  const SCALE = ["#DBEAFE", "#93C5FD", "#3B82F6", "#1D4ED8", "#1E3A8A"];  // light to dark: fewer to more
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  const num = (v, digits) => Number(v).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const FORMATS = {
    money: (v) => Number(v).toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 }),
    int: (v) => num(v, 0), d1: (v) => num(v, 1), d2: (v) => num(v, 2), pct: (v) => num(v, 0) + "%",
    p2: (v) => num(v, 2) + "%", p3: (v) => num(v, 3) + "%", p4: (v) => num(v, 4) + "%",
    spct: (v) => (Number(v) > 0 ? "+" : "") + num(v, 0) + "%", sp1: (v) => (Number(v) > 0 ? "+" : "") + num(v, 1) + "%",
    mm: (v) => "$" + num(Number(v) / 1e6, 2) + "M",
  };
  const DASHED = ["#991B1B", "#5B6270"];  // reference lines (benchmark, goal): dashed, not blue
  const show = (v, fmt) => (v === null || v === undefined || v === "" ? "–" : (FORMATS[fmt] || String)(v));
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const css = `
    .report { display: flex; flex-direction: column; gap: 16px; }
    .r-filters { display: flex; gap: 16px; flex-wrap: wrap; align-items: end; background: #fff; border: 1px solid ${LINE}; border-radius: 10px; padding: 14px 18px; }
    .r-filters label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; font-weight: 600; color: ${MUTED}; }
    .r-filters select { font: inherit; font-size: 14px; min-height: 40px; padding: 0 10px; border: 1px solid #C9CED6; border-radius: 8px; background: #fff; color: #16181D; min-width: 160px; }
    .r-row { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 16px; align-items: stretch; }
    .r-cell { min-width: 0; }
    .r-card { background: #fff; border: 1px solid ${LINE}; border-radius: 10px; padding: 18px 20px; height: 100%; display: flex; flex-direction: column; gap: 10px; }
    .r-text { padding: 10px 2px 0; }
    .r-text h3 { margin: 0; color: ${RED}; font-size: 17px; }
    .r-text p, .r-card .r-sub { margin: 2px 0 0; color: ${MUTED}; font-size: 13px; }
    .r-card h4 { margin: 0; font-size: 14px; color: ${MUTED}; font-weight: 600; }
    .r-kpi { font-size: 30px; font-weight: 700; color: ${DEEP}; font-variant-numeric: tabular-nums; line-height: 1.1; }
    .r-chart, .r-map { width: 100%; flex: none; }
    .r-map { border-radius: 8px; z-index: 0; }
    .r-table { overflow-x: auto; }
    .r-table td.r-bar { background-repeat: no-repeat; background-size: var(--w) 70%; background-position: left center; background-image: linear-gradient(#DBEAFE, #DBEAFE); }
    .r-legend { display: flex; gap: 10px; flex-wrap: wrap; font-size: 12px; color: ${MUTED}; align-items: center; }
    .r-legend i { display: inline-block; width: 14px; height: 14px; border-radius: 3px; margin-right: 4px; vertical-align: -2px; }
    @media (max-width: 900px) { .r-cell { grid-column: span 12 !important; } }
  `;

  function table(columns, rows, opts) {
    const max = {};
    columns.filter((c) => c.bar).forEach((c) => { max[c.key] = Math.max(0, ...rows.map((r) => Number(r[c.key]) || 0)); });
    const head = columns.map((c) => `<th${c.format ? ' class="num"' : ""} scope="col">${esc(c.label)}</th>`).join("");
    const body = rows.map((r) => "<tr>" + columns.map((c, i) => {
      let v = r[c.key];
      if (!c.format) {
        v = opts.upper === c.key ? String(v).toUpperCase() : v;
        return i === 0 ? `<th scope="row" style="font-weight:600;color:#16181D;border-bottom:1px solid ${LINE}">${esc(v)}</th>` : `<td>${esc(v)}</td>`;
      }
      const bar = c.bar && max[c.key] > 0 ? ` class="num r-bar" style="--w:${Math.max(0, (100 * Number(v)) / max[c.key])}%"` : ' class="num"';
      return `<td${bar}>${esc(show(v, c.format))}</td>`;
    }).join("") + "</tr>").join("");
    return `<div class="r-table"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }

  // Draw functions: (body element, chart settings, data entry {rows, totals}, cell) -> optional cleanup.
  const DRAW = {
    kpi(el, c, d) {
      const v = d.rows[0] ? d.rows[0][c.value] : null;
      el.innerHTML = `<div class="r-kpi">${esc(show(v == null && c.zero ? 0 : v, c.format))}</div><p class="r-sub">${esc(c.subtitle)}</p>`;
    },
    table(el, c, d) { el.innerHTML = table(c.columns, d.rows, c); },
    // A persona in words: rows of {persona_name, heading, body} in order; c.intro hides the name.
    profile(el, c, d) {
      const name = c.intro || !d.rows[0] ? "" : `<h3 style="margin:0 0 4px;color:${RED};font-size:21px">${esc(d.rows[0].persona_name)}</h3>`;
      el.innerHTML = name + d.rows.map((r) => `<h4 style="margin:14px 0 3px;color:${DEEP};font-size:12px;letter-spacing:.05em;text-transform:uppercase">${esc(r.heading)}</h4>`
        + `<p style="margin:0;font-size:16px;line-height:1.6;color:#16181D">${esc(r.body)}</p>`).join("");
    },
    pivot(el, c, d) {
      const cols = c.col_order || [...new Set((d.totals || d.rows).map((r) => r[c.cols]))].sort();
      const order = (v) => (c.row_order.indexOf(v) < 0 ? 99 : c.row_order.indexOf(v));
      const names = [...new Set(d.rows.map((r) => r[c.rows]))].sort((a, b) => order(a) - order(b) || String(a).localeCompare(b));
      const cell = Object.fromEntries(d.rows.map((r) => [r[c.rows] + "|" + r[c.cols], r[c.value]]));
      const top = Math.max(1, ...d.rows.map((r) => Number(r[c.value]) || 0));
      const shade = (v) => {  // darker blue = more customers
        const t = Math.max(0, Math.min(1, (Number(v) || 0) / top));
        const idx = Math.min(SCALE.length - 1, Math.floor(t * SCALE.length));
        return `background:${SCALE[idx]};color:${idx >= 2 ? "#fff" : "#16181D"}`;
      };
      const head = `<th scope="col">${esc(c.rows_label)}</th>` + cols.map((y) => `<th class="num" scope="col">${esc(y)}</th>`).join("");
      const body = names.map((n) => `<tr><th scope="row" style="font-weight:600;color:#16181D;border-bottom:1px solid ${LINE}">${esc(n)}</th>` +
        cols.map((y) => { const v = cell[n + "|" + y]; return `<td class="num" style="${v == null ? "" : shade(v)}">${esc(show(v ?? 0, c.format))}</td>`; }).join("") + "</tr>").join("");
      if (!d.totals) {
        el.innerHTML = `<div class="r-table"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
        return;
      }
      const total = Object.fromEntries(d.totals.map((r) => [r[c.cols], r[c.value]]));
      const foot = `<tr><th scope="row" style="border-top:2px solid ${LINE}">Total</th>` + cols.map((y) => `<td class="num" style="font-weight:700;border-top:2px solid ${LINE}">${esc(show(total[y], c.format))}</td>`).join("") + "</tr>";
      el.innerHTML = `<div class="r-table"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody><tfoot>${foot}</tfoot></table></div>`;
    },
    line(el, c, d) {
      const years = [...new Set(d.rows.map((r) => r[c.series]))].sort();
      const series = years.map((y) => ({
        name: y, type: "line", symbolSize: 6, lineStyle: { width: 2.5 }, itemStyle: { color: YEAR_COLOURS[y] || BLUE },
        data: MONTHS.map((_, m) => { const r = d.rows.find((x) => x[c.series] === y && Number(String(x[c.x]).slice(5, 7)) - 1 === m); return r ? r[c.value] : null; }),
      }));
      return echart(el, c, { legend: { top: 0 }, tooltip: { trigger: "axis", valueFormatter: (v) => show(v, c.format) },
        grid: { left: 8, right: 16, top: 40, bottom: 8, containLabel: true },
        xAxis: { type: "category", data: MONTHS, axisLine: { lineStyle: { color: LINE } }, axisLabel: { color: MUTED } },
        yAxis: { type: "value", axisLabel: { color: MUTED, formatter: (v) => show(v, c.format) }, splitLine: { lineStyle: { color: LINE } } },
        series });
    },
    hbar(el, c, d) {
      const rows = [...d.rows].sort((a, b) => a[c.value] - b[c.value]);  // largest at the top
      return echart(el, c, { tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v) => show(v, c.format) },
        grid: { left: 8, right: 70, top: 8, bottom: 8, containLabel: true },
        xAxis: { type: "value", axisLabel: { color: MUTED, formatter: (v) => show(v, c.format) }, splitLine: { lineStyle: { color: LINE } } },
        yAxis: { type: "category", data: rows.map((r) => r[c.x]), axisLabel: { color: "#16181D" }, axisLine: { lineStyle: { color: LINE } } },
        series: [{ type: "bar", data: rows.map((r) => r[c.value]), itemStyle: { color: BLUE, borderRadius: [0, 4, 4, 0] },
                   label: { show: true, position: "right", formatter: (p) => show(p.value, c.format), color: "#16181D" } }] });
    },
    // Several measures over categories in query order (c.values: [[measure, label]]); every series after
    // the first is a dashed reference line (for example the average benchmark or the goal).
    lines(el, c, d) {
      const xs = d.rows.map((r) => r[c.x]);
      const series = c.values.map(([m, label], i) => ({
        name: label, type: "line", symbolSize: i ? 0 : 7, data: d.rows.map((r) => r[m]),
        lineStyle: { width: 2.5, type: i ? "dashed" : "solid" }, itemStyle: { color: i ? DASHED[(i - 1) % DASHED.length] : BLUE },
        label: { show: !i, position: "top", formatter: (p) => show(p.value, c.format), color: "#16181D" },
      }));
      return echart(el, c, { legend: { top: 0 }, tooltip: { trigger: "axis", valueFormatter: (v) => show(v, c.format) },
        grid: { left: 8, right: 16, top: 40, bottom: 8, containLabel: true },
        xAxis: { type: "category", data: xs, axisLine: { lineStyle: { color: LINE } }, axisLabel: { color: "#16181D", interval: 0 } },
        yAxis: { type: "value", axisLabel: { color: MUTED, formatter: (v) => show(v, c.format) }, splitLine: { lineStyle: { color: LINE } } },
        series });
    },
    // Columns side by side: one colour per measure (c.values: [measure, label]), x in query order.
    bars(el, c, d) {
      const colours = [SCALE[4], SCALE[2], SCALE[1]];
      const series = c.values.map(([m, label], i) => ({
        name: label, type: "bar", barMaxWidth: 70, data: d.rows.map((r) => r[m]),
        itemStyle: { color: colours[i % colours.length], borderRadius: [4, 4, 0, 0] },
        label: { show: true, position: "top", formatter: (p) => show(p.value, c.format), color: "#16181D" },
      }));
      return echart(el, c, { legend: { top: 0 }, tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v) => show(v, c.format) },
        grid: { left: 8, right: 16, top: 40, bottom: 8, containLabel: true },
        xAxis: { type: "category", data: d.rows.map((r) => (c.upper === c.x ? String(r[c.x]).toUpperCase() : r[c.x])), axisLine: { lineStyle: { color: LINE } }, axisLabel: { color: "#16181D", interval: 0 } },
        yAxis: { type: "value", axisLabel: { color: MUTED, formatter: (v) => show(v, c.format) }, splitLine: { lineStyle: { color: LINE } } },
        series });
    },
    // Stacked columns: one stack per x (query order), one colour per series value.
    stack(el, c, d) {
      const xs = [...new Set(d.rows.map((r) => r[c.x]))];
      const names = [...new Set(d.rows.map((r) => r[c.series]))];
      const colours = [BLUE, "#60A5FA", "#0EA5E9", "#A9CBF5"];
      const series = names.map((n, i) => ({
        name: n, type: "bar", stack: "all", barMaxWidth: 90, itemStyle: { color: colours[i % colours.length] },
        data: xs.map((x) => { const r = d.rows.find((y) => y[c.x] === x && y[c.series] === n); return r ? r[c.value] : null; }),
        label: { show: true, formatter: (p) => show(p.value, c.format), color: i ? "#16181D" : "#fff" },
      }));
      return echart(el, c, { legend: { top: 0 }, tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v) => show(v, c.format) },
        grid: { left: 8, right: 16, top: 40, bottom: 8, containLabel: true },
        xAxis: { type: "category", data: xs, axisLabel: { color: "#16181D", interval: 0 }, axisLine: { lineStyle: { color: LINE } } },
        yAxis: { type: "value", axisLabel: { color: MUTED, formatter: (v) => show(v, c.format) }, splitLine: { lineStyle: { color: LINE } } },
        series });
    },
    vbar(el, c, d) {
      return echart(el, c, { tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v) => show(v, c.format) },
        grid: { left: 8, right: 16, top: 28, bottom: 8, containLabel: true },
        xAxis: { type: "category", data: d.rows.map((r) => r[c.x]), axisLabel: { color: "#16181D", interval: 0, width: Math.max(60, (el.clientWidth || 600) / Math.max(1, d.rows.length) - 8), overflow: "break" }, axisLine: { lineStyle: { color: LINE } } },
        yAxis: { type: "value", axisLabel: { color: MUTED, formatter: (v) => show(v, c.format) }, splitLine: { lineStyle: { color: LINE } } },
        series: [{ type: "bar", barMaxWidth: 90, data: d.rows.map((r) => r[c.value]), itemStyle: { color: BLUE, borderRadius: [4, 4, 0, 0] },
                   label: { show: true, position: "top", formatter: (p) => show(p.value, c.format), color: "#16181D" } }] });
    },
    // One pin per row. Optional: c.shade (a measure: darker = more), c.colour_by (a category with c.colours),
    // c.label (the column for the tooltip title; default zip code, city and state).
    pins(el, c, d, cell) {
      const map = leaflet(el, c);
      const points = d.rows.filter((r) => r.latitude != null && r.longitude != null);
      const top = Math.max(1, ...points.map((r) => Number(r[c.shade]) || 0));
      const fill = (r) => {
        if (c.colour_by) return (c.colours || {})[r[c.colour_by]] || "#C9CED6";
        if (c.shade) return SCALE[Math.min(SCALE.length - 1, Math.floor(((Number(r[c.shade]) || 0) / top) * SCALE.length))];
        return BLUE;
      };
      const title = (r) => (c.label ? `<strong>${esc(r[c.label])}</strong>` : `<strong>${esc(r.zip_code)}</strong> · ${esc(r.city)}, ${esc(r.state)}`)
        + (c.colour_by ? `<br>${esc(r[c.colour_by])}` : "");
      const layer = L.featureGroup(points.map((r) => L.circleMarker([Number(r.latitude), Number(r.longitude)], {
        radius: 8, color: "#fff", weight: 1.5, fillColor: fill(r), fillOpacity: 0.9,
      }).bindTooltip(title(r) + "<br>" +
        c.measures.map(([m, label, fmt]) => `${esc(label)}: <strong>${esc(show(r[m], fmt))}</strong>`).join("<br>")))).addTo(map);
      if (points.length) fit(map, layer, { padding: [30, 30], maxZoom: 12 });
      if (!c.colour_by || !cell) return () => map.remove();
      const legend = document.createElement("div");
      legend.className = "r-legend";
      legend.innerHTML = Object.entries(c.colours).map(([k, col]) => `<span><i style="background:${col}"></i>${esc(k)}</span>`).join("");
      cell.appendChild(legend);
      return () => { map.remove(); legend.remove(); };
    },
    rings(el, c, d, cell) {
      const map = leaflet(el, c);
      const values = d.rows.map((r) => Number(r[c.value])).filter((v) => !Number.isNaN(v));
      const lo = Math.min(...values), hi = Math.max(...values);
      const bucket = (v) => (hi > lo ? Math.min(SCALE.length - 1, Math.floor(((v - lo) / (hi - lo)) * SCALE.length)) : SCALE.length - 1);
      const layer = L.geoJSON({ type: "FeatureCollection", features: d.rows.map((r) => ({
        type: "Feature", properties: r, geometry: { type: "Polygon", coordinates: JSON.parse(r.ring_polygon) } })) }, {
        style: (f) => ({ color: "#fff", weight: 2, fillColor: SCALE[bucket(Number(f.properties[c.value]))], fillOpacity: 0.7 }),
        onEachFeature: (f, l) => l.bindTooltip(`<strong>${esc(f.properties.band_label)}</strong><br>${esc(c.value_label)}: <strong>${esc(show(f.properties[c.value], c.format))}</strong>`, { sticky: true }),
      }).addTo(map);
      if (d.rows.length) fit(map, layer, { padding: [10, 10] });
      const legend = document.createElement("div");
      legend.className = "r-legend";
      legend.innerHTML = `${esc(c.value_label)}:` + SCALE.map((col, i) => {
        const a = lo + ((hi - lo) * i) / SCALE.length, b = lo + ((hi - lo) * (i + 1)) / SCALE.length;
        return `<span><i style="background:${col}"></i>${esc(show(a, c.format))}–${esc(show(b, c.format))}</span>`;
      }).join("");
      cell.appendChild(legend);
      return () => { map.remove(); legend.remove(); };
    },
  };

  function echart(el, c, option) {
    el.style.height = (c.height || 360) + "px";
    el.className = "r-chart";
    const chart = echarts.init(el, null, { renderer: "svg" });
    chart.setOption({ textStyle: { fontFamily: "Inter, system-ui, sans-serif" }, animation: false, ...option });
    el.setAttribute("role", "img");
    el.setAttribute("aria-label", c.title || c.key);
    const resize = () => chart.resize();
    window.addEventListener("resize", resize);
    return () => { window.removeEventListener("resize", resize); chart.dispose(); };
  }

  // Measure the map box once the page has laid out, then zoom to the data.
  function fit(map, layer, opts) {
    const go = () => { map.invalidateSize(); map.fitBounds(layer.getBounds(), opts); };
    go();
    requestAnimationFrame(go);
  }

  function leaflet(el, c) {
    el.style.height = (c.height || 500) + "px";
    el.className = "r-map";
    const map = L.map(el, { scrollWheelZoom: true });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    return map;
  }

  // Resolve once a stylesheet has loaded (maps measure their box with Leaflet's CSS in place).
  const stylesheet = (href) => new Promise((resolve) => {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    link.onload = link.onerror = resolve;
    document.head.appendChild(link);
  });

  window.fcaeReport = async function (url, leafletCss) {
    const root = document.getElementById("report");
    let report;
    try {
      if (leafletCss) await stylesheet(leafletCss);
      const resp = await fetch(url);
      if (!resp.ok) throw new Error(resp.status + " " + resp.statusText);
      report = await resp.json();
    } catch (err) {
      document.getElementById("status").innerHTML = "<strong>The report could not load.</strong> (" + esc(err.message) + ")";
      return;
    }
    const style = document.createElement("style");
    style.textContent = css;
    document.head.appendChild(style);
    root.innerHTML = "";
    const state = Object.fromEntries(report.filters.map((f) => [f.id, f.default]));

    if (report.filters.length) {
      const bar = document.createElement("div");
      bar.className = "r-filters";
      bar.setAttribute("role", "group");
      bar.setAttribute("aria-label", "Filters");
      report.filters.forEach((f) => {
        const label = document.createElement("label");
        label.textContent = f.label;
        const select = document.createElement("select");
        f.options.forEach(([value, text]) => select.add(new Option(text, value, false, value === f.default)));
        select.addEventListener("change", () => { state[f.id] = select.value; drawAll(); });
        label.appendChild(select);
        bar.appendChild(label);
      });
      root.appendChild(bar);
    }

    const cells = [];
    report.rows.forEach((row) => {
      const line = document.createElement("div");
      line.className = "r-row";
      row.forEach((c) => {
        const cell = document.createElement("div");
        cell.className = "r-cell";
        cell.style.gridColumn = `span ${c.width || 12}`;
        if (c.type === "text") {
          cell.innerHTML = `<div class="r-text">${c.title ? `<h3>${esc(c.title)}</h3>` : ""}${c.note ? `<p>${esc(c.note)}</p>` : ""}</div>`;
        } else {
          const card = document.createElement("div");
          card.className = "r-card";
          card.dataset.key = c.key;
          if (c.title) card.innerHTML = `<h4>${esc(c.title)}</h4>`;
          const body = document.createElement("div");
          card.appendChild(body);
          cell.appendChild(card);
          cells.push({ c, body, card, cleanup: null });
        }
        line.appendChild(cell);
      });
      root.appendChild(line);
    });

    function drawAll() {
      cells.forEach((x) => {
        if (x.cleanup) x.cleanup();
        x.body.innerHTML = "";
        x.body.removeAttribute("style");
        const key = x.c.filters.map((f) => `${f}=${state[f]}`).join("|");
        const entry = report.data[x.c.key][key];
        if (!entry) { x.body.innerHTML = '<p class="r-sub">No data for this selection.</p>'; x.cleanup = null; return; }
        x.cleanup = DRAW[x.c.type](x.body, x.c, entry, x.card) || null;
      });
    }
    drawAll();
  };
})();

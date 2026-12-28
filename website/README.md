# FCAE website (local)

The FCAE website flow: home, check your data, Data Foundation, Customer Atlas (three pages), Industry
Analysis (four pages) and Expansion Blueprint (two pages). Report pages embed Superset dashboards on this computer; the public copy on GitHub Pages draws
the same charts without Superset (see *Public website* below).

Wireframe of every page: https://claude.ai/artifact/51VJzKsv8KyiFnu9z44qkN

## Open the website (every day)

1. Open a terminal and go to the project folder:
   ```
   cd ~/fcae_consulting
   ```
2. Start everything (Cube, Superset and the website):
   ```
   make up
   ```
   Wait for `website started (port 3000)`. The browser opens **http://localhost:3000** by itself.
   If it doesn't, open that address yourself.
3. When you are done, stop everything:
   ```
   make down
   ```

If the page says *"The dashboard could not load"*, run `make down`, then `make up` again.
Still failing? Look at the logs: `.run/cube.log`, `.run/superset.log`, `.run/website.log`.

| Address | What it is |
| --- | --- |
| http://localhost:3000 | The website (what clients see) |
| http://localhost:8088 | Superset, to edit dashboards (login in `reporting/superset/.env`) |
| http://localhost:4000 | Cube playground, to check the semantic model |

## Set up on a new computer (once)

```
make setup semantic-setup superset-setup website-setup   # install everything
make foodhub                                             # data: raw -> bronze -> silver -> gold
make up                                                  # start (the page shows an error until the next line)
make superset-cube superset-embed superset-reports  # connect Superset to Cube, embed role, build every dashboard
```

## Pages

In order (Back / Next on each page follow it):

| Address | What it shows | Built by |
| --- | --- | --- |
| `/` | Home: what FCAE does, the three products, how it works | `website/pages/home.html` |
| `/check` | Check your data: upload a CSV (or try the food hub sample) and get the instant data check | `website/pages/check.html`, `pipelines/check/upload.py` |
| `/data-foundation` | What Data Foundation did to the data, every data check, then the Data Foundation Summary dashboard | gold export (`make gold`) + `make superset-dashboard` |
| `/customer-atlas` | Customer Atlas summary: customers, repeat / one-time, status, B2B / B2C, buying pattern | `make superset-summary` |
| `/customer-atlas/where` | Where customers are: map and top 10 zip codes, cities or states | `make superset-atlas` |
| `/customer-atlas/radius` | Operating radius: distances, density by distance band, revenue by band, reach | `make superset-radius` |
| `/industry` | Industry Analysis: your competitors (count, trend, heatmap, size by type) | dashboard `industry-competitors` (`make superset-industry`) |
| `/industry/standard` | Industry standard: what a business like yours makes, gap in dollars | dashboard `industry-standard` |
| `/industry/share` | Your share of the market (B2B wholesale, B2C household spending) | dashboard `industry-share` |
| `/industry/penetration` | Penetration by zip code, benchmark levels, distance bands, potential | dashboard `industry-penetration` |
| `/expansion` | Expansion Blueprint: goal and candidate cities | dashboard `expansion-goal` (`make superset-expansion`) |
| `/expansion/path` | 5-year path: per-city coverage × level heatmaps, year by year, what it takes | dashboard `expansion-path` |
| `/analyst` | Growth Analyst: ask a question, get a ranked plan with the figure behind each step (local site only; needs a Gemini API key, see the main README) | `ai/growth_analyst/`, `website/pages/analyst.html` |

The upload check reads the file in DuckDB, returns the summary and deletes the file: nothing is stored.
Its columns and size limit are in `config/pipeline.yaml` (`upload_check`). The Data Foundation numbers
and the sample upload file are written by `make gold` to `data/exports/<database>/website/` (never committed).

## Add a new page

Every page uses one layout, `website/layout.html` (header, menu, tabs, Back / Next).

1. **Content**: put the page body in `website/pages/<name>.html`. **Dashboard**: build it in Superset from
   code (a script in `reporting/superset/`, like `build_atlas_radius.py`, using `publish()` so it can be
   rebuilt and is allowed to embed on `localhost:3000`).
2. **Add the page** to `PAGES` in `website/server.py`, in flow order: address, menu label (or a `group`
   and `tab`), title, step, description, and `body` and/or dashboard `slug` and frame `height`.
   The menu, tabs, Back / Next and the guest-token allow-list follow from it.
3. `make down` then `make up`, and open the new address.

## How it fits together

```
browser (localhost:3000) --asks for a guest token--> website/server.py --logs in--> Superset
browser <--dashboard in a frame-- Superset (localhost:8088) --MEASURE(...)--> Cube --> gold Parquet
```

- `server.py` serves only the pages in `PAGES`, the files listed in `STATIC`, `/api/guest-token` and
  `POST /api/check` (the upload check, size-limited).
- Guest tokens last 5 minutes (the page renews them), open only the dashboards of the pages in `PAGES`,
  and use the read-only Superset role "FCAE Embedded".
- Superset lets only `localhost:3000` show its dashboards in a frame (`WEBSITE_ORIGINS` in
  `reporting/superset/superset_config.py`).

## Public website (free, GitHub Pages)

**https://ttrishla.github.io/fcae/** — the same pages, for anyone, with nothing running on a server.

- **Report pages:** `website/static_site.py` asks Cube (REST API) for every chart of the four dashboards and
  every filter value, and writes the answers to `data/<slug>.json`. `website/static/reports.js` draws them in
  the browser (ECharts, and Leaflet maps on OpenStreetMap). The browser only shows numbers: it never adds,
  divides or ranks them. The chart list mirrors the Superset builders in `reporting/superset/`: change a
  dashboard there, change `REPORTS` in `static_site.py` too.
- **Check your data:** runs in the visitor's browser with DuckDB-WASM (`website/static/check.js`); the file is
  never uploaded. Its SQL comes from `pipelines/check/upload.py` (`browser_plan`), so both versions run the same
  checks (a test proves they agree).
- **Publishing:** every push to `main` runs `.github/workflows/pages.yml`: synthetic data → gold → tests → Cube →
  `make site` → GitHub Pages. No data is committed. Settings and library versions: `static_site` in
  `config/pipeline.yaml`.

Look at it on this computer before pushing (Cube running, `make semantic`):

```
make site-preview      # builds into .run/site-preview and serves http://localhost:3001
```

Once (repo owner): GitHub → the repo → **Settings → Pages → Build and deployment → Source: GitHub Actions**.

Superset stays the tool for building and editing dashboards on this computer; the public site does not need it.
A client-facing version with real data would need a login and a server: not now (synthetic data only).

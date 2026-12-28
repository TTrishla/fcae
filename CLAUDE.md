# FCAE: project context for Claude Code

## What this is

FCAE (Foundation, Customer Atlas, Expansion) is a product I am building. It turns a small business's customer transactions into a ranked growth plan with dollar figures. Three products:

1. **Data Foundation:** cleans and completes client data (data check, customer key, location, categories).
2. **Customer Atlas + Market Insight:** who the customers are, penetration by zip code against the target market, benchmark against the client's own best zip codes.
3. **Expansion Blueprint:** where to grow, what each area is worth, a 5-year view.

This repo is the product: pipelines, SQL, ML, the AI layer, API, docs and website. Right now we are building an end-to-end working model **locally on synthetic data**. It moves to Microsoft Fabric later, at scale.

## Principles

- **Data engineering computes every number.** The AI layer (ML, RAG, LangGraph agents, MCP) comes later and sits on top of the gold tables. AI never computes a metric.
- **Local first:** Python + DuckDB. Keep SQL as standard as possible so it ports to Fabric.
- **Medallion layers:** raw → bronze → silver → gold.
- **Synthetic data only.** Never real client data. Never secrets in the repo.
- **Reproducible:** generators are seeded. Data files are generated, never committed.
- **Multi-client:** one config file per client; every silver and gold table carries `client_name` (no `client_id` column).

## Repo layout

Create a folder only in the step that first needs it. No empty placeholder folders.

- `config/` client configs (`config/clients/`) and pipeline settings
- `data/synthetic/generator/` synthetic data generators
- `data/raw/`, `data/warehouse/` generated output, never committed
- `pipelines/` pipeline code (bronze now; silver and gold later)
- `docs/build/` step specs, `docs/data/` data dictionary; `docs/private/` is git-ignored
- `tests/` pytest tests
- `reporting/superset/` Superset config and dashboard code; `website/` the website (local, plus the static public build; `site/` is generated, never committed); `scripts/` start/stop (`make up`, `make down`)
- `Makefile`, `requirements.txt`, `pyproject.toml`, `.env.example`
- Later steps add their own folders (e.g. `sql/gold/`, `ml/`, `ai/`, `api/`, `website/`, `fabric/` for Fabric Git integration)

## Conventions

- Python 3.11+, dependencies pinned in `requirements.txt`, type hints, small functions.
- Paths and settings come from config files, never hard-coded.
- Bronze stores every column as text, exactly as received, plus metadata columns.
- Tests with pytest under `tests/`. Every step ends with passing tests.
- A Makefile target for every step.
- Never commit anything under `data/raw/`, `data/warehouse/`, or any `*.duckdb`, `*.csv`, `*.xlsx` file.

## Demo clients (fictional)

| client_id | Business | Data quality | Rows |
| --- | --- | --- | --- |
| `demo_foodhub` | Regional food hub distributor, B2B (grocers, restaurants, schools, food banks) and B2C (households ordering online) | Very good | ~1,000 transaction lines |
| `demo_spa` | Day spa, mostly walk-in customers | Very poor, real-world problems | ~2,000 transaction lines |

## Current step

**Focus: `demo_foodhub` only, raw → bronze → silver → gold, then pause.**

`demo_spa` is parked: keep its config, generator and raw data as they are, but build nothing new for it until told.

| Layer | Status | Scope for demo_foodhub |
| --- | --- | --- |
| Raw | Done | Spec: `docs/build/step-01-raw-bronze.md` |
| Bronze | Done | One combined table. Spec: `docs/build/step-02-foodhub-bronze-silver-gold.md` |
| Silver | Done | Lean: data quality checks and getting the data ready for gold. No extra modelling or enrichment |
| Gold | Done (+ 4 Customer Atlas views: arc_cd, new_vs_repeat, purchase_frequency, seasonality) | The star schema from the BRD's "Data model: client transaction tables" section (`docs/private/master-brd.md`) |

Decisions for demo_foodhub (agreed):

- Years in reports are analysis years: 12-month periods ending on the latest transaction date (`dim_date.analysis_year`, Year 3 = last 12 months). New revenue in a year = customers whose first purchase is in that year; repeat = bought in an earlier year (`vw_customer_year_revenue`).

- Silver is one table with: `client_name`, `client_location`, `client_address`, `client_latitude`, `client_longitude`, `customer_id`, `customer_name`, `customer_segment` (per line, any segment name from the config `segments`), `customer_type` (the client's own type as received, e.g. grocer, restaurant; added 2026-12-12 for B2B personas), `address_1`, `address_2`, `zipcode`, `city`, `state`, `analytic_address` (full address), `latitude`, `longitude`, `geocode_level` (street or zip), `invoice_number`, `project_id` (optional, groups instalment invoices; added 2026-12-17), `line_id`, `invoice_date`, `product_service_category`, `product_service_sub_category`, `revenue` (net; discounts and refunds negative), `quantity`.
- Synthetic street names won't geocode, so points are zip centers; `geocode_level` shows it.
- Gold works on product category only. Never use sub-category in gold until the user confirms.
- Agreed 2026-12-17 (segments, ARC by value basis, client-level penetration; design: `docs/build/step-03-segments-arc-penetration.md`):
  - Segments come from the client config (`segments`: any names, 2 to 5, e.g. b2b, b2c, b2g, direct); nothing in gold may assume b2b/b2c (the remaining literal b2b/b2c in market share, share scenario, persona and story wording, `vw_expansion_city` b2b_/b2c_ columns, and the Superset/website reports is cleaned up in the reports pass).
  - The segment sits on every sale (`fact_transaction.segment_key`): a customer who buys in two segments counts in both, and revenue stays with the segment of the sale. `dim_customer.segment_key` = latest segment, for per-customer views only.
  - ARC = average revenue per unit, per segment and product, for the whole client (never split by location), always the last 12 months. One source: `gold_fact_arc_cd`; the Atlas view, revenue per customer, potential and expansion read it. The unit is the segment's `value_basis`: customer (identifiable repeat buyers), transaction (walk-ins, no reusable ID) or project (instalment jobs, `project_id`). CD keeps its name; it is customer, transaction or project distribution.
  - Customer count = ARC's unit: penetration, benchmark and potential count customers (customer basis), invoices (transaction: no customer ID, each sale is a customer; a data-quality limit, reported as such) or projects (project basis). Held in the gold fact table `gold_fact_zip_penetration`; ARC/CD in `gold_fact_arc_cd`. Both are tables every downstream view reads.
  - Potential = benchmark level % × target market × ARC × CD − revenue already earned (per zip, segment, product, level). Level % × target market always counts customers; purchase frequency is extra information, never in the formula.
  - Penetration is client level: market area = the zip codes inside any location's operating radius, each once (nearest location kept as an attribute); one benchmark per segment; Expansion uses it.
  - Operating radius: the analyst sets it per location in `config/clients/<client_id>_operating_radius.csv` (location_name, radius_miles) after reading the 85% reach on the operating radius page; until then the suggested radius (85% band edge) is used and reports say so (`vw_operating_radius_setting`).
  - Data history: silver soft checks (warn only) `data_history`, `segment_in_config`, `value_basis_fit`; every report states "Based on N months of data" with a flag: red under 12 months, green at 12, purple over 12 (`vw_data_coverage`).
  - Later: nationwide and region-wide clients need an analyst filter on the market area.

Database: `fcae_client1_foodhub` (one per client), schemas `bronze_fcae_foodhub`, `silver_fcae_foodhub`, `gold_fcae_foodhub`, `ops`.

Semantic model: done. Cube in `semantic/` reads the gold Parquet exports; every measure carries its DAX in `meta.dax` for the later Power BI model. See `semantic/README.md`.

Decision (AI layer, later): the MCP server calls Cube for measures (revenue, ARC, CD %...) and gold views for classifications (customer status, purchase pattern, seasonality). Agents never compute a metric themselves.

**Approach:** `demo_foodhub` is the ideal client and the blueprint (wireframe) every other client follows. Finish it end to end first; `demo_spa` is un-parked later, not now.

**Plan, in order:**
1. Reports in **Apache Superset** (`reporting/superset/`), connected to Cube's SQL API. **Done:** dashboard "Data Foundation Summary" (banners: total/repeat/new revenue by year; revenue month by month, Year 1 to 3; products last 12 months: revenue and CD %; buying pattern by year; filters: segment, client location). Built from code: `reporting/superset/build_dashboard.py` (`make superset-dashboard`). Wireframe: https://claude.ai/artifact/PXBugVUdsJE8SxXYkGFEYm. Colours: data in shades of blue, headers deep red.
2. Host the reports on a website. **Local version done:** `website/` (`make up` → http://localhost:3000, `make down` to stop). The full page flow from the wireframe (https://claude.ai/artifact/51VJzKsv8KyiFnu9z44qkN): Home (the story in an illustrated town, `website/story/`, numbers from gold `vw_home_story` via `home_story.json`; one page per step, clicked through with Back / Next: Home up to the problem → `/story/data-foundation` → `/story/customer-atlas` → `/story/industry` → `/story/expansion` → `/story/your-turn`; each scene fades in once, then stays still, no scroll animation; in Customer Atlas and Industry each scene links to its report page, which offers "Back to the story" on to the next step; Your turn has "See the full report" and asks for an email with the use case (`contact.email`); "Your data needs work" on Check your data offers Book a call, an email until `contact.booking_url` is set) → Check your data (`/check`, upload CSV → instant data check in `pipelines/check/upload.py`, nothing stored) → Data Foundation (`/data-foundation`, work summary from the gold export + the Data Foundation Summary dashboard) → Customer Atlas: summary (`/customer-atlas`, `make superset-summary`), where customers are (`/customer-atlas/where`, map + top 10, `make superset-atlas`), operating radius (`/customer-atlas/radius`, distances, density rings, revenue by band, reach, `make superset-radius`), ideal customers (`/customer-atlas/personas`, the persona written out in words from `vw_persona_story`) and sell more (`/customer-atlas/cross-selling`; both `make superset-growth`) → Industry Analysis, 4 tabs (`/industry` competitors, `/industry/standard`, `/industry/share`, `/industry/penetration`; `make superset-industry`) → Expansion Blueprint, 2 tabs (`/expansion` goal and cities, `/expansion/path` 5-year path; `make superset-expansion`; `/expansion/partners` strategic and acquisition partners, `make superset-growth`). These run on free public data (`make reference-market`: Census ZBP, ACS, Economic Census, SUSB; BLS spending and food hub survey figures in `config/reference/industry_figures.yaml`) and the client config sections `market` and `expansion`; gold in `sql/gold/market_tables.sql` and `market_views.sql`, Cube in `semantic/model/cubes/market.js`. `make superset-reports` rebuilds every dashboard. Testing: `make website-check` opens every page of the local site and the public preview in headless Chrome (links, buttons, Pause/Play, upload check, every chart and every filter value, readable numbers, no raw column names); `make superset-check` runs every dashboard chart with each filter value. **Public (free):** GitHub Pages, https://ttrishla.github.io/fcae/, a static copy built by `website/static_site.py` (`make site`; Cube answers every number, charts drawn in the browser, upload check in DuckDB-WASM) and deployed by `.github/workflows/pages.yml` on every push to main. Keep `REPORTS` in `static_site.py` in step with the Superset builders.
   - Agreed for Industry Analysis and Expansion (2026-12-12): industry standard revenue replaces industry penetration (no free source); benchmark = percentiles 40/50/60/70/80/90 (Poor to Remarkable) over zip codes with customers after excluding above Q3 + 1.5 × IQR, zero-customer zips kept for potential; expansion goal $10M over 5 years, Chicago + Detroit, recommended 30 miles at Remarkable (changed from 40 miles at Great on 2026-12-12: Remarkable everywhere). Five-year total $6.73M, 67% of the goal, not reached within the 5 years (confirmed 2026-12-27): a new city starts at the share of the full level the client reaches in its own area today (13.4%) and rises in equal steps to the full level by year 5 (`expansion.ramp_years`), and penetration counts customers of the last 12 months (`benchmark.penetration_months`). Do not quote the earlier $13.53M: it assumed the full level from year 1 and all-time customers; charts are vertical columns, never horizontal bars; full official NAICS names; no layer jargon in client-facing text.
   - Agreed: no prices and no "see an example" button on Home; no clean-data download; distance-band density lives on the operating radius page; top 10 ties go to the higher revenue. Distance bands rule: 3 to 5 bands, outer band = smallest config edge covering ≥85% of customers (`atlas.distance_bands` in the client config), plus an "Over N miles" row. **← current**
   - **Next: reports pass** for the model above: product potential by level (`vw_product_potential`), value basis and the data-history flag and radius status shown on the pages, ARC/CD read from the `arc_cd` cube, segments from config everywhere (Superset builders, `static_site.py` REPORTS, Home story). Model, Cube and tests done 2026-12-17.
3. Plan how ML and AI plug in (BRD AI plan), then build.

The full data quality report and scorecard are not needed for the blueprint yet.
Power BI comes later, from the same semantic model. Do not build ML or AI until step 3.

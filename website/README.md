# FCAE website (local)

Website pages that show the Superset dashboards. For now it runs only on this computer.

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
make superset-cube superset-embed superset-dashboard     # connect Superset to Cube, embed role, build the dashboard
```

## Add a new page

Each page shows one Superset dashboard. To add one (for example "Customer Atlas"):

1. **Build the dashboard in Superset.** Add it to `reporting/superset/build_dashboard.py` (preferred, so it can
   be rebuilt) or build it by hand at http://localhost:8088. Give it a short URL name (slug), e.g.
   `customer-atlas`.
2. **Allow embedding.** In Superset: open the dashboard → `...` menu → *Embed dashboard* → allowed domains
   `http://localhost:3000` → *Enable embedding*. (`build_dashboard.py` does this for the dashboards it builds.)
3. **Let the website hand out tokens for it.** In `website/server.py`, add the slug to `DASHBOARDS`.
4. **Create the page.** Copy `website/index.html` to e.g. `website/customer-atlas.html`. In the copy, change
   the `<title>`, the `<h1>`, the description line and `const SLUG = "customer-atlas"`.
5. **Give it an address.** In `website/server.py`, add a line to `STATIC`:
   `"/customer-atlas": (ROOT / "customer-atlas.html", "text/html; charset=utf-8"),`
6. **Add it to the menu** in every page: `<a href="/customer-atlas">Customer Atlas</a>` inside `<nav>`.
   The current page's link carries `aria-current="page"`.
7. `make down` then `make up`, and open http://localhost:3000/customer-atlas.

Pages without a dashboard (home, about, contact) work the same way: steps 4 to 7, without the script part.

When the site has more than a few pages, we move the shared header and menu into one template so a
new page is a single file.

## How it fits together

```
browser (localhost:3000) --asks for a guest token--> website/server.py --logs in--> Superset
browser <--dashboard in a frame-- Superset (localhost:8088) --MEASURE(...)--> Cube --> gold Parquet
```

- `server.py` serves only the files listed in `STATIC`, plus `/api/guest-token`.
- Guest tokens last 5 minutes (the page renews them), open only the dashboards in `DASHBOARDS`,
  and use the read-only Superset role "FCAE Embedded".
- Superset lets only `localhost:3000` show its dashboards in a frame (`WEBSITE_ORIGINS` in
  `reporting/superset/superset_config.py`).

Going public later needs a server for Cube and Superset, HTTPS, a real login, and those addresses updated.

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
make superset-cube superset-embed superset-dashboard superset-atlas  # connect Superset to Cube, embed role, build dashboards
```

## Pages

| Address | Dashboard (slug) | Built by |
| --- | --- | --- |
| http://localhost:3000 | Data Foundation Summary (`data-foundation-summary`) | `make superset-dashboard` |
| http://localhost:3000/customer-atlas | Customer Atlas: where customers are (`customer-atlas-geography`) | `make superset-atlas` |

## Add a new page

Every page uses the one template, `website/index.html` (header, menu, embedded dashboard).

1. **Build the dashboard in Superset from code** (a script in `reporting/superset/`, like
   `build_atlas_geography.py`, so it can be rebuilt). The script also allows embedding on `localhost:3000`.
2. **Add the page** to `PAGES` in `website/server.py`: its address, dashboard slug, menu label, title,
   description line and frame height. The menu, the guest-token allow-list and the page itself follow from it.
3. `make down` then `make up`, and open the new address.

## How it fits together

```
browser (localhost:3000) --asks for a guest token--> website/server.py --logs in--> Superset
browser <--dashboard in a frame-- Superset (localhost:8088) --MEASURE(...)--> Cube --> gold Parquet
```

- `server.py` serves only the pages in `PAGES`, the files listed in `STATIC`, and `/api/guest-token`.
- Guest tokens last 5 minutes (the page renews them), open only the dashboards of the pages in `PAGES`,
  and use the read-only Superset role "FCAE Embedded".
- Superset lets only `localhost:3000` show its dashboards in a frame (`WEBSITE_ORIGINS` in
  `reporting/superset/superset_config.py`).

Going public later needs a server for Cube and Superset, HTTPS, a real login, and those addresses updated.

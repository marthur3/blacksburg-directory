# Blacksburg Business Directory

Map and filterable list of businesses in Blacksburg, Christiansburg, and Radford, plus an events calendar and search landing pages. Static site, no server, no API keys. The public name is Blacksburg Connect.

## Parts

| File | Purpose |
|---|---|
| `index.html` | Map, search, group chips, town filter, shareable links (`?g=food-drink`) |
| `events.json` | Manual event list. Edit this, then run `scripts/pages.py` |
| `data/businesses.json` | Generated. Do not edit by hand |
| `data/removed.json` | Listings dropped by cleanup, with a reason. Old `?id=` URLs redirect to the category |
| `data/flagged.json` | Empty-town rows we could not place, plus unconfirmed Closed?/Duplicate? flags. Not dropped |
| `data/featured.json` | Paid featured spots (max two per category). Empty until a client is in |
| `data/changes.md` | Generated. New and dropped businesses since the last refresh |
| `data/quality-report.json` | Latest quality scan. Blockers fail CI; warnings are for review |
| `overrides.csv` | Your edits. Always wins over the feed |
| `scripts/refresh.py` | Pulls Overture Places for the bbox in `config.json`, applies overrides |
| `scripts/cleanup.py` | Drops junk, housing, foreign geocoding, duplicates, and towns outside `service_towns`; writes `data/removed.json` |
| `scripts/quality.py` | Data-quality audit. Blockers fail the refresh job |
| `scripts/pages.py` | Writes `/events`, `/best`, town pages, add/get-featured pages, `sitemap.xml`, `robots.txt` |
| `scripts/groups.py` | Keyword rules that sort categories into groups |
| `docs/DATA.md` | How the feed, overrides, exclusions, and quality tests fit together |
| `.github/workflows/refresh.yml` | Runs the refresh monthly, on demand, and when `overrides.csv` changes |
| `.github/workflows/test.yml` | Offline fixture + grouping + page + quality checks on every push |

## Run locally

The page loads `data/businesses.json` with `fetch()`, so it has to be served over HTTP. Opening `index.html` as a file will not show listings.

```
python3 -m pip install -r requirements.txt
python3 tests/test_pipeline.py          # optional, no S3
python3 tests/test_pages.py             # events + guide pages
python3 tests/test_quality.py           # blockers on the committed listings
python3 scripts/refresh.py              # pulls Overture Places, writes data/
python3 scripts/pages.py                # events, guides, sitemap
python3 scripts/quality.py --write      # fail if a blocker leaked into data/
python3 -m http.server 8000
```

Then open http://localhost:8000. Search the list, click a category chip, or pick a town. Marker clicks scroll the matching row. Events live at http://localhost:8000/events/. Guides start at http://localhost:8000/best/.

`refresh.py` needs outbound HTTPS to `stac.overturemaps.org` and Amazon S3 (`s3://overturemaps-us-west-2`). A first pull for this bbox takes a few seconds.

## Deploy (GitHub Pages)

This is a static site: `index.html`, `config.json`, `data/`, and the HTML folders `scripts/pages.py` writes. No build step on deploy. Public origin is `https://directory.blacksburgconnect.com`. Asset paths are relative, so `https://marthur3.github.io/blacksburg-directory/` keeps working until GitHub Pages starts redirecting it to the custom domain.

1. Push to GitHub (already done for this repo).
2. Repo **Settings → Actions → General → Workflow permissions**: Read and write (so the monthly refresh can commit `data/`).
3. Repo **Settings → Pages**: Deploy from **branch `main`**, folder **`/` (root)**.
4. **Custom domain:** `directory.blacksburgconnect.com` (the `CNAME` file in the repo root). After DNS checks out, turn on **Enforce HTTPS**.
5. Canonical URLs, `sitemap.xml`, and `robots.txt` come from `site_url` in `config.json`. Re-run `python scripts/pages.py` after changing it.

### DNS (Cloudflare)

On the `blacksburgconnect.com` zone, add:

| Type | Name | Target | Proxy |
|---|---|---|---|
| CNAME | `directory` | `marthur3.github.io` | DNS only (grey cloud) |

Leave GitHub Pages on the `main` branch, site root. After the DNS check is green in **Settings → Pages**, enable **Enforce HTTPS**. GitHub then issues the certificate and redirects `https://marthur3.github.io/blacksburg-directory/` to the custom domain.

Until Pages is enabled, clone the repo and use the local commands above. The first GitHub Actions refresh failed because it still pointed at a retired Overture releases URL; that is fixed, and `data/businesses.json` is populated from the 2026-11-18.0 Places release.

## Editing

Add rows to `overrides.csv`. Editing the file on github.com (on `main`) triggers a rebuild.

| action | Needs | Effect |
|---|---|---|
| `add` | name, lat, lng | Adds a business the feed lacks |
| `edit` | id | Overwrites any filled column, e.g. `group`, `notes`, `google_place_id` |
| `hide` | id | Removes a listing |

Ids come from `data/businesses.json`. Valid groups are listed in `scripts/groups.py`.

How the feed is pulled, what overrides win, how Joe's Diner stays excluded, and how to keep the file current: [docs/DATA.md](docs/DATA.md).

## Data and terms

- Places come from the Overture Maps Foundation monthly release. Keep the footer attribution.
- Map tiles come from OpenFreeMap (Positron), falling back to OpenStreetMap's public raster tiles. Switch the tile URL in `index.html` if the directory gets busy.
- Google data is never stored. Each listing links out to Google Maps, using `google_place_id` when you have filled one in.

## Status

- Refresh reads the latest release from Overture's STAC catalog (`https://stac.overturemaps.org/catalog.json`).
- Grouping rules keep the "Other" bucket under 15% of listings.
- Offline tests cover the synthetic fixture in `tests/` (`python tests/test_pipeline.py`) and the generated pages (`python tests/test_pages.py`).

## Page features

- Group legend with live counts, plus the top kinds inside the chosen group (coffee shop, bar, brewery).
- A to Z rail for jumping through the index, or sort by nearest to the map center.
- Clustered vector map (MapLibre with the OpenFreeMap basemap, OpenStreetMap raster tiles as fallback).
- Shareable links: `?g=food-drink&c=coffee-shop`, `?q=main+st`, `?id=<listing id>`. Add `&embed=1` to hide the title for iframes.
- "New listings" appears once a refresh finds places the previous run did not have (`first_seen` in the data).
- Set `"suggest_url"` in `config.json` to a form or email link to show "Suggest a correction" on every listing.
- Events calendar at `/events/` (month and list, category filter). Individual events at `/events/<slug>/`.
- Guide pages at `/best/<kind>-<town>/` (example: `/best/coffee-shops-blacksburg/`) and town pages at `/<town>/<kind>/` (example: `/christiansburg/restaurants/`).
- Newsletter call to action on each of those pages. `newsletter_url` is the Blacksburg Connect home; `subscribe_url` is the signup page.
- Add your business at `/add-your-business/`. Default destination is `mailto:` `add_business_email`. Set `add_business_url` to a form endpoint if you add one later.
- Get featured at `/get-featured/`. Drive live spots from `data/featured.json`. Do not invent clients. Photos must be supplied by the business; no stock or generated images.

## Events

`events.json` is the source of truth, like `overrides.csv` for listings. Add a row, then run `python scripts/pages.py`.

| Field | Notes |
|---|---|
| `title` | Required. Use a leading `Example:` while a row is only a sample. |
| `start` | ISO datetime with offset, e.g. `2026-12-03T19:00:00-05:00` |
| `end` | Optional |
| `slug` | URL piece under `/events/` |
| `category` | Food, Arts, Community, Campus, Sports, Family |
| `listing_id` | Optional id from `data/businesses.json` to link the venue |
| `example` | `true` for sample rows. They render with a "Sample listing" banner. |

Do not invent real-looking events. Leave `example` on until the date is confirmed.

Public submit path: `/events/submit/`. With `event_submit_url` empty, that form opens a GitHub issue using `.github/ISSUE_TEMPLATE/submit-event.md`. Set `event_submit_url` to a `mailto:` or a form URL to change the destination.

## Guide pages

`scripts/pages.py` builds them from current listings. Re-run it after a refresh. Names and ids in `config.json` `exclude_names` / `exclude_ids` are omitted from the data and from these pages. `service_towns` (Blacksburg, Christiansburg, Radford) is the allowed service area; refresh and cleanup drop anything else as `outside service area`.

`site_url` is `https://directory.blacksburgconnect.com`. `site_name` is the newsletter name on those pages.

## Featured listings

Paid spots are marked in `data/featured.json`, not in `data/businesses.json`. The directory ships with none featured:

```json
{
  "featured": []
}
```

To feature a paying business, add a row with the listing `id` from `data/businesses.json`:

```json
{
  "featured": [
    {
      "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
      "category": "coffee shop",
      "photo": "data/featured/example.jpg",
      "hours": "7am–3pm",
      "deal": "",
      "quote_email": ""
    }
  ]
}
```

Then run `python scripts/pages.py` so guide pages pick it up. On the map, featured listings get a Featured label and a Featured section at the top of the list. They stay in their usual A to Z (or nearest) place; featuring one does not reorder everyone else.

Rules:

- At most two featured spots per category.
- `photo` must be a business-supplied file under `data/featured/` or an `https://` URL the business gave you. No stock or generated images.
- Joe's Diner cannot be featured (`FEATURED_SKIP` in `scripts/pages.py`, plus `exclude_ids` / `exclude_names` in `config.json`).
- Leave the array empty until a client is in. Do not invent clients.

## Owner edit mode

Open the site with `?edit=1` (not linked from the public page). Visitors who do not open that URL never load the editor, and even then they cannot write without their own GitHub token.

- Open a listing to change its group or kind, add a note, toggle flags, or hide it with a reason.
- Changes stage in the browser first. "Save to directory" writes them to `overrides.csv` as one commit, and the refresh workflow rebuilds the data.
- Saving needs a fine-grained GitHub token for this repo only, with Contents set to read and write. The token is kept in this browser's localStorage and sent only to `api.github.com` as an `Authorization` header (never in a URL, log, or git commit). Revoke it if you used a shared computer. Other GitHub Pages sites on the same `*.github.io` origin can read localStorage — do not store a token if you host untrusted Pages on this account.
- After moving or hiding a listing, the bar offers the same action for every listing of that kind. Accepting adds a `rule-group` or `rule-hide` row.
- "Patterns" lists kinds you have corrected twice or more, and checks whether low source confidence predicts the listings you hid as closed.
- "Least certain first" sorts by Overture's confidence score, which puts likely-closed listings at the top.

Notes show on the public listing. Flags and hide reasons are not shown on the page, but the repo and data file are public.

### overrides.csv actions

| action | Key column | Effect |
|---|---|---|
| `add` | name, lat, lng | Adds a listing |
| `edit` | id | Overwrites filled columns. `-` clears a column |
| `hide` | id | Hides one listing. `notes` holds the reason |
| `rule-group` | category | Moves every listing of that kind to `group` |
| `rule-hide` | category | Hides every listing of that kind |

A listing row beats a kind rule. Delete a rule row to undo it.

## Grouping

`scripts/groups.py` trusts sources in this order: the exact-category map `KIND_GROUP`, keyword rules on the category, keyword rules on the taxonomy, then the listing name.

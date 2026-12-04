# How the directory is populated

The public site reads `data/businesses.json`. That file is generated. Do not edit it by hand. Manual corrections go in `overrides.csv` or `config.json` so the next refresh keeps them.

## Sources

Places come from the Overture Maps Foundation monthly Places release on S3 (`s3://overturemaps-us-west-2/release/<id>/theme=places/type=place/`). `scripts/refresh.py` asks Overture's STAC catalog (`https://stac.overturemaps.org/catalog.json`) for the `latest` release id, then pulls every place whose pin falls in `config.json` `bbox`.

The pull drops, before any local edits:

- `operating_status` containing `closed`
- confidence below `min_confidence` (0.5)
- landmarks (mountain, river, bridge, ATM, and similar)
- rows with no name

Google Places content is never stored. A listing may have a `google_place_id` in `overrides.csv`; the page uses that only as a link out.

## What overwrites what

1. **Overture feed** — the base set for this bbox.
2. **`overrides.csv`** — always wins. `add` inserts a listing the feed lacks. `edit` overwrites filled columns (`-` clears a column). `hide` removes one listing. `rule-group` / `rule-hide` apply to every listing of that Overture category; a listing row beats a kind rule.
3. **`config.json` `exclude_ids` / `exclude_names`** — dropped entirely, not kept in `hidden`. This is how Joe's Diner stays out: id `503dc8cb-13f9-4b0a-a2ed-65e8d9e7aefe` and the name "Joe's Diner". A refresh cannot bring it back while those rows remain.
4. **`scripts/cleanup.py`** (run from refresh) — drops junk categories, housing, foreign geocoding, name+address duplicates, same-name same-pin duplicates, and towns outside `service_towns`. Fills an empty town from zip or a few known addresses. Writes `data/removed.json` (so old `?id=` URLs can redirect) and `data/flagged.json` (review queue, still live).
5. **`data/featured.json`** — paid spots only. Empty until a client is in. Does not change A to Z order.

`data/changes.md` lists ids that appeared or disappeared versus the previous `businesses.json`.

## Refresh schedule

`.github/workflows/refresh.yml` runs:

- on the 25th of each month at 09:00 UTC (after Overture's usual release window)
- when you click **Run workflow**
- when `overrides.csv` or `config.json` changes on `main`

The job runs `refresh.py`, then `pages.py`, then `quality.py --write --check-urls --url-sample 40`. Blockers fail the job, so a bad pull is not committed. Warnings are written to `data/quality-report.json` and do not fail the job. A 403 is recorded as blocked, not broken.

## Quality tests

`scripts/quality.py` and `tests/test_quality.py` run on every push and pull request.

**Block a publish** (CI exit 1 if any remain in `data/businesses.json`):

| Check | Meaning |
|---|---|
| `excluded` | Joe's Diner or another `exclude_*` row is live |
| `outside-town` | Town is set and is not Blacksburg, Christiansburg, or Radford |
| `outside-bbox` | Pin is outside the pull window |
| `junk` | Parking, campus building, ATM, housing, empty name, or foreign geocoding |
| `duplicate-name-address` | Same name and street in the same town |
| `duplicate-name-coords` | Same name on the same pin |
| `featured-missing` / `featured-excluded` / `featured-cap` | Featured file points at a missing, excluded, or over-cap row |

**Warn** (recorded, still published, Mike reviews `data/flagged.json` and the quality report):

| Check | Meaning |
|---|---|
| `malformed-phone` | Not a 10-digit US number |
| `malformed-website` | Website has no `http://` or `https://` |
| `missing-address` / `missing-town` | Blank after cleanup |
| `coord-town-mismatch` | Label says one town, pin sits in another |
| `empty-category` | No Overture category |
| `encoding-junk` / `garbled-name` | Odd characters or a token with almost no vowels |
| `category-mismatch` | Church grouped as Food & Drink, or similar |
| `duplicate-phone-same-name` | Two pins, one phone, same shop name, different street text |
| `near-duplicate` | Similar names within 30 m |
| `manual-add` | Listing kept by `overrides.csv` `add`; not in the latest Overture pull |
| `unconfirmed-closed` / `unconfirmed-duplicate` | Owner flag still live; hide only after you confirm |
| `broken-website` | Optional; 404/410/5xx/unreachable. Only with `--check-urls` |
| `website-blocked` | Optional; 403. Site may still work in a browser |

Website HEAD/GET checks are opt-in so CI stays offline and rate-limited:

```
python scripts/quality.py --check-urls --url-sample 40 --write
```

403 is treated as "blocked", not broken. 404, 410, 5xx, and connection failures are broken.

## How Mike or a bot reviews flagged items

1. Open `data/flagged.json` (Closed?, Duplicate?, empty town, placeholder address) and `data/quality-report.json` (warnings with examples).
2. For a confirmed closure or junk row, add a `hide` line to `overrides.csv` with the id and a reason. Pushing that file rebuilds the directory.
3. For a wrong group or town, add an `edit` line. Do not edit `data/businesses.json`.
4. For a shop the feed never had, add an `add` line (name, lat, lng required).
5. Leave `Closed?` flags in place until you hide them. The directory does not drop a listing just because someone typed Closed? in the owner editor.

Owner edit mode (`?edit=1`) writes the same `overrides.csv` actions.

## New businesses and closures

- **New:** a listing in the latest Overture pull that was not in the previous `businesses.json` gets `first_seen` set to today. The map shows those as New for 45 days. `data/changes.md` lists them.
- **Closed:** Overture `permanently_closed` / `closed` never enter the file. If a shop is still in the feed as open, hide it in `overrides.csv`. If it disappears from the feed, it leaves the directory unless it was a manual `add`.
- **Radford:** the bbox includes Radford. Towns the feed labels Fairlawn, Dublin, Shawsville, Newport, and so on are dropped as outside the service area.

## Featured listings

`data/featured.json` starts as `{ "featured": [] }`. To mark a paying business, add its id from `data/businesses.json`. See the Featured listings section in the README. Quality tests fail if a featured id is missing, excluded, or if a category has more than two spots.

## Keep-it-updated plan

1. Leave the monthly GitHub Action on. After a run, skim `data/changes.md` (new and dropped) and `data/flagged.json`.
2. The monthly job already samples 40 websites. Skim `broken-website` rows and hide a listing only if you also believe the shop is gone.
3. Blockers fail the refresh; fix the pipeline or add an override, then re-run. Do not publish by editing JSON.
4. Warnings do not fail a publish. Treat them as a review queue, not a backlog you must empty.
5. Newsletter signup and posts stay on beehiiv. This repo only holds the directory.

## Local commands

```
python3 scripts/refresh.py              # S3 pull; writes data/
python3 scripts/pages.py                # events, guides, sitemap
python3 scripts/quality.py --write      # fail on blockers
python3 tests/test_pipeline.py
python3 tests/test_quality.py
```

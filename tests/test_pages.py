#!/usr/bin/env python3
"""Checks for guide/event page generation. Uses the committed businesses.json, no S3."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from pages import (  # noqa: E402
    BANNED, FEATURED_CAP, FEATURED_SKIP, KINDS, abs_url, add_business_action, build,
    collect_hood_pages, collect_kind_pages, event_submit_url, featured_cap_violations,
    featured_listings, format_when, include_kind, neighborhood_for, norm_name,
    subscribe_href,
)


def test_featured_skips_joes_diner():
    rows = [
        {"name": "Joe's Diner", "website": "https://www.joesdinerva.com/"},
        {"name": "Gillie's", "website": "https://example.com/gillies"},
        {"name": "Boudreaux's", "website": "https://boudreauxs.com"},
    ]
    out = featured_listings(rows, limit=4)
    names = {norm_name(b["name"]) for b in out}
    assert "joesdiner" in FEATURED_SKIP
    assert "joesdiner" not in names
    assert "gillies" in names


def test_featured_skips_chain_clutter():
    rows = [{"name": "Starbucks", "website": "https://starbucks.com"}] * 3
    rows.append({"name": "Idego Coffee", "website": "https://example.com/idego"})
    out = featured_listings(rows, limit=4)
    assert [b["name"] for b in out] == ["Idego Coffee"]


def test_neighborhoods_known_streets():
    assert neighborhood_for({
        "town": "Blacksburg", "address": "135 College Ave", "category": "movie theater", "name": "Lyric"
    }) == "Downtown"
    assert neighborhood_for({
        "town": "Blacksburg", "address": "800 Drillfield Dr", "category": "event venue", "name": "Burruss"
    }) == "Virginia Tech"
    assert neighborhood_for({
        "town": "Christiansburg", "address": "4 E Main St", "category": "museum", "name": "Montgomery"
    }) == "Downtown"
    assert neighborhood_for({
        "town": "Christiansburg", "address": "895 Peppers Ferry Rd NW", "category": "store", "name": "X"
    }) == "Peppers Ferry"


def test_format_when():
    s = format_when({"start": "2026-12-03T19:00:00-05:00", "end": "2026-12-03T21:30:00-05:00"})
    assert "December 3, 2026" in s
    assert "7:00 PM" in s
    assert "9:30 PM" in s


def test_event_submit_fallback():
    url = event_submit_url({"repo": "marthur3/blacksburg-directory"})
    assert "issues/new" in url
    assert "submit-event.md" in url
    assert event_submit_url({"event_submit_url": "mailto:x@y.z"}) == "mailto:x@y.z"


def test_always_kinds_even_when_small():
    coffee = next(k for k in KINDS if k["slug"] == "coffee-shops")
    bars = next(k for k in KINDS if k["slug"] == "bars")
    assert include_kind(coffee, 2)
    assert not include_kind(bars, 1)


def test_build_writes_required_routes():
    paths = set(build())
    needed = {
        "events/index.html",
        "events/submit/index.html",
        "events/winter-rock-painting/index.html",
        "best/index.html",
        "best/coffee-shops-blacksburg/index.html",
        "christiansburg/restaurants/index.html",
        "blacksburg/index.html",
        "christiansburg/index.html",
        "radford/index.html",
        "newsletter/index.html",
        "add-your-business/index.html",
        "get-featured/index.html",
        "sitemap.xml",
        "robots.txt",
        "404.html",
    }
    missing = needed - paths
    assert not missing, missing


def test_copy_rules_and_jsonld():
    html = (ROOT / "best" / "coffee-shops-blacksburg" / "index.html").read_text(encoding="utf-8")
    rest = (ROOT / "christiansburg" / "restaurants" / "index.html").read_text(encoding="utf-8")
    ev = (ROOT / "events" / "vt-womens-basketball-vs-college-of-charleston" / "index.html").read_text(encoding="utf-8")
    cal = (ROOT / "events" / "index.html").read_text(encoding="utf-8")
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    robots = (ROOT / "robots.txt").read_text(encoding="utf-8")

    def authored(blob: str) -> str:
        bits = re.findall(r"<title>(.*?)</title>", blob)
        bits += re.findall(r'name="description" content="(.*?)"', blob)
        bits += re.findall(r'class="lede">(.*?)</p>', blob, re.S)
        bits += re.findall(r'class="cta">(.*?)</aside>', blob, re.S)
        bits += re.findall(r"<h1>(.*?)</h1>", blob, re.S)
        bits += re.findall(r"example-banner.*?>(.*?)</p>", blob, re.S)
        return "\n".join(bits)

    for blob in (html, rest, ev, cal):
        chrome = authored(blob)
        assert not BANNED.search(chrome), chrome
        assert "2080loyalty" not in blob.lower()
        assert "Get Blacksburg Connect" in blob or "calendar" in blob.lower()

    assert 'type="application/ld+json"' in html
    assert "ItemList" in html
    assert "LocalBusiness" in html
    assert "Coffee shops in Blacksburg" in html
    assert "a local guide" in html
    town_page = (ROOT / "blacksburg" / "coffee-shops" / "index.html").read_text(encoding="utf-8")
    best_title = re.search(r"<title>(.*?)</title>", html).group(1)
    town_title = re.search(r"<title>(.*?)</title>", town_page).group(1)
    assert best_title != town_title
    spot = html.split('class="spotlight"', 1)[1].split("</section>", 1)[0]
    assert "Joe" not in spot and "Diner" not in spot

    assert "Restaurants in Christiansburg" in rest
    assert 'type="application/ld+json"' in rest

    assert '"@type":"Event"' in ev.replace(" ", "") or '"@type": "Event"' in ev
    assert "Virginia Tech Women's Basketball vs. College of Charleston" in ev

    assert "Submit an event" in cal
    assert "winter-rock-painting" in cal

    assert "best/coffee-shops-blacksburg" in sm
    assert "christiansburg/restaurants" in sm
    assert "events/" in sm
    assert "Sitemap:" in robots


def test_example_events_are_marked():
    data = json.loads((ROOT / "events.json").read_text(encoding="utf-8"))
    assert data["events"], "events missing"
    cutoff = "2026-12-28"
    for ev in data["events"]:
        assert "joe" not in (ev.get("venue") or "").lower()
        title = str(ev.get("title") or "")
        desc = (ev.get("description") or "").lower()
        if ev.get("example"):
            assert title.startswith("Example:"), ev
            assert "not a real" in desc
            continue
        assert not title.startswith("Example:"), ev
        start = str(ev.get("start") or "")
        assert start >= cutoff, ev
        blob = " ".join([
            title, ev.get("venue") or "", ev.get("description") or "",
            ev.get("url") or "", ev.get("organizer") or "",
        ]).lower()
        assert "nextthreedays" not in blob
        assert "grace in the burg" not in blob


def test_kind_pages_use_real_counts():
    biz = json.loads((ROOT / "data" / "businesses.json").read_text(encoding="utf-8"))["businesses"]
    pages = collect_kind_pages(biz)
    coffee_bb = next((rows for t, k, rows in pages if t == "Blacksburg" and k["slug"] == "coffee-shops"), [])
    rest_cb = next((rows for t, k, rows in pages if t == "Christiansburg" and k["slug"] == "restaurants"), [])
    assert len(coffee_bb) >= 10
    assert len(rest_cb) >= 20
    hoods = collect_hood_pages(biz)
    names = {(t, h) for t, h, _ in hoods}
    assert ("Blacksburg", "Downtown") in names


def test_index_nav_points_at_new_routes():
    src = (ROOT / "index.html").read_text(encoding="utf-8")
    assert 'href="events/"' in src
    assert 'href="best/"' in src
    assert 'href="add-your-business/"' in src
    assert 'href="get-featured/"' in src
    assert "blacksburgconnect.com" in src
    assert "Get Blacksburg Connect" in src
    assert "noindex" not in src
    assert "www.blacksburgconnect.com/directory" not in src
    assert 'rel="canonical" href="https://directory.blacksburgconnect.com/"' in src
    assert "?id=" in src
    assert "data/removed.json" in src
    assert "data/featured.json" in src


def test_featured_cap_two_per_category():
    ok = [
        {"id": "1", "category": "coffee shop"},
        {"id": "2", "category": "coffee shop"},
        {"id": "3", "category": "restaurant"},
        {"id": "4", "category": "restaurant"},
    ]
    assert FEATURED_CAP == 2
    assert featured_cap_violations(ok) == {}
    over = ok + [{"id": "5", "category": "coffee shop"}]
    assert featured_cap_violations(over)["coffee shop"] == 3


def test_featured_file_starts_empty():
    doc = json.loads((ROOT / "data" / "featured.json").read_text(encoding="utf-8"))
    assert doc.get("featured") == []
    coffee = (ROOT / "best" / "coffee-shops-blacksburg" / "index.html").read_text(encoding="utf-8")
    assert "featured-spots" not in coffee
    assert 'class="badge"' not in coffee
    idx = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "function featuredShown()" in idx
    assert "const rest = shown;" in idx


def test_add_business_mailto_fallback():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    assert cfg.get("add_business_url") in ("", None)
    assert add_business_action(cfg).startswith("mailto:blacksburgconnect@gmail.com")
    html = (ROOT / "add-your-business" / "index.html").read_text(encoding="utf-8")
    assert "Get listed" in html
    assert "Add your business" in html
    feat = (ROOT / "get-featured" / "index.html").read_text(encoding="utf-8")
    assert "$79" in feat
    assert "six-month" in feat.lower() or "Six-month" in feat
    assert "two spots per category" in feat.lower()
    assert "blacksburgconnect@gmail.com" in feat


def test_no_free_in_rendered_output():
    pages = [
        ROOT / "index.html",
        ROOT / "add-your-business" / "index.html",
        ROOT / "get-featured" / "index.html",
        ROOT / "newsletter" / "index.html",
        ROOT / "best" / "coffee-shops-blacksburg" / "index.html",
        ROOT / "events" / "index.html",
        ROOT / "blacksburg" / "index.html",
    ]
    for path in pages:
        text = path.read_text(encoding="utf-8")
        chrome = re.sub(r'<a class="place-card".*?</a>', "", text, flags=re.S)
        chrome = re.sub(r"<script.*?</script>", "", chrome, flags=re.S)
        assert not BANNED.search(chrome), f"{path} has banned copy"
        low = text.lower()
        for word in ("boomerangme", "passkit", "2080loyalty"):
            assert word not in low, path
        assert not re.search(r"\brichie\b", low), path


def test_removed_listings_logged_and_absent():
    from cleanup import load_removed, reason_bucket
    biz = json.loads((ROOT / "data" / "businesses.json").read_text(encoding="utf-8"))
    live = {b["id"] for b in biz["businesses"]}
    removed = load_removed()
    assert removed, "cleanup should log removals"
    for row in removed:
        assert row["id"] and row["name"] and row["reason"]
        assert row["id"] not in live
    # Campus buildings are junk, not live listings.
    assert not any((b.get("category") or "") == "campus building" for b in biz["businesses"])
    buckets = {reason_bucket(r["reason"]) for r in removed}
    assert "duplicate" in buckets
    assert "outside service area" in buckets
    assert any(b.startswith("not a business") for b in buckets)
    towns = {(b.get("town") or "") for b in biz["businesses"]}
    assert "Radford" in towns
    assert "Newport" not in towns and "Roanoke" not in towns
    lion = next(b for b in biz["businesses"] if "Food Lion" in (b.get("name") or "")
                and "1413" in (b.get("address") or ""))
    assert lion["town"] == "Blacksburg"


def test_service_towns_in_copy():
    from cleanup import towns_phrase
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    phrase = towns_phrase(cfg=cfg)
    assert "Radford" in phrase
    idx = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "All towns" in idx
    assert "Both towns" not in idx
    assert "service_towns" in idx
    foot = (ROOT / "get-featured" / "index.html").read_text(encoding="utf-8")
    assert phrase in foot
    assert "newsletter for Blacksburg and Christiansburg." not in foot
    guides = (ROOT / "best" / "index.html").read_text(encoding="utf-8")
    assert phrase in guides
    radford = ROOT / "radford" / "index.html"
    assert radford.exists()


JOE_ID = "503dc8cb-13f9-4b0a-a2ed-65e8d9e7aefe"
def test_official_domain_and_indexable():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    assert cfg["site_url"] == "https://directory.blacksburgconnect.com"
    assert cfg["subscribe_url"] == "https://blacksburgconnect.com/subscribe"
    assert (ROOT / "CNAME").read_text(encoding="utf-8").strip() == "directory.blacksburgconnect.com"
    assert abs_url(cfg, "index.html") == "https://directory.blacksburgconnect.com/"
    assert abs_url(cfg, "index.html?id=abc") == "https://directory.blacksburgconnect.com/?id=abc"
    assert abs_url(cfg, "best/") == "https://directory.blacksburgconnect.com/best/"
    assert subscribe_href(cfg, 1) == "https://blacksburgconnect.com/subscribe"
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    robots = (ROOT / "robots.txt").read_text(encoding="utf-8")
    assert "<loc>https://directory.blacksburgconnect.com/</loc>" in sm
    assert "marthur3.github.io" not in sm
    assert "blacksburgconnect.com/directory" not in sm
    assert "Sitemap: https://directory.blacksburgconnect.com/sitemap.xml" in robots
    assert "Disallow:" not in robots
    coffee = (ROOT / "best" / "coffee-shops-blacksburg" / "index.html").read_text(encoding="utf-8")
    assert 'rel="canonical" href="https://directory.blacksburgconnect.com/best/coffee-shops-blacksburg/"' in coffee
    assert "noindex" not in coffee


JOE_NEEDLES = ("Joe's Diner", "Joe&#x27;s Diner", JOE_ID, "joesdinerva")


def test_joes_diner_absent_from_site():
    biz = json.loads((ROOT / "data" / "businesses.json").read_text(encoding="utf-8"))
    for bucket in ("businesses", "hidden"):
        for b in biz.get(bucket) or []:
            assert b.get("id") != JOE_ID, bucket
            assert norm_name(b.get("name") or "") != "joesdiner", b.get("name")
    for ev in json.loads((ROOT / "events.json").read_text(encoding="utf-8")).get("events") or []:
        assert ev.get("listing_id") != JOE_ID
        assert norm_name(ev.get("venue") or "") != "joesdiner"
    roots = [ROOT / "best", ROOT / "blacksburg", ROOT / "christiansburg", ROOT / "radford",
             ROOT / "events", ROOT / "newsletter", ROOT / "add-your-business", ROOT / "get-featured"]
    files = [ROOT / "sitemap.xml", ROOT / "index.html"]
    for folder in roots:
        files.extend(folder.rglob("*.html"))
    for path in files:
        text = path.read_text(encoding="utf-8")
        for needle in JOE_NEEDLES:
            assert needle not in text, f"{path} still has {needle}"


if __name__ == "__main__":
    tests = [
        test_featured_skips_joes_diner, test_featured_skips_chain_clutter,
        test_neighborhoods_known_streets, test_format_when, test_event_submit_fallback,
        test_always_kinds_even_when_small, test_build_writes_required_routes,
        test_copy_rules_and_jsonld, test_example_events_are_marked,
        test_kind_pages_use_real_counts, test_index_nav_points_at_new_routes,
        test_featured_cap_two_per_category, test_featured_file_starts_empty,
        test_add_business_mailto_fallback, test_no_free_in_rendered_output,
        test_removed_listings_logged_and_absent, test_service_towns_in_copy,
        test_official_domain_and_indexable, test_joes_diner_absent_from_site,
    ]
    for fn in tests:
        fn()
        print("ok", fn.__name__)
    print("all passed")

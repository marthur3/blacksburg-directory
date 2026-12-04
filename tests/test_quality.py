#!/usr/bin/env python3
"""Offline data-quality checks. Live blockers fail; warnings are recorded, not failed."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from cleanup import classify, junk_reason  # noqa: E402
from quality import JOE_ID, scan  # noqa: E402
from refresh import normalize_website  # noqa: E402

CONFIG = json.loads((ROOT / "config.json").read_text())


def _rec(**kw):
    base = {
        "id": "x", "name": "X", "category": "cafe", "address": "1 Main", "town": "Blacksburg",
        "lat": 37.23, "lng": -80.41, "conf": 0.9, "website": "https://example.com",
        "phone": "+15405550101", "flag": "", "group": "Food & Drink",
    }
    base.update(kw)
    return base


def test_normalize_website():
    assert normalize_website("example.com") == "https://example.com"
    assert normalize_website("www.example.com/x") == "https://www.example.com/x"
    assert normalize_website("https://ok.com") == "https://ok.com"
    assert normalize_website("n/a") == ""
    assert normalize_website("") == ""


def test_scan_catches_blockers_on_synthetic_rows():
    rows = [
        _rec(id="ok", name="Gillie's"),
        _rec(id=JOE_ID, name="Joe's Diner"),
        _rec(id="newport", name="Flying Fur", town="Newport"),
        _rec(id="apt", name="Hub", category="apartment", group="Professional Services"),
        _rec(id="cjk", name="にっしんあさだ接骨院", address="浅田町1", phone="+81527550471",
             category="health care", group="Health & Medical"),
        _rec(id="dup-a", name="Same", address="10 Main", conf=0.9),
        _rec(id="dup-b", name="Same", address="10 Main", conf=0.4),
    ]
    cfg = {"service_towns": ["Blacksburg", "Christiansburg", "Radford"],
           "bbox": CONFIG["bbox"], "exclude_ids": [JOE_ID], "exclude_names": ["Joe's Diner"]}
    report = scan(cfg, rows)
    checks = {i["check"] for i in report["blockers"]}
    assert "excluded" in checks
    assert "outside-town" in checks
    assert "junk" in checks
    assert "duplicate-name-address" in checks
    assert report["blocker_count"] >= 4


def test_scan_warnings_do_not_block():
    rows = [
        _rec(id="phone", name="Odd Phone", phone="+13071052"),
        _rec(id="web", name="No Scheme", website="example.com"),
        _rec(id="mis", name="Mislabeled", town="Radford", lat=37.23, lng=-80.42),
        _rec(id="empty-cat", name="No Cat", category="", group="Other"),
        _rec(id="manual-boudreauxs", name="Boudreaux's", source="manual"),
        _rec(id="closed-flag", name="Maybe Closed", flag="Closed?"),
    ]
    cfg = {"service_towns": ["Blacksburg", "Christiansburg", "Radford"], "bbox": CONFIG["bbox"]}
    report = scan(cfg, rows)
    assert report["blocker_count"] == 0
    warns = {i["check"] for i in report["warnings"]}
    assert "malformed-phone" in warns
    assert "malformed-website" in warns
    assert "coord-town-mismatch" in warns
    assert "empty-category" in warns
    assert "manual-add" in warns
    assert "unconfirmed-closed" in warns


def test_junk_reason_keeps_local_sushi_with_japanese_subtitle():
    rec = _rec(
        name="Ocean Samurai Cburg | All-You-Can-Eat Sushi & Hibachi | 海の侍日本料理放题",
        phone="+15407570888",
        category="restaurant",
        address="1 Main St",
    )
    assert junk_reason(rec) is None


def test_live_data_has_no_blockers():
    doc = json.loads((ROOT / "data" / "businesses.json").read_text())
    report = scan(CONFIG, doc.get("businesses") or [])
    assert report["blocker_count"] == 0, report["blockers"][:8]
    towns = {t.lower() for t in CONFIG["service_towns"]}
    for b in doc["businesses"]:
        town = (b.get("town") or "").strip()
        if town:
            assert town.lower() in towns, b
        assert b.get("id") != JOE_ID
        assert junk_reason(b) is None


def test_bbox_covers_radford():
    bbox = CONFIG["bbox"]
    # Downtown Radford and Radford University must be inside the pull window.
    assert bbox["west"] <= -80.58
    assert bbox["south"] <= 37.13 <= bbox["north"]
    assert bbox["east"] >= -80.40


def test_classify_drops_housing_and_foreign_geocoding():
    rows = [
        _rec(id="apt", name="Hub Blacksburg", category="apartment"),
        _rec(id="ok", name="Gillie's"),
    ]
    removed, _flagged = classify(rows, CONFIG)
    assert any(r["id"] == "apt" for r in removed)
    assert not any(r["id"] == "ok" for r in removed)


if __name__ == "__main__":
    tests = [
        test_normalize_website, test_scan_catches_blockers_on_synthetic_rows,
        test_scan_warnings_do_not_block, test_junk_reason_keeps_local_sushi_with_japanese_subtitle,
        test_bbox_covers_radford, test_classify_drops_housing_and_foreign_geocoding,
        test_live_data_has_no_blockers,
    ]
    for fn in tests:
        fn()
        print("ok", fn.__name__)
    print("all passed")

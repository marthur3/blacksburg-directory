#!/usr/bin/env python3
"""Offline checks for grouping, overrides, and the fixture pull. No S3."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from cleanup import (  # noqa: E402
    OUTSIDE_REASON, apply_cleanup, classify, fill_missing_towns, infer_town,
    reason_bucket, service_towns, summary_counts, towns_phrase,
)
from groups import GROUPS, assign_group, is_excluded  # noqa: E402
from refresh import apply_overrides, drop_excluded, latest_release, pull, to_record  # noqa: E402

CONFIG = json.loads((ROOT / "config.json").read_text())


def test_groups():
    assert assign_group("coffee_shop") == "Food & Drink"
    assert assign_group("barber") == "Beauty & Personal Care"
    assert assign_group("veterinarian") == "Pets"
    assert assign_group("auto_parts_store") == "Auto"
    assert assign_group("christian place of worship") == "Community & Civic"
    assert assign_group("historic site") == "Arts & Entertainment"
    assert assign_group("zzz_unknown") == "Other"
    assert "Other" in GROUPS


def test_fixture_pull():
    rows = pull(str(ROOT / "tests/fixture.parquet"))
    recs = [to_record(r) for r in rows]
    kept = {r["id"]: r for r in recs if r}
    assert "t5" not in kept, "permanently_closed should be dropped"
    assert "t6" not in kept, "low confidence should be dropped"
    assert "t7" not in kept, "outside bbox should not be pulled"
    assert set(kept) == {"t1", "t2", "t3", "t4", "t8", "t9"}
    assert kept["t1"]["group"] == "Food & Drink"
    assert kept["t2"]["group"] == "Beauty & Personal Care"
    assert kept["t3"]["group"] == "Food & Drink"
    assert kept["t4"]["group"] == "Auto"
    assert kept["t8"]["group"] == "Pets"
    assert kept["t9"]["group"] == "Other"
    assert kept["t1"]["town"] == "Blacksburg"
    assert kept["t4"]["town"] == "Christiansburg"


def test_overrides_add_and_hide(tmp_path=None):
    import refresh as refresh_mod
    csv_path = ROOT / "tests" / "_overrides_tmp.csv"
    csv_path.write_text(
        "action,id,name,group,category,address,town,lat,lng,website,phone,google_place_id,notes\n"
        "hide,gone,,,,,,,,,,\n"
        "add,manual-cafe,Test Added Cafe,Food & Drink,cafe,1 Main,Blacksburg,37.23,-80.41,,,,\n",
        encoding="utf-8",
    )
    old = refresh_mod.OVERRIDES
    refresh_mod.OVERRIDES = csv_path
    try:
        records = {
            "gone": {"id": "gone", "name": "Drop me", "group": "Other"},
            "keep-me": {"id": "keep-me", "name": "Stay", "group": "Other"},
        }
        apply_overrides(records)
        assert "gone" not in records
        assert "keep-me" in records
        assert records["manual-cafe"]["name"] == "Test Added Cafe"
        assert records["manual-cafe"]["group"] == "Food & Drink"
    finally:
        refresh_mod.OVERRIDES = old
        csv_path.unlink(missing_ok=True)


def test_drop_landmarks():
    row = {
        "id": "mtn",
        "names": {"primary": "Brush Mountain"},
        "confidence": 1,
        "operating_status": "open",
        "basic_category": "mountain",
        "taxonomy": {},
        "categories": {},
        "addresses": [{"freeform": "x", "locality": "Blacksburg"}],
        "bbox": {"ymin": 37.2, "xmin": -80.4},
        "websites": [],
        "phones": [],
        "socials": [],
    }
    assert to_record(row) is None
    row["basic_category"] = "coffee_shop"
    rec = to_record(row)
    assert rec and rec["group"] == "Food & Drink"


def test_kind_rules_flags_and_history():
    import refresh as refresh_mod
    from groups import group_for
    assert group_for("hardware_home_and_garden_store", "", "Bed Bath & Beyond") == "Shopping"
    assert group_for("wellness_service") == "Beauty & Personal Care"
    assert group_for("", "", "Test Pizza Place") == "Food & Drink"

    csv_path = ROOT / "tests" / "_overrides_tmp.csv"
    csv_path.write_text(
        "action,id,name,group,category,address,town,lat,lng,website,phone,google_place_id,notes,flag\n"
        "rule-group,,,Community & Civic,historic site,,,,,,,,,\n"
        "rule-hide,,,,parking,,,,,,,,not useful,\n"
        "edit,h2,,Lodging,,,,,,,,,B&B in a historic house,follow up\n"
        "edit,p2,,,,,,,,,,,,\n"
        "edit,n1,,,,,,,,,,,-,\n"
        "hide,h3,,,,,,,,,,,closed,\n",
        encoding="utf-8",
    )
    def rec(rid, cat, group, notes=""):
        return {"id": rid, "name": rid, "group": group, "category": cat, "notes": notes,
                "flag": "", "source": "overture"}
    old = refresh_mod.OVERRIDES
    refresh_mod.OVERRIDES = csv_path
    try:
        records = {r["id"]: r for r in [
            rec("h1", "historic site", "Arts & Entertainment"),
            rec("h2", "historic site", "Arts & Entertainment"),
            rec("h3", "historic site", "Arts & Entertainment"),
            rec("p1", "parking", "Other"), rec("p2", "parking", "Other"),
            rec("n1", "bar", "Food & Drink", notes="old note"),
        ]}
        hidden, rules = apply_overrides(records)
        assert records["h1"]["group"] == "Community & Civic"      # kind rule
        assert records["h1"]["was_group"] == "Arts & Entertainment"
        assert records["h2"]["group"] == "Lodging"                 # listing beats rule
        assert records["h2"]["flag"] == "follow up"
        assert "p1" not in records and "p2" in records             # listing edit restores
        assert records["n1"]["notes"] == ""                        # "-" clears
        by = {h["id"]: h for h in hidden}
        assert by["p1"]["hidden_by"] == "kind" and by["h3"]["hidden_by"] == "listing"
        assert by["h3"]["hidden_reason"] == "closed"
        assert {"kind": "parking", "hide": True} in rules
        assert {"kind": "historic site", "group": "Community & Civic"} in rules
    finally:
        refresh_mod.OVERRIDES = old
        csv_path.unlink(missing_ok=True)


def test_existing_overrides_still_hide():
    """Real overrides.csv hide rows must still drop those listings."""
    records = {
        "6fc3b67c-e7f8-49be-9a65-e7969d1c4b2d": {
            "id": "6fc3b67c-e7f8-49be-9a65-e7969d1c4b2d", "name": "Aerie",
            "group": "Shopping", "category": "store", "source": "overture",
        },
        "126701a9-81ff-4167-80c6-c6f215a63758": {
            "id": "126701a9-81ff-4167-80c6-c6f215a63758", "name": "Lin Yue Chuan",
            "group": "Food & Drink", "category": "restaurant", "source": "overture",
        },
        "1aaf31cf-3a61-4c9f-b688-bf4416059bd3": {
            "id": "1aaf31cf-3a61-4c9f-b688-bf4416059bd3", "name": "Owens dup",
            "group": "Food & Drink", "category": "restaurant", "source": "overture",
        },
        "keep": {"id": "keep", "name": "Stay", "group": "Other", "category": "x", "source": "overture"},
        "609fe9df-6bb0-4b2d-af97-942faacfd691": {
            "id": "609fe9df-6bb0-4b2d-af97-942faacfd691", "name": "Bits and Pieces Music Barn",
            "group": "Arts & Entertainment", "category": "music venue", "source": "overture",
        },
        "670de97b-a6d4-4324-aab0-35edb31af35f": {
            "id": "670de97b-a6d4-4324-aab0-35edb31af35f", "name": "smart Start Blcksbrgva",
            "group": "Auto", "category": "vehicle parts store", "source": "overture",
        },
    }
    hidden, _rules = apply_overrides(records)
    assert "keep" in records
    for rid in ("6fc3b67c-e7f8-49be-9a65-e7969d1c4b2d",
                "126701a9-81ff-4167-80c6-c6f215a63758",
                "1aaf31cf-3a61-4c9f-b688-bf4416059bd3",
                "609fe9df-6bb0-4b2d-af97-942faacfd691",
                "670de97b-a6d4-4324-aab0-35edb31af35f"):
        assert rid not in records
        assert any(h["id"] == rid for h in hidden)


def test_latest_release_url():
    # Stay offline in CI. Two jobs hitting STAC at once got HTTP 429 on pull_request.
    assert CONFIG["releases_url"] == "https://stac.overturemaps.org/catalog.json"
    assert latest_release.__doc__
    src = Path(latest_release.__code__.co_filename).read_text(encoding="utf-8")
    start = src.index("def latest_release")
    body = src[start:src.index("\ndef ", start + 1)]
    assert "429" in body
    assert "retrying" in body


def _rec(**kw):
    base = {"id": "x", "name": "X", "category": "cafe", "address": "1 Main", "town": "Blacksburg",
            "conf": 0.9, "website": "", "phone": "", "flag": "", "group": "Food & Drink"}
    base.update(kw)
    return base


def test_cleanup_junk_duplicates_and_flags():
    rows = [
        _rec(id="hall", name="Lane Hall", category="campus building"),
        _rec(id="lot", name="Perry Street Parking Garage", category="parking"),
        _rec(id="atm", name="Bank of America ATM", category="bank or credit union"),
        _rec(id="keep-a", name="Same Shop", address="10 Main St", conf=0.95, website="https://x.example"),
        _rec(id="dup-a", name="Same Shop", address="10 Main St", conf=0.4),
        _rec(id="newport", name="Flying Fur", town="Newport", category="animal or pet service"),
        _rec(id="radford", name="The CF Group", town="Radford", category="financial service"),
        _rec(id="closed", name="Maybe Closed Cafe", flag="Closed?"),
        _rec(id="bb", name="Gillie's", town="Blacksburg"),
        _rec(id="apt", name="Hub Blacksburg", category="apartment"),
        _rec(id="hist-apt", name="Vue Apartments", category="historic site"),
        _rec(id="cjk", name="にっしんあさだ接骨院", address="浅田町東前田36-8-2", category="health care"),
        _rec(id="zambia", name="Palmridge Properties Limited - Kabwe", phone="+260773002988"),
        _rec(id="pin-a", name="Atlantic Union Bank", address="105 Arbor Dr", lat=37.13, lng=-80.41, conf=0.9, website="https://x.example"),
        _rec(id="pin-b", name="Atlantic Union Bank", address="105 Arbor Dr NE", lat=37.13, lng=-80.41, conf=0.4),
        _rec(id="lion", name="Food Lion", town="", address="1413 N. Main Street"),
        _rec(id="blink", name="Blink", town="", address=""),
    ]
    cfg = {"service_towns": ["Blacksburg", "Christiansburg", "Radford"]}
    removed, flagged = classify(rows, cfg)
    ids = {r["id"] for r in removed}
    assert "hall" in ids and "lot" in ids and "atm" in ids and "dup-a" in ids
    assert "keep-a" not in ids
    assert "newport" in ids, "towns outside the service area are removed"
    assert next(r["reason"] for r in removed if r["id"] == "newport") == OUTSIDE_REASON
    assert "radford" not in ids
    assert "closed" not in ids, "Closed? is not confirmed permanently_closed"
    assert "bb" not in ids
    assert "apt" in ids, "housing is dropped, not flagged"
    assert "hist-apt" in ids
    assert "cjk" in ids
    assert "zambia" in ids
    assert "pin-b" in ids and "pin-a" not in ids
    assert "lion" not in ids
    assert next(r for r in rows if r["id"] == "lion")["town"] == "Blacksburg"
    assert "blink" not in ids
    flag_ids = {f["id"] for f in flagged}
    assert "newport" not in flag_ids
    assert "closed" in flag_ids
    assert "apt" not in flag_ids
    assert "blink" in flag_ids
    assert "lion" not in flag_ids
    counts = dict(summary_counts(removed))
    assert counts["duplicate"] == 2
    assert counts["not a business (campus building)"] == 1
    assert counts[OUTSIDE_REASON] == 1
    assert reason_bucket("duplicate of Same Shop (keep-a)") == "duplicate"


def test_cleanup_keeps_service_towns():
    cfg = {"service_towns": ["Blacksburg", "Christiansburg", "Radford"]}
    rows = [
        _rec(id="1", name="A", town="Blacksburg"),
        _rec(id="2", name="B", town="Christiansburg"),
        _rec(id="3", name="C", town="Radford"),
    ]
    removed, flagged = classify(rows, cfg)
    assert removed == []
    assert flagged == []
    assert service_towns(CONFIG) == {
        "blacksburg": "Blacksburg",
        "christiansburg": "Christiansburg",
        "radford": "Radford",
    }
    assert towns_phrase(cfg=CONFIG) == "Blacksburg, Christiansburg, and Radford"
    assert towns_phrase(["Blacksburg", "Christiansburg"]) == "Blacksburg and Christiansburg"


def test_fill_town_from_address_or_zip():
    cfg = {"service_towns": ["Blacksburg", "Christiansburg", "Radford"]}
    lion = _rec(id="lion", name="Food Lion", town="", address="1413 N. Main Street")
    zip_row = _rec(id="zip", name="Zip Cafe", town="", address="1 Oak", zip="24141")
    empty = _rec(id="empty", name="Blink", town="", address="")
    fill_missing_towns([lion, zip_row, empty], cfg)
    assert lion["town"] == "Blacksburg"
    assert zip_row["town"] == "Radford"
    assert empty["town"] == ""
    assert infer_town(empty, service_towns(cfg)) == ""


def test_apply_cleanup_accepts_id_keyed_dict():
    """records is id -> listing. Iterating the dict must not treat keys as rows."""
    import tempfile
    from pathlib import Path
    import cleanup as cleanup_mod
    orig_removed, orig_flagged = cleanup_mod.REMOVED_PATH, cleanup_mod.FLAGGED_PATH
    with tempfile.TemporaryDirectory() as tmp:
        cleanup_mod.REMOVED_PATH = Path(tmp) / "removed.json"
        cleanup_mod.FLAGGED_PATH = Path(tmp) / "flagged.json"
        try:
            records = {
                "keep": _rec(id="keep", name="Keep Me", town="Blacksburg"),
                "out": _rec(id="out", name="Far Away", town="Newport"),
            }
            cfg = {"service_towns": ["Blacksburg", "Christiansburg", "Radford"]}
            apply_cleanup(records, cfg)
            assert "keep" in records
            assert "out" not in records
        finally:
            cleanup_mod.REMOVED_PATH = orig_removed
            cleanup_mod.FLAGGED_PATH = orig_flagged


def test_exclude_joes_diner():
    rec = {"id": "503dc8cb-13f9-4b0a-a2ed-65e8d9e7aefe", "name": "Joe's Diner"}
    assert is_excluded(CONFIG, rec)
    assert is_excluded(CONFIG, {"id": "other", "name": "Joe’s Diner"})  # curly apostrophe
    records = {rec["id"]: rec, "keep": {"id": "keep", "name": "Stay"}}
    hidden = drop_excluded(records, [dict(rec)], CONFIG)
    assert rec["id"] not in records
    assert "keep" in records
    assert hidden == []


if __name__ == "__main__":
    tests = [test_groups, test_fixture_pull, test_overrides_add_and_hide, test_kind_rules_flags_and_history,
             test_existing_overrides_still_hide, test_drop_landmarks, test_latest_release_url,
             test_cleanup_junk_duplicates_and_flags, test_cleanup_keeps_service_towns,
             test_fill_town_from_address_or_zip, test_apply_cleanup_accepts_id_keyed_dict,
             test_exclude_joes_diner]
    for fn in tests:
        fn()
        print("ok", fn.__name__)
    print("all passed")

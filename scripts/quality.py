#!/usr/bin/env python3
"""Data-quality audit for the published directory.

Blockers fail CI and the refresh job. Warnings are written to
data/quality-report.json for review; they do not fail the build.

Usage:
  python scripts/quality.py
  python scripts/quality.py --write
  python scripts/quality.py --check-urls --url-sample 40
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import pathlib
import random
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from cleanup import (  # noqa: E402
    addr_key, coord_dup_key, foreign_phone, is_excluded, is_placeholder_address,
    is_placeholder_name, junk_reason, name_key, nanp_digits, service_town_list,
)
from groups import GROUPS  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
BIZ_PATH = ROOT / "data" / "businesses.json"
REPORT_PATH = ROOT / "data" / "quality-report.json"
CONFIG_PATH = ROOT / "config.json"
FEATURED_PATH = ROOT / "data" / "featured.json"

# Rough boxes used only to catch a town label that does not match the pin.
# Overlap on the Blacksburg/Christiansburg line is ignored.
TOWN_BOXES = {
    "Blacksburg": {"west": -80.49, "east": -80.355, "south": 37.185, "north": 37.29},
    "Christiansburg": {"west": -80.49, "east": -80.34, "south": 37.10, "north": 37.165},
    "Radford": {"west": -80.61, "east": -80.52, "south": 37.105, "north": 37.16},
}

WORSHIP = re.compile(r"church|worship|mosque|synagogue|temple", re.I)
FOOD_CAT = re.compile(r"restaurant|cafe|coffee|bar|brewery|diner", re.I)
GARBLED = re.compile(r"[A-Za-z]{8,}")
CONTROL_OR_MOJIBAKE = re.compile(r"[\ufffd\x00-\x08\x0b\x0c\x0e-\x1f]|â€|Ã.|Â ")
JOE_ID = "503dc8cb-13f9-4b0a-a2ed-65e8d9e7aefe"


def point_in_box(lat: float, lng: float, box: dict) -> bool:
    return box["south"] <= lat <= box["north"] and box["west"] <= lng <= box["east"]


def likely_town(lat: float, lng: float) -> str:
    hits = [name for name, box in TOWN_BOXES.items() if point_in_box(lat, lng, box)]
    return hits[0] if len(hits) == 1 else ""


def in_bbox(lat: float, lng: float, bbox: dict, slop: float = 0.002) -> bool:
    return (bbox["west"] - slop <= lng <= bbox["east"] + slop
            and bbox["south"] - slop <= lat <= bbox["north"] + slop)


def issue(check: str, severity: str, rec: dict, detail: str) -> dict:
    return {
        "check": check,
        "severity": severity,
        "id": rec.get("id") or "",
        "name": rec.get("name") or "",
        "detail": detail,
        "town": rec.get("town") or "",
        "category": rec.get("category") or "",
        "address": rec.get("address") or "",
    }


def load_doc() -> tuple[dict, dict]:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    doc = json.loads(BIZ_PATH.read_text(encoding="utf-8"))
    return cfg, doc


def scan(cfg: dict, businesses: list[dict], *, check_urls: bool = False,
         url_sample: int = 40) -> dict:
    towns = {t.lower() for t in service_town_list(cfg)}
    bbox = cfg.get("bbox") or {}
    issues: list[dict] = []

    by_na: dict[tuple, list[dict]] = defaultdict(list)
    by_coord: dict[tuple, list[dict]] = defaultdict(list)
    by_phone: dict[str, list[dict]] = defaultdict(list)
    for rec in businesses:
        nk, ak = name_key(rec.get("name") or ""), addr_key(rec.get("address") or "")
        town = (rec.get("town") or "").strip().lower()
        if nk and ak:
            by_na[(nk, ak, town)].append(rec)
        ck = coord_dup_key(rec)
        if ck:
            by_coord[ck].append(rec)
        digits = nanp_digits(rec.get("phone") or "")
        if digits:
            by_phone[digits].append(rec)

    for rec in businesses:
        rid, name = rec.get("id") or "", rec.get("name") or ""
        town = (rec.get("town") or "").strip()
        cat = (rec.get("category") or "").strip()
        group = rec.get("group") or ""
        address = rec.get("address") or ""
        website = rec.get("website") or ""
        phone = rec.get("phone") or ""

        if is_excluded(cfg, rec) or rid == JOE_ID or name_key(name) == "joesdiner":
            issues.append(issue("excluded", "block", rec, "excluded listing is still live"))
            continue
        if is_placeholder_name(name):
            issues.append(issue("empty-name", "block", rec, "empty or placeholder name"))
            continue
        reason = junk_reason(rec)
        if reason:
            issues.append(issue("junk", "block", rec, reason))
            continue
        if town and town.lower() not in towns:
            issues.append(issue("outside-town", "block", rec, f"town {town!r} is outside the service area"))
        try:
            lat, lng = float(rec["lat"]), float(rec["lng"])
        except (KeyError, TypeError, ValueError):
            issues.append(issue("outside-bbox", "block", rec, "missing coordinates"))
            lat = lng = None
        if lat is not None and bbox and not in_bbox(lat, lng, bbox):
            issues.append(issue("outside-bbox", "block", rec, f"pin {lat},{lng} is outside bbox"))
        if lat is not None and town and town.lower() in towns:
            guessed = likely_town(lat, lng)
            if guessed and guessed.lower() != town.lower():
                issues.append(issue(
                    "coord-town-mismatch", "warn", rec,
                    f"labeled {town}, pin sits in {guessed}",
                ))
        if CONTROL_OR_MOJIBAKE.search(name):
            issues.append(issue("encoding-junk", "warn", rec, f"odd characters in name {name!r}"))
        for token in GARBLED.findall(name):
            vowels = len(re.findall(r"[aeiouyAEIOUY]", token))
            if len(token) >= 10 and vowels / len(token) < 0.12:
                issues.append(issue("garbled-name", "warn", rec, f"low-vowel token {token!r}"))
                break
        if phone and not nanp_digits(phone):
            if foreign_phone(phone):
                issues.append(issue("foreign-phone", "block", rec, f"non-US phone {phone}"))
            else:
                issues.append(issue("malformed-phone", "warn", rec, f"phone {phone!r} is not a 10-digit US number"))
        if website and not re.match(r"https?://", website, re.I):
            issues.append(issue("malformed-website", "warn", rec, f"website {website!r} has no scheme"))
        if not address.strip() or is_placeholder_address(address):
            issues.append(issue("missing-address", "warn", rec, "address is empty"))
        if not town:
            issues.append(issue("missing-town", "warn", rec, "town is empty"))
        if not cat:
            issues.append(issue("empty-category", "warn", rec, f"no category; grouped as {group}"))
        if group not in GROUPS:
            issues.append(issue("bad-group", "block", rec, f"unknown group {group!r}"))
        if WORSHIP.search(cat) and group == "Food & Drink":
            issues.append(issue("category-mismatch", "warn", rec, "place of worship grouped as Food & Drink"))
        if FOOD_CAT.search(cat) and group == "Community & Civic":
            issues.append(issue("category-mismatch", "warn", rec, "food listing grouped as Community & Civic"))
        source = (rec.get("source") or "").strip()
        if source == "manual":
            issues.append(issue(
                "manual-add", "warn", rec,
                "not in the latest Overture pull; kept via overrides.csv add",
            ))
        elif source and source not in {"overture", "overture+edit"}:
            issues.append(issue("stale-source", "warn", rec, f"unexpected source {source!r}"))
        flags = (rec.get("flag") or "").lower()
        if "closed" in flags:
            issues.append(issue(
                "unconfirmed-closed", "warn", rec,
                "flagged Closed? in overrides; still live until hidden",
            ))
        if "duplicate" in flags:
            issues.append(issue(
                "unconfirmed-duplicate", "warn", rec,
                "flagged Duplicate? in overrides; not a same-name+address pair",
            ))

    for key, rows in by_na.items():
        if len(rows) < 2:
            continue
        for rec in rows:
            others = [r["id"] for r in rows if r["id"] != rec["id"]]
            issues.append(issue("duplicate-name-address", "block", rec, f"same name+address as {others}"))
    for key, rows in by_coord.items():
        if len(rows) < 2:
            continue
        for rec in rows:
            others = [r["id"] for r in rows if r["id"] != rec["id"]]
            issues.append(issue("duplicate-name-coords", "block", rec, f"same name+pin as {others}"))
    for digits, rows in by_phone.items():
        if len(rows) < 2:
            continue
        names = {name_key(r.get("name") or "") for r in rows}
        if len(names) != 1:
            continue
        addrs = {addr_key(r.get("address") or "") for r in rows}
        if len(addrs) == 1:
            continue  # already a name+address duplicate
        # Same shop name, same phone, different street: often two pins for one place.
        issues.append(issue(
            "duplicate-phone-same-name", "warn", rows[0],
            f"{len(rows)} listings share {digits}: " + "; ".join(r.get("address") or "?" for r in rows[:4]),
        ))

    # Near-duplicate pins with similar names, for the report only.
    cells: dict[tuple, list[dict]] = defaultdict(list)
    for rec in businesses:
        try:
            lat, lng = float(rec["lat"]), float(rec["lng"])
        except (KeyError, TypeError, ValueError):
            continue
        cells[(round(lat * 4000), round(lng * 4000))].append(rec)
    seen_pairs: set[tuple[str, str]] = set()
    for rows in cells.values():
        if len(rows) < 2:
            continue
        for i, a in enumerate(rows):
            for b in rows[i + 1 :]:
                pair = tuple(sorted((a["id"], b["id"])))
                if pair in seen_pairs:
                    continue
                na, nb = name_key(a.get("name") or ""), name_key(b.get("name") or "")
                if not na or not nb or na == nb:
                    continue
                if na not in nb and nb not in na:
                    continue
                dlat = (a["lat"] - b["lat"]) * 111_000
                dlng = (a["lng"] - b["lng"]) * 111_000 * math.cos(math.radians(a["lat"]))
                if math.hypot(dlat, dlng) > 30:
                    continue
                seen_pairs.add(pair)
                issues.append(issue(
                    "near-duplicate", "warn", a,
                    f"within 30m of {b.get('name')} ({b.get('id')})",
                ))

    if FEATURED_PATH.exists():
        featured = json.loads(FEATURED_PATH.read_text(encoding="utf-8")).get("featured") or []
        live = {r["id"]: r for r in businesses}
        by_cat: Counter[str] = Counter()
        for row in featured:
            rid = row.get("id") or ""
            rec = live.get(rid) or {"id": rid, "name": rid}
            if rid not in live:
                issues.append(issue("featured-missing", "block", rec, "featured id is not a live listing"))
            if is_excluded(cfg, rec) or name_key(rec.get("name") or "") == "joesdiner":
                issues.append(issue("featured-excluded", "block", rec, "featured listing is excluded"))
            cat = (row.get("category") or rec.get("category") or "").strip().lower()
            if cat:
                by_cat[cat] += 1
        for cat, n in by_cat.items():
            if n > 2:
                issues.append(issue(
                    "featured-cap", "block",
                    {"id": "", "name": cat},
                    f"{n} featured rows in {cat}; cap is 2",
                ))

    if check_urls:
        issues.extend(_check_urls(businesses, url_sample))

    blockers = [i for i in issues if i["severity"] == "block"]
    warnings = [i for i in issues if i["severity"] == "warn"]
    counts = {
        "block": dict(Counter(i["check"] for i in blockers)),
        "warn": dict(Counter(i["check"] for i in warnings)),
    }
    return {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "listed": len(businesses),
        "blocker_count": len(blockers),
        "warning_count": len(warnings),
        "counts": counts,
        "blockers": blockers,
        "warnings": warnings,
    }


def _check_urls(businesses: list[dict], sample: int) -> list[dict]:
    urls = []
    for rec in businesses:
        web = rec.get("website") or ""
        if re.match(r"https?://", web, re.I):
            urls.append(rec)
    if not urls:
        return []
    sample = max(1, min(sample, len(urls)))
    rng = random.Random(0)  # stable sample so a refresh does not thrash
    chosen = urls if len(urls) <= sample else rng.sample(urls, sample)
    out = []
    for rec in chosen:
        url = rec["website"]
        status, err = _probe_url(url)
        time.sleep(0.15)
        if status in {0, 404, 410} or (status >= 500 and status < 600):
            out.append(issue("broken-website", "warn", rec, f"{url} → {status} {err or ''}".strip()))
        elif status == 403:
            out.append(issue("website-blocked", "warn", rec, f"{url} returned 403 (may still work in a browser)"))
    return out


def _probe_url(url: str, timeout: int = 8) -> tuple[int, str]:
    headers = {"User-Agent": "blacksburg-directory-quality/1.0 (+https://directory.blacksburgconnect.com)"}
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, ""
        except urllib.error.HTTPError as e:
            if e.code in {405, 403} and method == "HEAD":
                continue
            return e.code, e.reason
        except Exception as e:
            return 0, str(e)[:120]
    return 0, "unreachable"


def print_summary(report: dict) -> None:
    print(f"{report['listed']} listings, {report['blocker_count']} blockers, {report['warning_count']} warnings")
    for sev in ("block", "warn"):
        counts = report["counts"].get(sev) or {}
        if not counts:
            continue
        print(f"## {sev}")
        for check, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"{n}\t{check}")
    if report["blockers"]:
        print("## blocker examples")
        for row in report["blockers"][:15]:
            print(f"- [{row['check']}] {row['name']}: {row['detail']}")


def write_report(report: dict) -> None:
    slim = dict(report)
    # Keep the committed report small: counts plus a cap of examples per check.
    slim["blockers"] = _cap_examples(report["blockers"], 25)
    slim["warnings"] = _cap_examples(report["warnings"], 8)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(slim, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _cap_examples(rows: list[dict], per_check: int) -> list[dict]:
    seen: Counter[str] = Counter()
    out = []
    for row in rows:
        check = row["check"]
        if seen[check] >= per_check:
            continue
        seen[check] += 1
        out.append(row)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="write data/quality-report.json")
    ap.add_argument("--check-urls", action="store_true")
    ap.add_argument("--url-sample", type=int, default=40)
    args = ap.parse_args()
    cfg, doc = load_doc()
    report = scan(cfg, doc.get("businesses") or [], check_urls=args.check_urls, url_sample=args.url_sample)
    report["release"] = doc.get("release") or ""
    print_summary(report)
    if args.write:
        write_report(report)
        print(f"Wrote {REPORT_PATH.relative_to(ROOT)}")
    if report["blocker_count"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

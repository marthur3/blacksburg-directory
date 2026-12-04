#!/usr/bin/env python3
"""Flag and remove listings that do not belong in the public directory.

Removals are logged in data/removed.json (id, name, reason) so old ?id= URLs
can redirect. Borderline towns and unconfirmed Closed?/Duplicate? flags are
written to data/flagged.json for review — they are not dropped.

Usage:
  python scripts/cleanup.py            # classify current businesses.json, write logs, apply
  python scripts/cleanup.py --dry-run  # print counts, do not write
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from groups import is_excluded  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
BIZ_PATH = ROOT / "data" / "businesses.json"
REMOVED_PATH = ROOT / "data" / "removed.json"
FLAGGED_PATH = ROOT / "data" / "flagged.json"
CONFIG_PATH = ROOT / "config.json"

KEEP_TOWNS = {"blacksburg", "christiansburg"}
JUNK_CATS = {
    "parking": "not a business (parking)",
    "campus building": "not a business (campus building)",
    "train station": "not a business (train station)",
    "airport": "not a business (airport)",
}
HOUSING_CATS = {"apartment", "condominium"}
ATM_NAME = re.compile(r"\b(?:bitcoin\s+)?(?:eco)?atm\b|\becoatm\b|\bcoinstar\b", re.I)


def name_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def addr_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def junk_reason(rec: dict) -> str | None:
    cat = (rec.get("category") or "").strip().lower()
    name = rec.get("name") or ""
    if cat in JUNK_CATS:
        return JUNK_CATS[cat]
    if cat == "atm":
        return "not a business (atm or kiosk)"
    if ATM_NAME.search(name):
        return "not a business (atm or kiosk)"
    if "railroad crossing" in name.lower():
        return "not a business (railroad crossing)"
    return None


def keep_score(rec: dict) -> tuple:
    """Higher is better when choosing which duplicate to keep."""
    return (
        float(rec.get("conf") or 0),
        int(str(rec.get("website") or "").startswith("http")),
        int(bool(rec.get("phone"))),
        # Stable tie-break so the same id wins across runs.
        "" if not rec.get("id") else str(rec["id"]),
    )


def classify(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return (removals, flags). Does not mutate records."""
    removed: list[dict] = []
    flagged: list[dict] = []
    junk_ids = set()

    for rec in records:
        reason = junk_reason(rec)
        if reason:
            removed.append(_entry(rec, reason))
            junk_ids.add(rec.get("id"))

    remain = [r for r in records if r.get("id") not in junk_ids]
    by_key: dict[tuple, list[dict]] = defaultdict(list)
    for rec in remain:
        key = (name_key(rec.get("name") or ""), addr_key(rec.get("address") or ""),
               (rec.get("town") or "").strip().lower())
        if key[0] and key[1]:
            by_key[key].append(rec)

    for _key, rows in by_key.items():
        if len(rows) < 2:
            continue
        ranked = sorted(rows, key=keep_score, reverse=True)
        keep = ranked[0]
        for rec in ranked[1:]:
            removed.append(_entry(rec, f"duplicate of {keep.get('name')} ({keep.get('id')})"))

    removed_ids = {r["id"] for r in removed}
    for rec in records:
        if rec.get("id") in removed_ids:
            continue
        town = (rec.get("town") or "").strip()
        if town.lower() not in KEEP_TOWNS:
            label = town or "(none)"
            flagged.append(_entry(
                rec,
                f"town is {label}; not dropped (Blacksburg and Christiansburg stay listed)",
            ))
        cat = (rec.get("category") or "").strip().lower()
        if cat in HOUSING_CATS:
            flagged.append(_entry(rec, f"housing ({cat}); review whether it belongs"))
        flags = (rec.get("flag") or "").lower()
        if "closed" in flags:
            flagged.append(_entry(
                rec,
                "flagged Closed? in overrides; not confirmed permanently_closed, not dropped",
            ))
        if "duplicate" in flags:
            flagged.append(_entry(
                rec,
                "flagged Duplicate? in overrides; not a same-name+address pair, not dropped",
            ))

    removed.sort(key=lambda r: ((r.get("reason") or "").lower(), (r.get("name") or "").lower()))
    flagged.sort(key=lambda r: ((r.get("reason") or "").lower(), (r.get("name") or "").lower()))
    return removed, flagged


def _entry(rec: dict, reason: str) -> dict:
    return {
        "id": rec.get("id") or "",
        "name": rec.get("name") or "",
        "reason": reason,
        "group": rec.get("group") or "",
        "category": rec.get("category") or "",
        "town": rec.get("town") or "",
        "address": rec.get("address") or "",
    }


def reason_bucket(reason: str) -> str:
    if (reason or "").startswith("duplicate of "):
        return "duplicate"
    return reason or "other"


def summary_counts(removed: list[dict]) -> list[tuple[str, int]]:
    counts = Counter(reason_bucket(r.get("reason") or "") for r in removed)
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def load_removed() -> list[dict]:
    if not REMOVED_PATH.exists():
        return []
    doc = json.loads(REMOVED_PATH.read_text(encoding="utf-8"))
    return list(doc.get("removed") or [])


def load_flagged() -> list[dict]:
    if not FLAGGED_PATH.exists():
        return []
    doc = json.loads(FLAGGED_PATH.read_text(encoding="utf-8"))
    return list(doc.get("flagged") or [])


def merge_historical(new_rows: list[dict], old_rows: list[dict], live_ids: set[str]) -> list[dict]:
    """Keep redirect rows for ids no longer in the live feed."""
    by_id = {r["id"]: r for r in new_rows if r.get("id")}
    for row in old_rows:
        rid = row.get("id") or ""
        if rid and rid not in live_ids and rid not in by_id:
            by_id[rid] = row
    return sorted(by_id.values(), key=lambda r: ((r.get("reason") or "").lower(), (r.get("name") or "").lower()))


def write_logs(removed: list[dict], flagged: list[dict]) -> None:
    REMOVED_PATH.parent.mkdir(parents=True, exist_ok=True)
    REMOVED_PATH.write_text(
        json.dumps({"removed": removed}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    FLAGGED_PATH.write_text(
        json.dumps({"flagged": flagged}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def drop_removed_ids(records: dict[str, dict], removed: list[dict]) -> None:
    for row in removed:
        records.pop(row.get("id"), None)


def apply_cleanup(records: dict[str, dict], cfg: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Classify current records, drop removals, write removed.json and flagged.json.

    Listings in config exclude_ids / exclude_names are already gone and stay gone.
    Historical removed.json rows whose ids are no longer in the feed are kept so
    old listing URLs can still redirect.
    """
    cfg = cfg if cfg is not None else json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    live = [r for r in records.values() if not is_excluded(cfg, r)]
    live_ids = {r.get("id") for r in records}
    newly, flagged = classify(live)
    historical = load_removed()
    removed = merge_historical(newly, historical, live_ids)
    drop_removed_ids(records, newly)
    write_logs(removed, flagged)
    return removed, flagged


def print_summary(removed: list[dict], flagged: list[dict]) -> None:
    print(f"{len(removed)} removals, {len(flagged)} flagged for review")
    print("reason\tcount")
    for reason, n in summary_counts(removed):
        print(f"{reason}\t{n}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    doc = json.loads(BIZ_PATH.read_text(encoding="utf-8"))
    records = {r["id"]: dict(r) for r in doc.get("businesses") or []}
    live = [r for r in records.values() if not is_excluded(cfg, r)]
    newly, flagged = classify(live)
    historical = load_removed()
    removed = merge_historical(newly, historical, set(records))
    print_summary(removed, flagged)
    if args.dry_run:
        return
    drop_removed_ids(records, newly)
    businesses = sorted(records.values(), key=lambda r: (r.get("name") or "").lower())
    doc["businesses"] = businesses
    BIZ_PATH.write_text(
        json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    write_logs(removed, flagged)
    print(f"Wrote {len(businesses)} businesses, {len(removed)} removed.json rows")


if __name__ == "__main__":
    main()

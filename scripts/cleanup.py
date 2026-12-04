#!/usr/bin/env python3
"""Flag and remove listings that do not belong in the public directory.

Removals are logged in data/removed.json (id, name, reason) so old ?id= URLs
can redirect. Towns in config service_towns stay listed. Other towns are
removed as 'outside service area'. Empty-town rows are filled from address or
zip when that places them in the service area; otherwise they are flagged.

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

DEFAULT_SERVICE_TOWNS = ["Blacksburg", "Christiansburg", "Radford"]
OUTSIDE_REASON = "outside service area"
ZIP_TO_TOWN = {
    "24060": "Blacksburg", "24061": "Blacksburg", "24062": "Blacksburg",
    "24073": "Christiansburg",
    "24141": "Radford", "24142": "Radford", "24143": "Radford",
}
# Address cues used only when town is empty. 1413 N Main is Patrick Henry Centre, Blacksburg.
ADDRESS_TOWN = [
    (re.compile(r"1413\s*n\.?\s*main", re.I), "Blacksburg"),
    (re.compile(r"patrick henry", re.I), "Blacksburg"),
]
JUNK_CATS = {
    "parking": "not a business (parking)",
    "campus building": "not a business (campus building)",
    "train station": "not a business (train station)",
    "airport": "not a business (airport)",
}
HOUSING_CATS = {"apartment", "condominium"}
ATM_NAME = re.compile(r"\b(?:bitcoin\s+)?(?:eco)?atm\b|\becoatm\b|\bcoinstar\b", re.I)
CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
RESIDENTIAL_NAME = re.compile(
    r"\b(apartments?|apartment homes|townhomes?|town homes?|condominiums?|condos?)\b",
    re.I,
)
PLACEHOLDER_NAME = re.compile(r"^(n/?a|null|none|undefined|unknown|\?+|-+|\.|test)$", re.I)
PLACEHOLDER_ADDR = re.compile(r"^(address|n/?a|none|null|unknown|-|\.)+$", re.I)
# ~11 m at this latitude. Same name at the same pin is a duplicate, not a second shop.
COORD_DUP_DECIMALS = 4


def service_town_list(cfg: dict | None = None) -> list[str]:
    """Canonical town names from config.json service_towns, in config order."""
    if cfg is None:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    names = cfg.get("service_towns") or DEFAULT_SERVICE_TOWNS
    out: list[str] = []
    seen: set[str] = set()
    for name in names:
        label = str(name or "").strip()
        key = label.lower()
        if label and key not in seen:
            seen.add(key)
            out.append(label)
    return out or list(DEFAULT_SERVICE_TOWNS)


def service_towns(cfg: dict | None = None) -> dict[str, str]:
    """Lowercase -> canonical town name from config.json service_towns."""
    return {name.lower(): name for name in service_town_list(cfg)}


def towns_phrase(towns: list[str] | None = None, cfg: dict | None = None) -> str:
    """'Blacksburg, Christiansburg, and Radford' from the service-area list."""
    names = [t for t in (towns if towns is not None else service_town_list(cfg)) if t]
    if not names:
        return "the area"
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return f"{', '.join(names[:-1])}, and {names[-1]}"


def infer_town(rec: dict, towns: dict[str, str] | None = None) -> str:
    """Guess a service-area town from zip or address. Empty if we cannot tell."""
    towns = towns if towns is not None else service_towns()
    zip_code = re.sub(r"\D", "", str(rec.get("zip") or ""))
    if len(zip_code) >= 5:
        guessed = ZIP_TO_TOWN.get(zip_code[:5], "")
        if guessed.lower() in towns:
            return towns[guessed.lower()]
    blob = " ".join(x for x in (rec.get("address") or "", rec.get("zip") or "") if x)
    m = re.search(r"\b(24060|24061|24062|24073|24141|24142|24143)\b", blob)
    if m:
        guessed = ZIP_TO_TOWN.get(m.group(1), "")
        if guessed.lower() in towns:
            return towns[guessed.lower()]
    for pat, label in ADDRESS_TOWN:
        if pat.search(blob) and label.lower() in towns:
            return towns[label.lower()]
    return ""


def fill_missing_towns(records: list[dict], cfg: dict | None = None) -> list[dict]:
    """Set town on listings whose address or zip places them in the service area."""
    towns = service_towns(cfg)
    for rec in records:
        if is_placeholder_address(rec.get("address") or ""):
            rec["address"] = ""
        if (rec.get("town") or "").strip():
            continue
        guessed = infer_town(rec, towns)
        if guessed:
            rec["town"] = guessed
    return records


def name_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def addr_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def nanp_digits(phone: str) -> str:
    """10-digit US/Canada number, or empty if the value is missing or not NANP."""
    raw = (phone or "").strip()
    if raw.startswith("+") and not raw.startswith("+1"):
        return ""
    digits = re.sub(r"\D", "", raw)
    digits = re.sub(r"^1(?=\d{10}$)", "", digits)
    return digits if len(digits) == 10 else ""


def foreign_phone(phone: str) -> bool:
    """True for an international number that is not +1 NANP."""
    raw = (phone or "").strip()
    return raw.startswith("+") and not raw.startswith("+1")


def mostly_cjk(s: str) -> bool:
    text = (s or "").strip()
    if not text:
        return False
    marks = CJK.findall(text)
    if len(marks) < 4:
        return False
    visible = len(re.findall(r"\S", text))
    return visible > 0 and len(marks) >= 0.5 * visible


def is_placeholder_name(name: str) -> bool:
    return not (name or "").strip() or bool(PLACEHOLDER_NAME.match((name or "").strip()))


def is_placeholder_address(address: str) -> bool:
    return bool(PLACEHOLDER_ADDR.match((address or "").strip()))


def coord_dup_key(rec: dict) -> tuple | None:
    name = name_key(rec.get("name") or "")
    try:
        lat, lng = float(rec["lat"]), float(rec["lng"])
    except (KeyError, TypeError, ValueError):
        return None
    if not name:
        return None
    return (name, round(lat, COORD_DUP_DECIMALS), round(lng, COORD_DUP_DECIMALS))


def junk_reason(rec: dict) -> str | None:
    cat = (rec.get("category") or "").strip().lower()
    name = rec.get("name") or ""
    address = rec.get("address") or ""
    if is_placeholder_name(name):
        return "not a business (empty or placeholder name)"
    if cat in JUNK_CATS:
        return JUNK_CATS[cat]
    if cat == "atm":
        return "not a business (atm or kiosk)"
    if ATM_NAME.search(name):
        return "not a business (atm or kiosk)"
    if "railroad crossing" in name.lower():
        return "not a business (railroad crossing)"
    if cat in HOUSING_CATS:
        return "not a business (housing)"
    if RESIDENTIAL_NAME.search(name) and cat in {"historic site", "lodging", "rental service"}:
        if "extended stay" not in name.lower():
            return "not a business (housing)"
    if mostly_cjk(name) or mostly_cjk(address) or CJK.search(address):
        return "not a business (foreign geocoding)"
    if foreign_phone(rec.get("phone") or ""):
        return "not a business (foreign geocoding)"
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


def classify(records: list[dict], cfg: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Return (removals, flags). Fills missing towns in place when address/zip allow it."""
    towns = service_towns(cfg)
    fill_missing_towns(records, cfg)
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
    removed_so_far = {r["id"] for r in removed}
    by_coord: dict[tuple, list[dict]] = defaultdict(list)
    for rec in remain:
        if rec.get("id") in removed_so_far:
            continue
        key = coord_dup_key(rec)
        if key:
            by_coord[key].append(rec)
    for _key, rows in by_coord.items():
        if len(rows) < 2:
            continue
        ranked = sorted(rows, key=keep_score, reverse=True)
        keep = ranked[0]
        already = {r["id"] for r in removed}
        for rec in ranked[1:]:
            if rec.get("id") in already:
                continue
            removed.append(_entry(rec, f"duplicate of {keep.get('name')} ({keep.get('id')})"))

    removed_ids = {r["id"] for r in removed}
    for rec in records:
        if rec.get("id") in removed_ids:
            continue
        town = (rec.get("town") or "").strip()
        if town and town.lower() not in towns:
            removed.append(_entry(rec, OUTSIDE_REASON))
            removed_ids.add(rec.get("id"))
            continue
        if not town:
            flagged.append(_entry(
                rec,
                "no town; address and zip did not place it in the service area",
            ))
        if is_placeholder_address(rec.get("address") or ""):
            flagged.append(_entry(rec, "placeholder address; treat as missing"))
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


def drop_excluded_records(records: dict[str, dict], cfg: dict) -> None:
    for rid in [rid for rid, rec in records.items() if is_excluded(cfg, rec)]:
        records.pop(rid, None)


def apply_cleanup(records: dict[str, dict], cfg: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Classify current records, drop removals, write removed.json and flagged.json.

    Listings in config exclude_ids / exclude_names are already gone and stay gone.
    Historical removed.json rows whose ids are no longer in the feed are kept so
    old listing URLs can still redirect.
    """
    cfg = cfg if cfg is not None else json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    drop_excluded_records(records, cfg)
    live = [r for r in records.values() if not is_excluded(cfg, r)]
    live_ids = set(records)
    newly, flagged = classify(live, cfg)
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
    drop_excluded_records(records, cfg)
    live = list(records.values())
    newly, flagged = classify(live, cfg)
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

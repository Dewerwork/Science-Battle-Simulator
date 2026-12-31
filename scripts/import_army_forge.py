#!/usr/bin/env python3
"""
Army Forge importer for OPR Grimdark Future.

Reads army books from Army Forge (army-forge.onepagerules.com) and writes
units in the JSON format that opr_pipeline already consumes (the same schema
scripts/parse_pdf_loadouts.py produced), so no PDF scraping is needed.

Army Forge serves the books as structured JSON, so stats, weapon profiles,
upgrade costs and upgrade semantics come straight from the source. On top of
the legacy fields, every upgrade group also carries the structured fields
Army Forge provides:

    variant   "replace" | "upgrade" | "attachment"
    targets   names of the equipment being replaced (replace groups)
    affects   {"type": "all" | "any" | "exactly" | "up to", "value": n}
              which models / how many items the group applies to
    select    {"type": "any" | "exactly" | "up to", "value": n}
              how many options may be picked

Only the standard library is used.

Usage:
    # List official Grimdark Future army books
    python scripts/import_army_forge.py --list

    # Import one or more books by name or uid
    python scripts/import_army_forge.py "Human Defense Force" w7qor7b2kuifcyvk -o army_data

    # Import every official book
    python scripts/import_army_forge.py --all -o army_data

    # Convert a book JSON already saved to disk (no network)
    python scripts/import_army_forge.py --from-file book.json -o army_data

Then run the pipeline on the output:
    build/opr_pipeline army_data -o pipeline_output
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

BASE_URL = "https://army-forge.onepagerules.com/api"
GRIMDARK_FUTURE_ID = 2
GRIMDARK_FUTURE_SLUG = "grimdark-future"
USER_AGENT = "science-battle-simulator-importer/1.0"


# =============================================================================
# Fetching
# =============================================================================

def _get_json(url: str, retries: int = 3) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept": "application/json"})
    last_err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last_err = e
            time.sleep(2 ** attempt)
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def fetch_book_list(official_only: bool = True) -> List[Dict[str, Any]]:
    """Return the Army Forge index of Grimdark Future army books."""
    params = {"gameSystemSlug": GRIMDARK_FUTURE_SLUG}
    if official_only:
        params["filters"] = "official"
    return _get_json(f"{BASE_URL}/army-books?{urllib.parse.urlencode(params)}")


def fetch_book(uid: str, game_system: int = GRIMDARK_FUTURE_ID) -> Dict[str, Any]:
    """Return one full army book (units, upgrade packages, rules)."""
    q = urllib.parse.urlencode({"gameSystem": game_system})
    return _get_json(f"{BASE_URL}/army-books/{urllib.parse.quote(uid)}?{q}")


def resolve_book_uids(wanted: Iterable[str], index: List[Dict[str, Any]]) -> List[str]:
    """Map book names (case-insensitive) or uids to uids."""
    by_uid = {b["uid"]: b for b in index}
    by_name = {b["name"].lower(): b for b in index}
    out = []
    for w in wanted:
        if w in by_uid:
            out.append(w)
        elif w.lower() in by_name:
            out.append(by_name[w.lower()]["uid"])
        else:
            raise SystemExit(f"Unknown army book: {w!r} (use --list to see names)")
    return out


# =============================================================================
# Conversion helpers
# =============================================================================

def rule_label(rule: Dict[str, Any]) -> str:
    """Format a rule the way the books print it: Name or Name(rating)."""
    name = rule["name"]
    rating = rule.get("rating")
    if rating is None or rating == "":
        return name
    return f"{name}({rating})"


def convert_weapon(w: Dict[str, Any], count: Optional[int] = None) -> Dict[str, Any]:
    """Army Forge weapon -> pipeline weapon dict.

    Range 0 means melee (null in the pipeline schema). AP is pulled out of the
    special rules into its own field, as the PDF parser did.
    """
    ap: Optional[int] = None
    rules: List[str] = []
    for r in w.get("specialRules", []) or []:
        if r.get("name") == "AP":
            ap = int(r["rating"])
        else:
            rules.append(rule_label(r))
    rng = w.get("range") or 0
    return {
        "name": w["name"],
        "count": int(count if count is not None else w.get("count", 1) or 1),
        "range": int(rng) if rng else None,
        "attacks": int(w.get("attacks", 0) or 0),
        "ap": ap,
        "special_rules": rules,
    }


def split_gain(gain: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Split one Army Forge gain into (weapons, rules).

    Gains are weapons, rules, or items. An item (e.g. "Combat Bike") bundles
    rules and sometimes weapons.
    """
    gtype = gain.get("type")
    count = int(gain.get("count", 1) or 1)
    if gtype == "ArmyBookWeapon":
        return [convert_weapon(gain)], []
    if gtype == "ArmyBookRule":
        return [], [rule_label(gain)]
    if gtype == "ArmyBookItem":
        weapons: List[Dict[str, Any]] = []
        rules: List[str] = []
        for c in gain.get("content", []) or []:
            if c.get("type") == "ArmyBookWeapon":
                # Weapon count inside an item is per item.
                weapons.append(convert_weapon(c, (c.get("count", 1) or 1) * count))
            else:
                rules.append(rule_label(c))
        return weapons, rules
    raise ValueError(f"Unknown gain type: {gtype!r}")


def convert_gear(gain: Dict[str, Any]) -> Dict[str, Any]:
    """One Army Forge gain kept whole, so an item that is replaced takes its
    rules and weapons with it. opr_pipeline builds legal loadouts from these."""
    weapons, rules = split_gain(gain)
    kind = {"ArmyBookWeapon": "weapon", "ArmyBookItem": "item"}.get(gain["type"], "rule")
    count = int(gain.get("count", 1) or 1)
    weapons = [{**w, "count": w["count"] // count} for w in weapons]  # per piece of gear
    return {"kind": kind, "name": gain["name"], "count": count, "rules": rules, "weapons": weapons}


def option_cost(option: Dict[str, Any], unit_id: str) -> int:
    """Cost of an option for a specific unit.

    Upgrade packages are shared between units and Army Forge prices options per
    unit, so the cost must be looked up by the unit's id.
    """
    costs = option.get("costs") or []
    for c in costs:
        if c.get("unitId") == unit_id:
            return int(c["cost"])
    if "cost" in option and option["cost"] is not None:
        return int(option["cost"])
    if costs:
        return int(costs[0]["cost"])
    return 0


def _strip_label_profile(label: str) -> str:
    return re.sub(r"\s+", " ", label).strip()


def convert_option(option: Dict[str, Any], unit_id: str) -> Dict[str, Any]:
    weapons: List[Dict[str, Any]] = []
    rules: List[str] = []
    for g in option.get("gains", []) or []:
        w, r = split_gain(g)
        weapons.extend(w)
        rules.extend(r)
    return {
        "text": _strip_label_profile(option.get("label", "")),
        "cost": option_cost(option, unit_id),
        "rules_granted": rules,
        "weapons": weapons,
        "gear": [convert_gear(g) for g in option.get("gains", []) or []],
    }


def convert_section(section: Dict[str, Any], unit_id: str) -> Dict[str, Any]:
    group: Dict[str, Any] = {
        "header": section.get("label", ""),
        "variant": section.get("variant"),
        "options": [convert_option(o, unit_id) for o in section.get("options", [])],
    }
    for key in ("targets", "affects", "select", "limit", "model"):
        if section.get(key) is not None:
            group[key] = section[key]
    return group


def add_rule(rules: List[str], rule: str) -> None:
    """A rule from another source: ratings add up, as Tough(3) twice is Tough(6). Defense(X) is no rating."""
    m = re.fullmatch(r"(.+)\((\d+)\)", rule)
    if m and m[1] != "Defense":
        for i, old in enumerate(rules):
            if n := re.fullmatch(re.escape(m[1]) + r"\((\d+)\)", old):
                rules[i] = f"{m[1]}({int(n[1]) + int(m[2])})"
                return
    if rule not in rules:
        rules.append(rule)


def convert_unit(unit: Dict[str, Any], packages: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    special_rules: List[str] = []
    tough: Optional[int] = None
    for r in unit.get("rules", []) or []:
        special_rules.append(rule_label(r))
        if r.get("name") == "Tough" and r.get("rating") not in (None, ""):
            tough = int(r["rating"])

    weapons = [convert_weapon(w) for w in unit.get("weapons", []) or []]

    # Base equipment items (e.g. Combat Shield) contribute rules and weapons.
    items: List[str] = []
    for item in unit.get("items", []) or []:
        w, r = split_gain({**item, "type": "ArmyBookItem"})
        weapons.extend(w)
        for rl in r:
            add_rule(special_rules, rl)
        items.append(item.get("name", ""))
    if tough is not None:
        tough = max([tough] + [int(m[1]) for r in special_rules if (m := re.fullmatch(r"Tough\((\d+)\)", r))])

    disabled = set(unit.get("disabledSections") or [])
    groups = []
    for pkg_uid in unit.get("upgrades", []) or []:
        pkg = packages.get(pkg_uid)
        if pkg is None:
            continue
        for section in pkg.get("sections", []):
            if section.get("id") in disabled or section.get("uid") in disabled:
                continue
            groups.append(convert_section(section, unit["id"]))

    out: Dict[str, Any] = {
        "name": unit["name"],
        "size": int(unit.get("size", 1) or 1),
        "quality": int(unit["quality"]),
        "defense": int(unit["defense"]),
        "base_points": int(unit.get("cost", 0) or 0),
        "tough": tough,
        "special_rules": special_rules,
        "weapons": weapons,
        "upgrade_groups": groups,
        "own_rules": [rule_label(r) for r in unit.get("rules", []) or []],
        "gear": [convert_gear({**w, "type": "ArmyBookWeapon"}) for w in unit.get("weapons", []) or []]
                + [convert_gear({**i, "type": "ArmyBookItem"}) for i in unit.get("items", []) or []],
        "army_forge_id": unit["id"],
    }
    if items:
        out["items"] = items
    return out


def convert_book(book: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a full Army Forge army book to the pipeline JSON schema."""
    packages = {p["uid"]: p for p in book.get("upgradePackages", [])}
    units = [convert_unit(u, packages) for u in book.get("units", [])]
    return {
        "source": "army-forge",
        "faction": book.get("name", ""),
        "army_book_uid": book.get("uid", ""),
        "version": book.get("versionString", ""),
        "units": units,
        "total_units": len(units),
    }


def output_filename(converted: Dict[str, Any]) -> str:
    """e.g. 'GF_-_Human_Defense_Force_3.6.1_units.json' (matches the old PDF naming)."""
    name = re.sub(r"[^A-Za-z0-9.\-]+", "_", f"GF - {converted['faction']} {converted['version']}")
    return f"{name.strip('_')}_units.json"


# =============================================================================
# CLI
# =============================================================================

def write_converted(converted: Dict[str, Any], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / output_filename(converted)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(converted, f, indent=2, ensure_ascii=False)
    return path


def add_rule_texts(texts: Dict[str, str], rules: List[Dict[str, Any]]) -> None:
    for r in rules:
        if r.get("name") and r.get("description"):
            texts.setdefault(r["name"], r["description"])


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("books", nargs="*", help="Army book names or uids")
    ap.add_argument("--all", action="store_true", help="Import every official book")
    ap.add_argument("--list", action="store_true", help="List official books and exit")
    ap.add_argument("--from-file", action="append", default=[], metavar="PATH",
                    help="Convert a saved Army Forge book JSON instead of fetching")
    ap.add_argument("--save-raw", metavar="DIR",
                    help="Also save the raw Army Forge JSON for each fetched book")
    ap.add_argument("--rule-texts", metavar="FILE",
                    help="Also save the official rule texts of the books read, as JSON "
                         "{name: text}, for your own use: they belong to One Page Rules")
    ap.add_argument("-o", "--output-dir", default="army_data", help="Output directory")
    args = ap.parse_args(argv)

    out_dir = Path(args.output_dir)
    texts: Dict[str, str] = {}
    if args.rule_texts and (args.all or args.books):
        add_rule_texts(texts, _get_json(f"{BASE_URL}/rules/common/{GRIMDARK_FUTURE_ID}").get("rules", []))

    if args.list or args.all or args.books:
        index = fetch_book_list()
        index = [b for b in index if b.get("unitCount", 0) > 0]
        if args.list:
            for b in sorted(index, key=lambda b: b["name"]):
                print(f"{b['uid']}  {b['name']}  v{b.get('versionString', '?')}  "
                      f"({b.get('unitCount', '?')} units)")
            return 0
        uids = [b["uid"] for b in index] if args.all else resolve_book_uids(args.books, index)
        for uid in uids:
            book = fetch_book(uid)
            add_rule_texts(texts, book.get("specialRules") or [])
            if args.save_raw:
                raw_dir = Path(args.save_raw)
                raw_dir.mkdir(parents=True, exist_ok=True)
                (raw_dir / f"{uid}.json").write_text(json.dumps(book), encoding="utf-8")
            converted = convert_book(book)
            path = write_converted(converted, out_dir)
            print(f"{converted['faction']} v{converted['version']}: "
                  f"{converted['total_units']} units -> {path}")

    for p in args.from_file:
        with open(p, encoding="utf-8") as f:
            book = json.load(f)
        add_rule_texts(texts, book.get("specialRules") or [])
        converted = convert_book(book)
        path = write_converted(converted, out_dir)
        print(f"{converted['faction']} v{converted['version']}: "
              f"{converted['total_units']} units -> {path}")

    if args.rule_texts:
        Path(args.rule_texts).write_text(json.dumps(texts, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{len(texts)} rule texts -> {args.rule_texts}")

    if not (args.list or args.all or args.books or args.from_file):
        ap.print_help()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

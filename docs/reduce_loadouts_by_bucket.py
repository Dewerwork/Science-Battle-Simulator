#!/usr/bin/env python3
"""
Reduce unit loadouts by merging loadouts the simulator plays identically.

Two loadouts share a bucket only if they have the same faction, unit, Quality,
Defense, model count, special rules and weapon profiles (exact range, attacks,
AP, weapon rules and how many models carry each). Names of weapons and the
order of rules don't matter. Rules the unit parser skips as no-ops (Transport,
Ignores Cover, ...) are ignored here too.

Earlier versions also merged 9" with 12" weapons (range buckets), Flying with
Strider, Scout with Ambush, Stealth with Shrouded, and dropped Hero/Fearless/
Aircraft. The simulator treats all of those differently, so those merges made
one loadout stand in for others that play differently.

The representative of each bucket is its cheapest member: the members play
the same, so nobody would pay more for one.

Output: one line pair per bucket. A merged-factions JSON input gives a JSON
output in the same {"factions": [...]} layout, so faction names (and with them
each caster's spell list) survive; a .txt output keeps the [FID:] tags only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# Rules the unit parser drops as no-ops (UnitParser excluded_noop_rule).
NOOP_RULES = {
    "ignorescover", "ignorescoverwhenshooting", "transport",
    "groundeddefense", "groundeddefenseaura", "groundedevasion",
}

TAG_RE = re.compile(r"\s*\[(?:UID|BKT|FID):[0-9A-Fa-f]+\]")
FID_RE = re.compile(r"\[FID:([0-9A-Fa-f]+)\]")
UID_RE = re.compile(r"\[UID:([0-9A-Fa-f]+)\]")


def rule_token(rule: str) -> str:
    """Rule name the way the parser compares it: lower case, no spaces."""
    return "".join(rule.split("(", 1)[0].lower().split())


def normalize_rule(rule: str) -> Optional[str]:
    """Canonical text of a rule for bucketing; None if the simulator ignores it."""
    if rule_token(rule) in NOOP_RULES:
        return None
    return " ".join(rule.lower().split())


def normalize_rules_list(rules) -> Tuple[str, ...]:
    """Sorted, de-duplicated canonical rules."""
    return tuple(sorted({n for n in (normalize_rule(r) for r in rules) if n is not None}))


@dataclass
class Weapon:
    """Parsed weapon data."""
    name: str
    count: int
    range_inches: Optional[int]  # None = melee
    attacks: int
    ap: Optional[int]
    special: Tuple[str, ...]

    def effective_key(self) -> str:
        """Generate key based on effective combat characteristics."""
        rng = self.range_inches or 0
        ap_str = str(self.ap) if self.ap else "-"  # AP(0) plays as no AP
        specials = ";".join(normalize_rules_list(self.special))
        return f"R={rng}|A={self.attacks}|AP={ap_str}|S={specials}"

    def __str__(self) -> str:
        """Format weapon for output in OPR format."""
        inner_parts = [f"A{self.attacks}"]
        if self.ap is not None:
            inner_parts.append(f"AP({self.ap})")
        inner_parts.extend(self.special)
        inner_str = ", ".join(inner_parts)

        if self.range_inches is not None and self.range_inches > 0:
            weapon_str = f'{self.range_inches}" {self.name} ({inner_str})'
        else:
            weapon_str = f'{self.name} ({inner_str})'

        if self.count > 1:
            weapon_str = f"{self.count}x {weapon_str}"

        return weapon_str


@dataclass
class UnitLoadout:
    """Parsed unit loadout."""
    name: str
    size: int
    quality: int
    defense: int
    points: int
    rules: Tuple[str, ...]
    weapons: List[Weapon]
    raw_header: str
    raw_weapons: str
    faction: str = ""

    def base_name(self) -> str:
        """Unit name without [UID:]/[BKT:]/[FID:] tags."""
        return TAG_RE.sub("", self.name).strip()

    def faction_id(self) -> str:
        m = FID_RE.search(self.name)
        return m.group(1).upper() if m else ""

    def is_caster(self) -> bool:
        return any(rule_token(r) == "caster" for r in self.rules)

    def effective_key(self, scope: str = "unit") -> str:
        """Key that is equal only for loadouts the simulator plays identically.

        scope "unit" (default): faction and unit name are part of the key, so
        every unit keeps entries of its own.
        "faction": merge identical loadouts of different units in a faction.
        "identical": merge across units and factions too. A caster keeps its
        faction in the key: the simulator gives casters their faction's spells,
        the only place it uses the faction.
        """
        faction = self.faction or self.faction_id()
        if scope == "unit":
            who = faction + "|" + self.base_name()
        elif scope == "faction" or self.is_caster():
            who = faction
        else:
            who = ""
        stats = f"{who}||Q{self.quality}+|D{self.defense}+|S={self.size}"

        # Normalize and sort rules (groups similar rules like Flying/Strider)
        rules_normalized = normalize_rules_list(self.rules)
        rules_str = ",".join(rules_normalized)

        # Build weapon multiset (count of each effective weapon type)
        weapon_counts: Dict[str, int] = defaultdict(int)
        for w in self.weapons:
            wkey = w.effective_key()
            weapon_counts[wkey] += w.count

        # Sort weapon keys for consistent hashing
        weapons_str = "|".join(f"{k}*{c}" for k, c in sorted(weapon_counts.items()))

        return f"{stats}||RULES={rules_str}||W={weapons_str}"

    def bucket_hash(self, scope: str = "unit") -> str:
        """Short hash for bucket identification."""
        return hashlib.sha1(self.effective_key(scope).encode()).hexdigest()[:8].upper()


# Regex patterns for parsing
HEADER_RE = re.compile(
    r"^(?P<name>.+?)\s+\[(?P<size>\d+)\]\s+"
    r"Q(?P<q>\d)\+\s+D(?P<d>\d)\+\s+\|\s+"
    r"(?P<pts>\d+)\s*pts\s+\|\s+"
    r"(?P<rules>.*)$"
)

WEAPON_RE = re.compile(
    r"(?:(?P<count>\d+)x\s+)?"
    r"(?:(?P<range>\d+)\"\s+)?"
    r"(?P<name>[^(]+?)\s*"
    r"\((?P<stats>.+)\)$"  # Match to end, capturing nested parens
)


def parse_rules(rules_str: str) -> Tuple[str, ...]:
    """Parse rules string into tuple, handling nested parentheses."""
    if not rules_str or rules_str.strip() == "-":
        return ()

    rules = []
    current = ""
    depth = 0

    for char in rules_str:
        if char == "(":
            depth += 1
            current += char
        elif char == ")":
            depth -= 1
            current += char
        elif char == "," and depth == 0:
            rule = current.strip()
            if rule:
                rules.append(rule)
            current = ""
        else:
            current += char

    # Don't forget the last rule
    rule = current.strip()
    if rule:
        rules.append(rule)

    return tuple(rules)


def parse_weapon_stats(stats_str: str) -> Tuple[int, Optional[int], Tuple[str, ...]]:
    """Parse weapon stats like 'A3, AP(1), Rending' -> (attacks, ap, specials)."""
    attacks = 0
    ap = None
    specials = []

    parts = []
    current = ""
    depth = 0

    for char in stats_str:
        if char == "(":
            depth += 1
            current += char
        elif char == ")":
            depth -= 1
            current += char
        elif char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current.strip())

    for part in parts:
        part = part.strip()
        if not part:
            continue

        # Check for attacks (A#)
        m = re.match(r"^A(\d+)$", part, re.IGNORECASE)
        if m:
            attacks = int(m.group(1))
            continue

        # Check for AP
        m = re.match(r"^AP\((-?\d+)\)$", part, re.IGNORECASE)
        if m:
            ap = int(m.group(1))
            continue

        # Everything else is a special rule
        specials.append(part)

    return attacks, ap, tuple(specials)


def parse_weapons_line(weapons_str: str) -> List[Weapon]:
    """Parse weapons line into list of Weapon objects."""
    weapons = []

    if not weapons_str or weapons_str.strip() == "-":
        return weapons

    # Split by comma, but respect parentheses
    parts = []
    current = ""
    depth = 0

    for char in weapons_str:
        if char == "(":
            depth += 1
            current += char
        elif char == ")":
            depth -= 1
            current += char
        elif char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current.strip())

    for part in parts:
        part = part.strip()
        if not part:
            continue

        m = WEAPON_RE.match(part)
        if m:
            count = int(m.group("count") or 1)
            range_str = m.group("range")
            range_inches = int(range_str) if range_str else None
            name = m.group("name").strip()
            stats_str = m.group("stats")

            attacks, ap, specials = parse_weapon_stats(stats_str)

            weapons.append(Weapon(
                name=name,
                count=count,
                range_inches=range_inches,
                attacks=attacks,
                ap=ap,
                special=specials,
            ))

    return weapons


def read_loadout_groups(filepath: Path) -> Tuple[bool, List[Tuple[str, List[str]]]]:
    """Return (is_factions_json, [(faction name, plain loadout lines)]).

    all_factions_merged.json (from merge_all_factions.py) holds the lines as
    JSON strings. Reading it as text keeps the JSON quoting: names start with
    '"', 18\" ranges stay escaped (so every ranged weapon parses as melee) and
    the closing '",' makes the last weapon of each line fail to parse.
    A .txt file is one group with no faction name.
    """
    content = filepath.read_text(encoding="utf-8-sig")
    if filepath.suffix.lower() == ".json" or content.lstrip().startswith("{"):
        try:
            data = json.loads(content)
        except json.JSONDecodeError as e:
            if content.lstrip().startswith("{"):
                raise SystemExit(f"Error: {filepath} looks like JSON but does not parse: {e}")
            data = None  # a text file that happens to be named .json
        if isinstance(data, dict) and "factions" in data:
            return True, [(f.get("name", ""), list(f.get("units", []))) for f in data["factions"]]
        if isinstance(data, dict) and isinstance(data.get("units"), list) and \
                all(isinstance(u, str) for u in data["units"]):
            return False, [("", list(data["units"]))]
        if isinstance(data, dict) and isinstance(data.get("units"), list) and data["units"] \
                and isinstance(data["units"][0], dict):
            raise SystemExit(f"Error: {filepath} is a structured unit list from "
                             "bucket_reduced_to_json.py and holds no loadout lines. Run on "
                             "all_factions_merged.json instead.")
        if data is not None:
            raise SystemExit(f"Error: {filepath}: unsupported JSON layout (expected a 'factions' "
                             "list of loadout lines from merge_all_factions.py)")
    lines = content.splitlines()
    if any(l.lstrip().startswith('"') for l in lines[:50] if l.strip()):
        raise SystemExit(f"Error: {filepath} holds JSON-quoted lines: it was made by reading a "
                         "JSON file as text (old reducer bug). Re-run the reducer on "
                         "all_factions_merged.json instead.")
    return False, [("", lines)]


def read_loadout_lines(filepath: Path) -> List[str]:
    """Return the plain loadout lines of a .txt file or a merged factions JSON."""
    lines: List[str] = []
    for _, group in read_loadout_groups(filepath)[1]:
        lines.extend(group)
        lines.append("")
    return lines


def parse_lines(lines: List[str], faction: str = "") -> List[UnitLoadout]:
    """Parse header/weapons line pairs."""
    loadouts = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        m = HEADER_RE.match(line) if line else None
        if m:
            weapons_line = lines[i + 1].strip() if i + 1 < len(lines) else ""
            loadouts.append(UnitLoadout(
                name=m.group("name").strip(),
                size=int(m.group("size")),
                quality=int(m.group("q")),
                defense=int(m.group("d")),
                points=int(m.group("pts")),
                rules=parse_rules(m.group("rules")),
                weapons=parse_weapons_line(weapons_line),
                raw_header=line,
                raw_weapons=weapons_line,
                faction=faction,
            ))
            i += 1
        i += 1
    return loadouts


def parse_loadout_file(filepath: Path) -> List[UnitLoadout]:
    """Parse a .txt or merged factions .json file containing unit loadouts."""
    loadouts: List[UnitLoadout] = []
    for faction, lines in read_loadout_groups(filepath)[1]:
        loadouts.extend(parse_lines(lines, faction))
    return loadouts


def bucket_loadouts(loadouts: List[UnitLoadout],
                    scope: str = "unit") -> Dict[str, List[UnitLoadout]]:
    """Group loadouts by their effective key."""
    buckets: Dict[str, List[UnitLoadout]] = defaultdict(list)

    for lo in loadouts:
        key = lo.effective_key(scope)
        buckets[key].append(lo)

    return buckets


def select_representative(bucket: List[UnitLoadout]) -> UnitLoadout:
    """Select a representative loadout from a bucket.

    Members play identically, so the cheapest one is the one worth taking.
    """
    return min(bucket, key=lambda x: (x.points, x.faction, x.base_name(), x.name))


def format_bucket_header(rep: UnitLoadout, bucket_size: int, bucket_hash: str) -> str:
    """Format header line with bucket info."""
    # Add bucket info to the name
    rules_str = ", ".join(rep.rules) if rep.rules else "-"
    fid = rep.faction_id()
    fid_tag = f" [FID:{fid}]" if fid else ""

    # Format: Name [FID:id] [BKT:hash] [size] Q#+ D#+ | pts | rules
    return (f"{rep.base_name()}{fid_tag} [BKT:{bucket_hash}] [{rep.size}] "
            f"Q{rep.quality}+ D{rep.defense}+ | {rep.points}pts | {rules_str}")


def format_weapons_line(weapons: List[Weapon]) -> str:
    """Format weapons list for output."""
    if not weapons:
        return "-"
    return ", ".join(str(w) for w in weapons)


def members_path(output_path: Path) -> Path:
    return output_path.with_name(output_path.name + ".members.tsv") \
        if output_path.suffix == "" else output_path.with_suffix(output_path.suffix + ".members.tsv")


def reduce_loadouts(input_path: Path, output_path: Path, scope: str = "unit",
                    write_members: bool = True) -> Dict[str, Any]:
    """Main reduction function."""
    print(f"Reading loadouts from: {input_path}")
    is_factions_json, groups = read_loadout_groups(input_path)
    loadouts: List[UnitLoadout] = []
    for faction, lines in groups:
        loadouts.extend(parse_lines(lines, faction))
    print(f"  Parsed {len(loadouts)} loadouts")

    if not loadouts:
        print("  No loadouts found!")
        return {"original": 0, "reduced": 0, "reduction_pct": 0}

    # Group by unit name first for better stats
    by_unit: Dict[str, List[UnitLoadout]] = defaultdict(list)
    for lo in loadouts:
        by_unit[lo.name].append(lo)

    # Bucket all loadouts
    print("\nBucketing loadouts by effective rules...")
    keys = [lo.effective_key(scope) for lo in loadouts]
    buckets: Dict[str, List[UnitLoadout]] = defaultdict(list)
    for key, lo in zip(keys, loadouts):
        buckets[key].append(lo)
    print(f"  Created {len(buckets)} buckets from {len(loadouts)} loadouts")

    # Select representatives and build output, in input order, per faction
    faction_lines: Dict[str, List[str]] = {f: [] for f, _ in groups}
    bucket_stats = []

    used_hashes: set = set()
    bucket_tag: Dict[str, str] = {}
    rep_of: Dict[str, UnitLoadout] = {}
    for key, bucket in buckets.items():
        rep = select_representative(bucket)
        rep_of[key] = rep
        bucket_hash = rep.bucket_hash(scope)
        # 8 hex digits = 32 bits; with millions of buckets a few collide.
        # Re-salt so every bucket in the file gets its own tag.
        salt = 0
        while bucket_hash in used_hashes:
            salt += 1
            bucket_hash = hashlib.sha1(f"{key}#{salt}".encode()).hexdigest()[:8].upper()
        used_hashes.add(bucket_hash)
        bucket_tag[key] = bucket_hash

        # Track stats
        points_range = (min(lo.points for lo in bucket), max(lo.points for lo in bucket))
        bucket_stats.append({
            "unit": rep.name,
            "bucket_hash": bucket_hash,
            "size": len(bucket),
            "points_range": points_range,
            "representative_points": rep.points,
        })

        # Format output
        # The weapons line is written as read: the parser already reads it.
        header = format_bucket_header(rep, len(bucket), bucket_hash)
        weapons = rep.raw_weapons or "-"
        faction_lines.setdefault(rep.faction, []).extend([header, weapons, ""])

    # Write output
    if output_path.suffix.lower() == ".json":
        if not is_factions_json:
            print("  Note: input has no faction names; writing one faction named after the file.")
            faction_lines = {input_path.stem.split(".")[0]: sum(faction_lines.values(), [])}
        data = {"factions": [
            {"name": name, "faction_id": next((FID_RE.search(l).group(1) for l in lines
                                                 if FID_RE.search(l)), ""),
             "units": lines}
            for name, lines in faction_lines.items() if lines]}
        with output_path.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
    else:
        if is_factions_json:
            print("  Note: a .txt output loses faction names: casters then get no spells and "
                  "results are labelled with the file name. Use a .json output to keep them.")
        out = [l for lines in faction_lines.values() for l in lines]
        output_path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
    print(f"\nWrote {len(buckets)} bucketed loadouts to: {output_path}")

    if write_members:
        # One row per original loadout: which bucket stands for it. The analysis
        # step (scripts/analysis_suite.py --members) uses it to give every original
        # loadout its bucket's results under its own unit, faction and points.
        mpath = members_path(output_path)
        clean = lambda t: str(t).replace("\t", " ").replace("\n", " ")  # noqa: E731
        with mpath.open("w", encoding="utf-8", newline="\n") as f:
            f.write("bkt\trep\tfaction\tfaction_id\tunit\tuid\tpoints\n")
            for key, lo in zip(keys, loadouts):
                uid = UID_RE.search(lo.name)
                f.write(f"{bucket_tag[key]}\t{int(rep_of[key] is lo)}\t{clean(lo.faction)}\t"
                        f"{lo.faction_id()}\t{clean(lo.base_name())}\t"
                        f"{uid.group(1) if uid else ''}\t{lo.points}\n")
        print(f"Wrote the members of every bucket to: {mpath}")

    # Calculate and display stats
    reduction_pct = (1 - len(buckets) / len(loadouts)) * 100 if loadouts else 0

    print("\n" + "=" * 60)
    print("REDUCTION STATISTICS")
    print("=" * 60)
    print(f"  Original loadouts:  {len(loadouts):,}")
    print(f"  Bucketed loadouts:  {len(buckets):,}")
    print(f"  Reduction:          {reduction_pct:.1f}%")
    print()

    # Per-unit stats
    print("Per-unit breakdown:")
    print("-" * 60)
    unit_bucket_counts: Dict[str, Tuple[int, int]] = {}
    for stat in bucket_stats:
        unit = stat["unit"]
        if unit not in unit_bucket_counts:
            unit_bucket_counts[unit] = (0, 0)
        orig, buck = unit_bucket_counts[unit]
        unit_bucket_counts[unit] = (orig + stat["size"], buck + 1)

    for unit in sorted(unit_bucket_counts.keys()):
        orig, buck = unit_bucket_counts[unit]
        unit_reduction = (1 - buck / orig) * 100 if orig else 0
        print(f"  {unit}: {orig} -> {buck} ({unit_reduction:.1f}% reduction)")

    # Biggest buckets
    print()
    print("Largest buckets (most loadouts grouped together):")
    print("-" * 60)
    sorted_stats = sorted(bucket_stats, key=lambda x: -x["size"])[:10]
    for stat in sorted_stats:
        pts_min, pts_max = stat["points_range"]
        pts_str = f"{pts_min}pts" if pts_min == pts_max else f"{pts_min}-{pts_max}pts"
        print(f"  {stat['unit']} [BKT:{stat['bucket_hash']}]: "
              f"{stat['size']} loadouts, {pts_str}")

    return {
        "original": len(loadouts),
        "reduced": len(buckets),
        "reduction_pct": reduction_pct,
        "bucket_stats": bucket_stats,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Reduce unit loadouts by bucketing effectively identical units."
    )
    parser.add_argument(
        "input",
        type=Path,
        help="Input .txt file with unit loadouts (e.g., faction.final.merged.txt) "
             "or all_factions_merged.json"
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        help="Output file path (default: <input>.reduced.json for a merged-factions "
             "JSON, else <input>.reduced.txt). A .json output keeps faction names."
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--merge-units",
        action="store_true",
        help="Also merge identical loadouts of different units in a faction"
    )
    scope.add_argument(
        "--merge-identical",
        action="store_true",
        help="Merge identical loadouts across units and factions too (casters stay "
             "per faction: spells). Give the analysis the .members.tsv file so every "
             "unit gets its results back."
    )
    parser.add_argument(
        "--no-members",
        action="store_true",
        help="Don't write <output>.members.tsv (the list of loadouts in each bucket)"
    )

    args = parser.parse_args()

    input_path = args.input
    if not input_path.exists():
        print(f"Error: Input file not found: {input_path}")
        return 1

    output_path = args.output
    if output_path is None:
        stem = input_path.stem.replace(".final.merged", "").replace(".final", "")
        with input_path.open(encoding="utf-8-sig") as f:
            head = f.read(4096)
        ext = ".json" if head.lstrip().startswith("{") and '"factions"' in head else ".txt"
        output_path = input_path.parent / f"{stem}.reduced{ext}"

    scope = "identical" if args.merge_identical else "faction" if args.merge_units else "unit"
    reduce_loadouts(input_path, output_path, scope, not args.no_members)
    return 0


if __name__ == "__main__":
    exit(main())

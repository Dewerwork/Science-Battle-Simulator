#!/usr/bin/env python3
"""Rebuild docs/special_rules_buckets.xlsx from what the simulator does with each rule.

Every rule name is run through the real unit parser (build/rule_signatures), once as a
unit rule and once as a weapon rule. Two names share a bucket only if the parser turns
them into exactly the same simulator rules in both places, so the special-rules
reducer (docs/reduce_loadouts_by_special_rules_buckets.py) never merges loadouts that
play differently. Names the parser ignores go to NO_EFFECT; names the simulator
rejects keep a bucket of their own.

Rule names come from the existing spreadsheet, plus every rule in the Army Forge
books given with --army-data (scripts/import_army_forge.py output), plus an optional
rule-text JSON (--texts, {"Rule Name": "official text"}) whose texts fill a column.

Usage (build the rule_signatures target first):
    python scripts/build_special_rules_buckets.py --army-data army_data
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_XLSX = ROOT / "docs" / "special_rules_buckets.xlsx"
TYPES_HPP = ROOT / "include" / "core" / "types.hpp"
SHEET = "Rules_With_Buckets"


def rule_id_names() -> dict[int, str]:
    """RuleId number -> enum name, read from include/core/types.hpp."""
    text = TYPES_HPP.read_text(encoding="utf-8")
    body = text[text.index("enum class RuleId"):]
    body = body[body.index("{") + 1:body.index("};")]
    body = re.sub(r"//[^\n]*", "", body)
    names: dict[int, str] = {}
    consts: dict[str, int] = {}
    value = -1
    for name, assigned in re.findall(r"([A-Za-z_]\w*)\s*(?:=\s*([A-Za-z_]\w*|\d+))?\s*(?:,|$)", body):
        if assigned:
            value = int(assigned) if assigned.isdigit() else consts[assigned]
        else:
            value += 1
        consts[name] = value
        if not re.fullmatch(r"[A-Z_]+", name):  # PRIMARY_COUNT, COUNT are markers
            names.setdefault(value, name)
    return names


def template(rule: str) -> str:
    """'Tough(3)' -> 'Tough(X)', 'Rending' -> 'Rending'."""
    return re.sub(r"\(\s*[+-]?\d+\s*\)", "(X)", " ".join(str(rule).split()))


def book_rules(army_data: Path) -> set[str]:
    names: set[str] = set()

    def weapon_rules(weapons):
        for w in weapons or []:
            names.update(template(r) for r in w.get("special_rules") or [])

    for path in sorted(army_data.glob("*_units.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for unit in data["units"] if isinstance(data, dict) else data:
            names.update(template(r) for r in unit.get("special_rules") or [])
            weapon_rules(unit.get("weapons"))
            for group in unit.get("upgrade_groups") or []:
                for opt in group.get("options") or []:
                    names.update(template(r) for r in opt.get("rules_granted") or [])
                    weapon_rules(opt.get("weapons"))
    names.discard("")
    return names


def find_rule_signatures() -> Path | None:
    for d in ("build", "build/Release", "Release", "build/RelWithDebInfo"):
        for name in ("rule_signatures", "rule_signatures.exe"):
            if (ROOT / d / name).is_file():
                return ROOT / d / name
    return None


def readable(effect: str, ids: dict[int, str]) -> str:
    """'U3:0 M3:0' -> 'Rending, Rending[melee]'."""
    if not effect:
        return ""
    if effect.startswith("!"):
        return "unsupported (" + effect[1:] + ")"
    out = []
    for tok in effect.split():
        m = re.fullmatch(r"([UMR])(\d+):(\w+)", tok)
        if m:
            where, num, v = m.groups()
            name = ids.get(int(num), f"Rule{num}")
            if v != "0":
                name += f"({v})"
            out.append(name + {"U": "", "M": "[melee]", "R": "[ranged]"}[where])
        elif m := re.fullmatch(r"O(\d+):(\d)\.(\d)\.\d+", tok):  # single-use Buff, Mark or Debuff
            num, scope, near = m.groups()
            out.append(ids.get(int(num), f"Rule{num}") + "[once" + ("", " melee", " weapons")[int(scope)]
                       + (" near" if near == "1" else "") + "]")
        elif tok.startswith("!"):
            out.append("unsupported")
        elif tok.startswith(("Q=", "D=", "T=")):
            if tok.startswith("T="):  # Tough(X) sets every model's wounds too
                continue
            out.append({"Q": "Quality", "D": "Defense"}[tok[0]] + f"({tok[2:]}) stat")
        elif tok == "MCOPY":
            out.append("also fights in melee")
        else:
            out.append(tok)
    return ", ".join(dict.fromkeys(out))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--army-data", type=Path, help="Directory of *_units.json from import_army_forge.py")
    ap.add_argument("--texts", type=Path, help="JSON of official rule texts {name: text}")
    ap.add_argument("--rule-signatures", type=Path,
                    help="Path to the rule_signatures program (default: looked for in build/, "
                         "build/Release/ and Release/)")
    ap.add_argument("-o", "--output", type=Path, default=DEFAULT_XLSX)
    args = ap.parse_args(argv)

    import pandas as pd  # only needed here; keeps --help working without it

    old = pd.read_excel(DEFAULT_XLSX, sheet_name=SHEET) if DEFAULT_XLSX.exists() else None
    old_bucket = {}
    names: set[str] = set()
    if old is not None:
        for _, row in old.iterrows():
            if pd.notna(row.get("Rule Name")):
                n = template(row["Rule Name"])
                names.add(n)
                old_bucket[n.lower()] = str(row.get("Mechanical_Bucket", ""))
    in_books: set[str] = set()
    if args.army_data:
        in_books = book_rules(args.army_data)
        names |= in_books
    texts = {}
    if args.texts:
        texts = {template(k).lower(): v for k, v in json.loads(args.texts.read_text(encoding="utf-8")).items()}
        names |= {template(k) for k in json.loads(args.texts.read_text(encoding="utf-8"))}
    # One spelling per name (case-insensitive), preferring the books' spelling.
    by_lower: dict[str, str] = {}
    for n in sorted(names, key=lambda n: (n not in in_books, n)):
        by_lower.setdefault(n.lower(), n)
    names_sorted = sorted(by_lower.values(), key=str.lower)

    exe = args.rule_signatures or find_rule_signatures()
    if exe is None:
        sys.exit("Error: rule_signatures not found. Build it (cmake --build build --target "
                 "rule_signatures) or pass --rule-signatures.")
    if sys.platform == "win32" and not exe.suffix and exe.with_suffix(".exe").exists():
        exe = exe.with_suffix(".exe")
    proc = subprocess.run([str(exe)], input="\n".join(names_sorted) + "\n",
                          capture_output=True, text=True, check=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    sig = {}
    for line in proc.stdout.splitlines():
        name, unit_fx, weapon_fx = (line.split("\t") + ["", ""])[:3]
        sig[name] = (unit_fx, weapon_fx)

    # Names the simulator rejects and no current book uses (old v3.5 spellings) are
    # dropped: the reducer then keeps such a rule under its own name anyway.
    names_sorted = [n for n in names_sorted
                    if n in in_books or not (sig[n][0].startswith("!") and sig[n][1].startswith("!"))]
    ids = rule_id_names()
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for n in names_sorted:
        groups[sig[n]].append(n)

    bucket_of: dict[str, str] = {}
    used: set[str] = set()
    for (unit_fx, weapon_fx), members in sorted(groups.items(), key=lambda kv: kv[1][0].lower()):
        if not unit_fx and not weapon_fx:
            label = "NO_EFFECT"
        elif unit_fx.startswith("!") and weapon_fx.startswith("!"):
            for n in members:  # unsupported: each name stays on its own
                bucket_of[n] = "UNSUPPORTED:" + n
            continue
        else:
            label = readable(unit_fx, ids) or readable(weapon_fx, ids)
            base, k = label, 2
            while label in used:
                label = f"{base} #{k}"
                k += 1
        used.add(label)
        for n in members:
            bucket_of[n] = label

    rows = []
    for n in names_sorted:
        unit_fx, weapon_fx = sig[n]
        rows.append({
            "Rule Name": n,
            "Mechanical_Bucket": bucket_of[n],
            "As unit rule": readable(unit_fx, ids),
            "As weapon rule": readable(weapon_fx, ids),
            "Same bucket as": ", ".join(m for m in groups[sig[n]] if m != n)[:500],
            "In v3.6.1 books": "Y" if n in in_books else "",
            "Old bucket": old_bucket.get(n.lower(), ""),
            "Official text": texts.get(n.lower(), ""),
        })
    df = pd.DataFrame(rows)
    with pd.ExcelWriter(args.output, engine="openpyxl") as xw:
        df.to_excel(xw, sheet_name=SHEET, index=False)
        ws = xw.sheets[SHEET]
        for col, width in zip("ABCDEFGH", (34, 40, 40, 40, 50, 10, 24, 80)):
            ws.column_dimensions[col].width = width
        ws.freeze_panes = "B2"
    shared = sum(1 for m in groups.values() if len(m) > 1 and bucket_of[m[0]] != "NO_EFFECT"
                 and not bucket_of[m[0]].startswith("UNSUPPORTED:"))
    print(f"{len(rows)} rule names -> {len(set(bucket_of.values()))} buckets "
          f"({shared} shared by several names, "
          f"{sum(1 for b in bucket_of.values() if b == 'NO_EFFECT')} with no effect, "
          f"{sum(1 for b in bucket_of.values() if b.startswith('UNSUPPORTED:'))} unsupported)")
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

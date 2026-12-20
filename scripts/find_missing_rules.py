#!/usr/bin/env python3
"""
Find special rules in a units file that the simulator does not handle.

The simulator's own parser is the judge, not a spreadsheet: every distinct rule
in the units file is put on a one-rule probe unit and run through
`batch_sim --check-rules`, which reports the units the simulator can't rank and
why. A rule is reported as missing only if the parser rejects it.

Reads every units format the simulator reads:
  * text files (one unit header line, then its weapons line, units separated by
    blank lines), e.g. *.final.merged.txt or MERGED_ALL_TXT.txt
  * JSON lists of those lines, or {"factions": [{"name", "units": [...]}]} as
    written by scripts/extract_base_units.py (default_loadouts.json)

Rules are split the way the simulator splits them (commas outside brackets), so
"Hit & Run" and "Spawn(Shooter Grunts [5])" stay one rule.

The report has three parts:
  1. units in the file the simulator excludes, grouped by reason
  2. rules the simulator does not recognise (with counts and sample units)
  3. rules it recognises but deliberately excludes (Aircraft, Spawn, Split)
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_DOCS = ROOT / 'docs'
DEFAULT_UNITS = _DOCS / 'MERGED_ALL_TXT.txt'
DEFAULT_OUTPUT = _DOCS / 'missing_rules_report.txt'

SCRIPT_VERSION = "2.0"

HEADER_RE = re.compile(r'\bQ\d\+\s+D\d\+\s*\|')
WEAPON_RE = re.compile(r'^\s*(?:\d+x\s+)?(?:(\d+)"\s+)?(.*?)\s*\((.*)\)\s*$', re.S)
STAT_RE = re.compile(r'^(?:\d+"|A\d+)$')
# Rejections the simulator makes on purpose; not gaps in rule handling.
BY_DESIGN = ("Aircraft", "Spawn", "Split", "multi-unit weapon", "attached Hero")


def split_outside_brackets(text, delim=','):
    """Split on delim at bracket depth 0 (same idea as the C++ split_respecting_parens)."""
    parts, depth, cur = [], 0, []
    for ch in text:
        if ch in '([':
            depth += 1
        elif ch in ')]':
            depth = max(0, depth - 1)
        if ch == delim and depth == 0:
            parts.append(''.join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append(''.join(cur))
    return [p.strip() for p in parts if p.strip()]


def read_lines(path):
    """Return (lines, book of each line) from a text or JSON units file."""
    raw = Path(path).read_bytes().replace(b'\x00', b'').decode('utf-8', errors='replace')
    if raw.lstrip().startswith(('[', '{')):
        data = json.loads(raw)
        lines, books = [], []
        if isinstance(data, dict):
            groups = [(f.get('name', ''), f.get('units', [])) for f in data.get('factions', [])]
        else:
            groups = [('', data)]
        for book, units in groups:
            for entry in units:
                if isinstance(entry, str):
                    lines.append(entry)
                    books.append(book)
        return lines, books
    lines = raw.splitlines()
    return lines, [''] * len(lines)


def unit_name(header):
    return re.sub(r'\s*\[.*$', '', header.split('|')[0]).strip() or header[:40]


def extract_rules(path):
    """Map each (context, rule, weapon range) to the units that carry it.

    context is 'unit' for rules on the unit header and 'weapon' for weapon rules.
    """
    lines, books = read_lines(path)
    found = defaultdict(list)
    current = None
    for line, book in zip(lines, books):
        line = line.strip()
        if not line:
            continue
        if HEADER_RE.search(line):
            current = unit_name(line)
            if book:
                current = f"{current} ({book})"
            parts = line.split('|')
            if len(parts) >= 3:
                for rule in split_outside_brackets('|'.join(parts[2:])):
                    if rule != '-':
                        found[('unit', rule, None)].append(current)
            continue
        if current is None:
            continue
        for weapon in split_outside_brackets(line):
            m = WEAPON_RE.match(weapon)
            if not m:
                continue
            rng = m.group(1)
            for part in split_outside_brackets(m.group(3)):
                part = part.strip()
                if not part or STAT_RE.match(part):
                    continue
                found[('weapon', part, rng)].append(current)
    return found


def find_batch_sim(explicit=None):
    """Find batch_sim in build/ or, for builds configured in the repository
    folder itself (cmake -S . -B .), next to the sources."""
    if explicit:
        return Path(explicit)
    for base in (ROOT / 'build', ROOT):
        for sub in ('', 'Release', 'RelWithDebInfo', 'Debug', 'MinSizeRel'):
            for name in ('batch_sim.exe', 'batch_sim'):
                p = base / sub / name if sub else base / name
                if p.is_file():
                    return p
    sys.exit("batch_sim not found in build/ or the repository folder. "
             "Build the simulator first or pass --batch-sim.")


def check(batch_sim, units_file, out_prefix):
    """Run batch_sim --check-rules; return {unit name: reason} for excluded units."""
    r = subprocess.run([str(batch_sim), str(units_file), '--check-rules', '-o', str(out_prefix)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"batch_sim --check-rules failed on {units_file}:\n{r.stdout}\n{r.stderr}")
    excluded = []
    with open(f"{out_prefix}.excluded.tsv", encoding='utf-8', errors='replace') as f:
        for row in f:
            cols = row.rstrip('\n').split('\t')
            if len(cols) >= 4 and cols[0] != 'id' and not cols[0].startswith('#'):
                excluded.append((cols[1], cols[2], cols[3]))
    return excluded


def write_probe(path, keys):
    """One unit per rule. Unit rules get a ranged and a melee weapon so that
    rules applied to weapons ("in Melee", "when Shooting") have a target."""
    with open(path, 'w', encoding='utf-8') as f:
        for i, (ctx, rule, rng) in enumerate(keys):
            if ctx == 'unit':
                f.write(f"Probe{i} [1] Q4+ D4+ | 10pts | {rule}\n")
                f.write('12" Probe Gun (A1), Probe Fist (A1)\n\n')
            else:
                f.write(f"Probe{i} [1] Q4+ D4+ | 10pts | -\n")
                prefix = f'{rng}" ' if rng else ''
                f.write(f"{prefix}Probe Weapon (A1, {rule})\n\n")


def is_by_design(reason):
    return reason.startswith(BY_DESIGN)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Report special rules in a units file that the simulator does not handle.")
    ap.add_argument("--units", default=str(DEFAULT_UNITS),
                    help="Units file (.txt or .json, e.g. default_loadouts.json)")
    ap.add_argument("-o", "--output", default=str(DEFAULT_OUTPUT), help="Report to write")
    ap.add_argument("--batch-sim", help="Path to batch_sim (default: looked for in build/)")
    args = ap.parse_args(argv)

    units_file = Path(args.units)
    if not units_file.exists():
        sys.exit(f"ERROR: Units file not found: {units_file}")
    batch_sim = find_batch_sim(args.batch_sim)

    found = extract_rules(units_file)
    keys = sorted(found, key=lambda k: (k[0], k[1], k[2] or ""))

    with tempfile.TemporaryDirectory() as tmp:
        file_excluded = check(batch_sim, units_file, Path(tmp) / 'file')
        probe = Path(tmp) / 'probe.txt'
        write_probe(probe, keys)
        probe_excluded = check(batch_sim, probe, Path(tmp) / 'probe')

    rejected = {}  # key -> reason
    for _book, name, reason in probe_excluded:
        if name.startswith('Probe') and name[5:].isdigit():
            rejected[keys[int(name[5:])]] = reason

    unknown = defaultdict(list)    # rule -> [units]
    by_design = defaultdict(list)
    for key, reason in rejected.items():
        ctx, rule, _ = key
        label = rule if ctx == 'unit' else f"{rule} (weapon)"
        (by_design if is_by_design(reason) else unknown)[label].extend(found[key])

    distinct_rules = {rule for _, rule, _ in keys}
    out = []
    p = out.append
    p("=" * 80)
    p(f"SPECIAL RULES GAP ANALYSIS (v{SCRIPT_VERSION})")
    p("=" * 80)
    p(f"Units file: {units_file}")
    p(f"Checked against: {batch_sim} --check-rules (the simulator's own parser)")
    p("")
    p(f"Distinct rules in file: {len(distinct_rules)}")
    p(f"Not recognised by the simulator: {len(unknown)}")
    p(f"Recognised but excluded by design: {len(by_design)}")
    p("")
    p("-" * 80)
    p(f"UNITS THE SIMULATOR EXCLUDES FROM THIS FILE: {len(file_excluded)}")
    p("-" * 80)
    reasons = Counter(reason for _, _, reason in file_excluded)
    for reason, n in reasons.most_common():
        tag = "by design" if is_by_design(reason) else "NOT HANDLED"
        p(f"  {n:5d}  {reason}  [{tag}]")
    if not file_excluded:
        p("  none")
    p("")
    p("-" * 80)
    p("RULES THE SIMULATOR DOES NOT RECOGNISE")
    p("-" * 80)
    if unknown:
        p(f"{'Rule':<45} {'Units':>6}  Sample unit")
        for rule, units in sorted(unknown.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            p(f"{rule:<45} {len(units):>6}  {units[0]}")
    else:
        p("  none: every rule in this file is handled")
    p("")
    p("-" * 80)
    p("RULES EXCLUDED BY DESIGN (unit is not ranked)")
    p("-" * 80)
    if by_design:
        for rule, units in sorted(by_design.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            p(f"{rule:<45} {len(units):>6}  {units[0]}")
    else:
        p("  none")

    text = "\n".join(out) + "\n"
    print(text)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(text, encoding='utf-8')
    print(f"Report written to: {args.output}")
    return 1 if unknown else 0


if __name__ == '__main__':
    sys.exit(main())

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

Files are streamed, so multi-gigabyte reduced files work: only the distinct
rules are sent to batch_sim, never the whole file.

The report has three parts:
  1. units in the file excluded because of a rule, grouped by reason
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

SCRIPT_VERSION = "2.2"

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


NAME_LINE_RE = re.compile(r'^\s*"name"\s*:\s*("(?:[^"\\]|\\.)*")')
STRING_LINE_RE = re.compile(r'^\s*("(?:[^"\\]|\\.)*")\s*,?\s*$')


def iter_lines(path):
    """Yield (line, book) from a text or JSON units file without loading it whole.

    Indented JSON (as json.dump(indent=...) writes it, one array element per
    line) is streamed line by line; compact JSON is loaded in one go.
    """
    with open(path, 'rb') as f:
        head = f.read(4096).replace(b'\x00', b'').lstrip()
    is_json = head.startswith((b'[', b'{'))
    if is_json and b'\n' not in head.split(b'"', 1)[-1][:2048]:
        data = json.loads(Path(path).read_bytes().replace(b'\x00', b'').decode('utf-8', 'replace'))
        if isinstance(data, dict):
            groups = [(g.get('name', ''), g.get('units', [])) for g in data.get('factions', [])]
        else:
            groups = [('', data)]
        for book, units in groups:
            for entry in units:
                if isinstance(entry, str):
                    yield entry, book
        return
    book = ''
    with open(path, 'rb') as f:
        for raw in f:
            line = raw.replace(b'\x00', b'').decode('utf-8', errors='replace')
            if not is_json:
                yield line, ''
                continue
            m = NAME_LINE_RE.match(line)
            if m:
                book = json.loads(m.group(1))
                continue
            m = STRING_LINE_RE.match(line)
            if m:
                yield json.loads(m.group(1)), book


def unit_name(header):
    return re.sub(r'\s*\[.*$', '', header.split('|')[0]).strip() or header[:40]


def iter_units(path):
    """Yield (unit label, [(context, rule, weapon range), ...]) per unit.

    context is 'unit' for rules on the unit header and 'weapon' for weapon rules.
    """
    current, keys = None, []
    for line, book in iter_lines(path):
        line = line.strip()
        if not line:
            continue
        if HEADER_RE.search(line):
            if current is not None:
                yield current, keys
            current = unit_name(line) + (f" ({book})" if book else "")
            keys = []
            parts = line.split('|')
            if len(parts) >= 3:
                for rule in split_outside_brackets('|'.join(parts[2:])):
                    if rule != '-':
                        keys.append(('unit', rule, None))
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
                if part and not STAT_RE.match(part):
                    keys.append(('weapon', part, rng))
    if current is not None:
        yield current, keys


def extract_rules(path):
    """Count units per (context, rule, range) and keep the first unit as a sample."""
    counts, samples, units = Counter(), {}, 0
    for name, keys in iter_units(path):
        units += 1
        for key in set(keys):
            counts[key] += 1
            samples.setdefault(key, name)
    return counts, samples, units


def supports_check_rules(exe):
    """True if this batch_sim is new enough to have --check-rules (an older one
    ignores the flag and runs a full simulation on the probe file instead)."""
    try:
        r = subprocess.run([str(exe), '-h'], capture_output=True, text=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return '--check-rules' in (r.stdout + r.stderr)


def find_batch_sim(explicit=None):
    """Find a batch_sim that has --check-rules: in build/ or, for builds configured
    in the repository folder itself (cmake -S . -B .), next to the sources.
    Several copies can exist after rebuilding into another folder; the newest
    one that supports --check-rules wins."""
    if explicit:
        if not supports_check_rules(explicit):
            sys.exit(f"{explicit} has no --check-rules option: it was built from older "
                     "code. Rebuild the simulator.")
        return Path(explicit)
    found = []
    for base in (ROOT / 'build', ROOT):
        for sub in ('', 'Release', 'RelWithDebInfo', 'Debug', 'MinSizeRel'):
            for name in ('batch_sim.exe', 'batch_sim'):
                p = base / sub / name if sub else base / name
                if p.is_file() and p not in found:
                    found.append(p)
    if not found:
        sys.exit("batch_sim not found in build/ or the repository folder. "
                 "Build the simulator first or pass --batch-sim.")
    usable = [p for p in found if supports_check_rules(p)]
    if not usable:
        sys.exit("batch_sim was found but every copy is older than this script (no "
                 "--check-rules option):\n  " + "\n  ".join(map(str, found)) +
                 "\nRebuild the simulator ('Configure build', then 'Build simulator').")
    return max(usable, key=lambda p: p.stat().st_mtime)


def check(batch_sim, units_file, out_prefix):
    """Run batch_sim --check-rules on a probe file; return (book, unit, reason) rows."""
    r = subprocess.run([str(batch_sim), str(units_file), '--check-rules', '-o', str(out_prefix)],
                       capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        sys.exit(f"batch_sim --check-rules failed on {units_file} (exit code {r.returncode}):\n"
                 f"{r.stdout}\n{r.stderr}")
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
    out_path = Path(args.output)
    if out_path.suffix.lower() not in ('.txt', '.md', '.log', ''):
        sys.exit(f"ERROR: the report would overwrite {out_path}. Pick a .txt file for the report.")
    batch_sim = find_batch_sim(args.batch_sim)
    print(f"Using {batch_sim}", flush=True)

    # Only the distinct rules go through batch_sim (one tiny probe unit each), so
    # files with millions of loadouts need no more memory than a small one.
    counts, samples, total_units = extract_rules(units_file)
    keys = sorted(counts, key=lambda k: (k[0], k[1], k[2] or ""))

    with tempfile.TemporaryDirectory() as tmp:
        probe = Path(tmp) / 'probe.txt'
        write_probe(probe, keys)
        probe_excluded = check(batch_sim, probe, Path(tmp) / 'probe')

    rejected = {}  # key -> reason
    for _book, name, reason in probe_excluded:
        if name.startswith('Probe') and name[5:].isdigit():
            rejected[keys[int(name[5:])]] = reason

    unknown, by_design = Counter(), Counter()   # label -> units
    sample_of = {}
    for key, reason in rejected.items():
        ctx, rule, _ = key
        label = rule if ctx == 'unit' else f"{rule} (weapon)"
        (by_design if is_by_design(reason) else unknown)[label] += counts[key]
        sample_of.setdefault(label, samples[key])

    # Second pass: which units of the file lose their ranking, and to which rule.
    file_excluded = Counter()
    if rejected:
        for _name, ukeys in iter_units(units_file):
            for key in ukeys:
                if key in rejected:
                    file_excluded[rejected[key]] += 1
                    break

    distinct_rules = {rule for _, rule, _ in keys}
    out = []
    p = out.append
    p("=" * 80)
    p(f"SPECIAL RULES GAP ANALYSIS (v{SCRIPT_VERSION})")
    p("=" * 80)
    p(f"Units file: {units_file}")
    p(f"Checked against: {batch_sim} --check-rules (the simulator's own parser)")
    p("")
    p(f"Units in file: {total_units}")
    p(f"Distinct rules in file: {len(distinct_rules)}")
    p(f"Not recognised by the simulator: {len(unknown)}")
    p(f"Recognised but excluded by design: {len(by_design)}")
    p("")
    p("-" * 80)
    p(f"UNITS EXCLUDED BECAUSE OF A RULE: {sum(file_excluded.values())}")
    p("-" * 80)
    for reason, n in file_excluded.most_common():
        tag = "by design" if is_by_design(reason) else "NOT HANDLED"
        p(f"  {n:8d}  {reason}  [{tag}]")
    if not file_excluded:
        p("  none")
    p("")
    p("-" * 80)
    p("RULES THE SIMULATOR DOES NOT RECOGNISE")
    p("-" * 80)
    if unknown:
        p(f"{'Rule':<45} {'Units':>8}  Sample unit")
        for rule, n in sorted(unknown.items(), key=lambda kv: (-kv[1], kv[0])):
            p(f"{rule:<45} {n:>8}  {sample_of[rule]}")
    else:
        p("  none: every rule in this file is handled")
    p("")
    p("-" * 80)
    p("RULES EXCLUDED BY DESIGN (unit is not ranked)")
    p("-" * 80)
    if by_design:
        for rule, n in sorted(by_design.items(), key=lambda kv: (-kv[1], kv[0])):
            p(f"{rule:<45} {n:>8}  {sample_of[rule]}")
    else:
        p("  none")

    text = "\n".join(out) + "\n"
    print(text)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding='utf-8')
    print(f"Report written to: {args.output}")
    return 1 if unknown else 0


if __name__ == '__main__':
    sys.exit(main())

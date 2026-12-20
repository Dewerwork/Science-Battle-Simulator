#!/usr/bin/env python3
"""find_missing_rules.py must use the simulator's parser as the judge.

Usage: check_find_missing_rules.py <batch_sim>
A made-up rule (on the unit and on a weapon) must be reported; real rules,
including "Hit & Run" and Spawn(...) with unit names inside, must not be.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
batch_sim = sys.argv[1]
units = ('Probe Unit [1] Q4+ D4+ | 50pts | Tough(3), Made Up Rule, Hit & Run, '
         'Spawn(Shooter Grunts [5]), Assault\n'
         '12" Gun (A2, Bogus Shot, Assault, AP(1)), Fist (A3, Rending)\n\n'
         'Clean Unit [1] Q4+ D4+ | 40pts | Ignores Cover, Unique Hero, Caster(2)\n'
         'Fist (A3, AP(1))\n\n')
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / 'units.txt'
    src.write_text(units)
    report = Path(tmp) / 'report.txt'
    r = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'find_missing_rules.py'),
                        '--units', str(src), '-o', str(report), '--batch-sim', batch_sim],
                       capture_output=True, text=True)
    text = report.read_text() if report.exists() else r.stdout + r.stderr
unknown = text.split('RULES THE SIMULATOR DOES NOT RECOGNISE')[1].split('RULES EXCLUDED BY DESIGN')[0]
design = text.split('RULES EXCLUDED BY DESIGN')[1]
problems = []
if r.returncode != 1:
    problems.append(f"exit code {r.returncode}, expected 1 (unknown rules present)")
for rule in ('Made Up Rule', 'Bogus Shot (weapon)'):
    if rule not in unknown:
        problems.append(f"{rule} not reported")
for rule in ('Hit & Run', 'Assault', 'Rending', 'Ignores Cover', 'Unique Hero', 'Caster', 'Tough',
             'Hit\n', 'Run\n', 'Shooter Grunts\n'):
    if rule in unknown:
        problems.append(f"{rule.strip()} wrongly reported as unknown")
if 'Spawn(Shooter Grunts [5])' not in design:
    problems.append("Spawn not listed as excluded by design")
if problems:
    print(text)
    sys.exit("FAIL: " + "; ".join(problems))
print("PASS")

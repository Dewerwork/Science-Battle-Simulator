#!/usr/bin/env python3
"""Runs screen_sim on a small units file, then scripts/screening_report.py on its output."""
import csv
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    screen_sim, analyzer = (str(Path(p).resolve()) for p in sys.argv[1:3])
    with tempfile.TemporaryDirectory() as tmp:
        units = Path(tmp) / "units.txt"
        shutil.copy(ROOT / "docs" / "Example_units.txt", units)
        subprocess.run([screen_sim, str(units), "-t", "2"], check=True, cwd=tmp,
                       stdout=subprocess.DEVNULL)
        out = Path(tmp) / "out"
        subprocess.run([sys.executable, str(ROOT / "scripts" / "screening_report.py"), str(units),
                        "-o", str(out), "--analyzer", analyzer], check=True, cwd=tmp)
        for name in ("overview", "units", "finalists", "factions", "trait_effects",
                     "rule_effects", "winrate_hist", "cost_curve"):
            if not (out / f"{name}.csv").exists():
                print(f"missing {name}.csv")
                return 1
        rows = list(csv.DictReader(open(out / "units.csv")))
        if not rows or any(not 0 <= float(r["win_median"]) <= 100 for r in rows):
            print("bad units.csv")
            return 1
        loadouts = sum(int(r["loadouts"]) for r in rows)
        ov = next(csv.DictReader(open(out / "overview.csv")))
        if int(ov["loadouts"]) != loadouts:
            print("overview and units disagree on the loadout count")
            return 1
    print("screening_report OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())

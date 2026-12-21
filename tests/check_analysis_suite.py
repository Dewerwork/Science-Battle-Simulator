#!/usr/bin/env python3
"""Run scripts/analysis_suite.py on a tiny all-vs-all run in each batch_sim format.

Usage: check_analysis_suite.py <batch_sim> <analyze_results>
Skips (exit 0) when numpy or pandas is not installed.
"""
import csv
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

try:
    import numpy  # noqa: F401
    import pandas  # noqa: F401
except ImportError:
    print("SKIP: numpy/pandas not installed")
    sys.exit(0)


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    batch_sim, analyzer = (str(Path(a).resolve()) for a in sys.argv[1:3])
    units = REPO / "docs" / "Example_units.txt"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name, flags, h2h in [("default", [], True), ("E", ["-E"], True), ("A", ["-A"], False)]:
            res = tmp / f"{name}.bin"
            subprocess.run([batch_sim, str(units), *flags, "-q", "-t", "2", "-o", str(res)],
                           check=True, cwd=tmp, stdout=subprocess.DEVNULL)
            out = tmp / f"out_{name}"
            subprocess.run([sys.executable, str(REPO / "scripts" / "analysis_suite.py"), str(res),
                            str(units), "-o", str(out), "--analyzer", analyzer], check=True)
            table = rows(out / "units.csv")
            assert table, f"{name}: no units"
            for u in table:
                assert 0 <= float(u["win_rate"]) <= 100, (name, u["name"], u["win_rate"])
            assert (out / "h2h_units.csv").exists() == h2h, f"{name}: head-to-head tables"
            if h2h:
                h = rows(out / "h2h_units.csv")
                assert len(h) == len(table), (name, len(h), len(table))
                # Each unit meets every other unit twice (once per side) with one match per pairing.
                n = len(table)
                for u in table:
                    assert float(u["matchups"]) == 2 * (n - 1), (name, u["name"], u["matchups"])
            print(f"{name}: {len(table)} units OK")


if __name__ == "__main__":
    main()

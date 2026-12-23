#!/usr/bin/env python3
"""Run scripts/analysis_suite.py on a tiny all-vs-all run in each batch_sim format.

Usage: check_analysis_suite.py <batch_sim> <analyze_results>
Skips (exit 0) when numpy or pandas is not installed.
"""
import csv
import json
import re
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
        for name, flags, h2h in [("default", [], True), ("E", ["-E"], True), ("e", ["-e"], True), ("A", ["-A"], False)]:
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
            summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
            assert summary["matchups"] == len(table) * (len(table) - 1), (name, summary["matchups"])
            print(f"{name}: {len(table)} units OK")
        # Too few units for any rule to be compared.
        small = tmp / "small.txt"
        small.write_text("\n".join(f"Squad{i} [5] Q{3 + i % 3}+ D4+ | {60 + 10 * i}pts | Fearless\n"
                                   f'5x 24" Rifle (A{1 + i % 2}), 5x CCW (A1)\n' for i in range(6)), encoding="utf-8")
        subprocess.run([batch_sim, str(small), "-A", "-q", "-t", "2", "-o", "small.bin"],
                       check=True, cwd=tmp, stdout=subprocess.DEVNULL)
        subprocess.run([sys.executable, str(REPO / "scripts" / "analysis_suite.py"), str(tmp / "small.bin"),
                        str(small), "-o", str(tmp / "out_small"), "--analyzer", analyzer], check=True)
        assert not rows(tmp / "out_small" / "rule_effects.csv")
        check_members(tmp, batch_sim, analyzer, units)


def check_members(tmp, batch_sim, analyzer, units):
    """--members: a reduced run's results go to every unit a bucket stands for."""
    lines = units.read_text(encoding="utf-8").splitlines()
    copies = []   # the first three units again under another name and faction
    for i, line in enumerate(lines):
        if "[FID:" in line and len(copies) < 9:
            copies += [re.sub(r"^.*? \[FID:[0-9A-F]+\]", "Copy Unit [FID:ABCDEF01]", line),
                       lines[i + 1], ""]
    src = tmp / "members_src.json"
    src.write_text(json.dumps({"factions": [
        {"name": "GF - First", "faction_id": "", "units": lines},
        {"name": "GF - Second", "faction_id": "ABCDEF01", "units": copies}]}), encoding="utf-8")
    red = tmp / "members_red.json"
    subprocess.run([sys.executable, str(REPO / "docs" / "reduce_loadouts_by_bucket.py"), str(src),
                    "-o", str(red), "--merge-identical"], check=True, stdout=subprocess.DEVNULL)
    members = Path(str(red) + ".members.tsv")
    res = tmp / "members.bin"
    subprocess.run([batch_sim, str(red), "-q", "-t", "2", "-o", str(res)],
                   check=True, cwd=tmp, stdout=subprocess.DEVNULL)
    plain, mapped = tmp / "out_plain", tmp / "out_members"
    for out, extra in [(plain, []), (mapped, ["--members", str(members)])]:
        subprocess.run([sys.executable, str(REPO / "scripts" / "analysis_suite.py"), str(res),
                        str(red), "-o", str(out), "--analyzer", analyzer, *extra], check=True)
    sim, table = rows(plain / "units.csv"), rows(mapped / "units.csv")
    assert not any(u["name"] == "Copy Unit" for u in sim), "copies should have been merged"
    copies_out = [u for u in table if u["name"] == "Copy Unit"]
    assert len(copies_out) == 3 and all(u["faction"] == "Second" for u in copies_out), copies_out
    by_bucket = {}
    for u in table:
        by_bucket.setdefault(u["bucket"], []).append(u)
    for u in copies_out:
        twins = by_bucket[u["bucket"]]
        assert len(twins) >= 2 and len({t["win_rate"] for t in twins}) == 1, twins
        assert sum(t["is_representative"] == "True" for t in twins) == 1, twins
    assert len(table) == len(sim) + 3, (len(table), len(sim))
    assert (mapped / "members.csv").exists()
    print(f"members: {len(sim)} simulated loadouts -> {len(table)} unit rows OK")


if __name__ == "__main__":
    main()

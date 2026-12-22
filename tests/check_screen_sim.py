#!/usr/bin/env python3
"""Checks screen_sim: panel choice, results, resume, finalists and the hand-off to batch_sim.

Usage: check_screen_sim.py <screen_sim> <batch_sim>
"""
import csv
import json
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

screen, batch = (str(Path(a).resolve()) for a in sys.argv[1:3])


def loadout(name, pts, attacks, rules="Tough(3)", weapon="Claws"):
    return [f"{name} [FID:AAAAAAAA] [BKT:{abs(pts * 64 + attacks):08X}] [1] Q4+ D4+ | {pts}pts | {rules}",
            f"{weapon} (A{attacks})", ""]


def heads(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [(f["name"], l) for f in data["factions"] for l in f["units"] if "pts |" in l]


RULESET = Path(__file__).resolve().parents[1] / "include" / "core" / "ruleset.hpp"
M64 = (1 << 64) - 1


def fnv(text, h=14695981039346656037):  # as in screen_sim.cpp
    for c in text.encode("utf-8"):
        h = ((h ^ c) * 1099511628211) & M64
    return h


def mix(x):  # as in screen_sim.cpp
    x = (x + 0x9E3779B97F4A7C15) & M64
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & M64
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & M64
    return x ^ (x >> 31)


def run(*cmd, ok=True):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    assert (r.returncode == 0) == ok, (cmd, r.stdout[-2000:], r.stderr[-2000:])
    return r.stdout + r.stderr


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    # "Beast": nine prices, where the 140pt one is far better than its cost.
    beast = [l for k in range(9) for l in loadout("Beast", 100 + 10 * k, 20 if k == 4 else 2 + k // 3)]
    single = loadout("Loner", 90, 3)
    same_price = loadout("Twin", 80, 2) + loadout("Twin", 80, 3)
    plane = loadout("Plane", 200, 9, "Aircraft, Tough(6)")
    quoted = loadout('Wolf', 120, 3, weapon='24" Bow')
    quoted[1] = '24" Bow (A3)'
    src = tmp / "in.json"
    src.write_text(json.dumps({"factions": [
        {"name": "GF - One", "faction_id": "AAAAAAAA", "units": beast + single + same_price},
        {"name": "GF - Tw\u00f6", "faction_id": "AAAAAAAA", "units": plane + quoted}]}, indent=2), encoding="utf-8")

    out = tmp / "s"
    log = run(screen, src, "-o", out, "--top", 2, "-n", 4, "-t", 3)
    panel = heads(f"{out}.panel.json")
    prices = lambda name: [int(re.search(r"(\d+)pts", h).group(1)) for _, h in panel if h.startswith(name + " ")]  # noqa: E731
    assert prices("Beast") == [100, 140, 180], panel          # cheapest, middle, most expensive
    assert prices("Loner") == [90] and prices("Twin") == [80] and prices("Wolf") == [120], panel
    assert not prices("Plane"), panel                         # can't be ranked, so not an opponent
    assert "Plane\t1\tAircraft" in Path(f"{out}.excluded.tsv").read_text(encoding="utf-8")

    raw = Path(f"{out}.screen.bin").read_bytes()
    assert len(raw) == 16 + 8 * 14, len(raw)                  # 14 loadouts, file order
    records = [struct.unpack_from("<2I", raw, 16 + 8 * i) for i in range(14)]
    assert records[12] == (0, 0) and all(w + d <= 6 * 4 for w, d in records), records

    finalists = heads(f"{out}.finalists.json")
    count = lambda name: sum(h.startswith(name + " ") for _, h in finalists)  # noqa: E731
    assert [count(n) for n in ("Beast", "Loner", "Twin", "Plane", "Wolf")] == [2, 1, 2, 0, 1], finalists
    assert finalists[-1][0] == "GF - Tw\u00f6", finalists
    assert '24\\" Bow' in Path(f"{out}.finalists.json").read_text(encoding="utf-8")
    table = list(csv.DictReader(open(f"{out}.finalists.tsv", encoding="utf-8", newline=""),
                                delimiter="\t", quoting=csv.QUOTE_NONE))
    top = [r for r in table if r["unit"] == "Beast" and r["rank_in_unit"] == "1"]
    assert len(top) == 1 and top[0]["points"] == "140", top   # the 20-attack build wins most

    # Finalists: most wins, then damage dealt, damage taken, value for points. Few
    # opponents and one match each, so many builds tie on wins.
    crowd = [l for k in range(60) for l in loadout("Crowd", 100 + k, 4 + k % 5)] + loadout("Loner", 90, 3)
    tied = tmp / "tied.json"
    tied.write_text(json.dumps({"factions": [{"name": "GF - One", "units": crowd}]}), encoding="utf-8")
    read = lambda p: list(csv.DictReader(open(p, encoding="utf-8", newline=""),  # noqa: E731
                                         delimiter="\t", quoting=csv.QUOTE_NONE))
    run(screen, tied, "-o", tmp / "all", "--top", 100)
    run(screen, tied, "-o", tmp / "few", "--top", 5)
    ranked = sorted((r for r in read(tmp / "all.finalists.tsv") if r["unit"] == "Crowd"),
                    key=lambda r: int(r["rank_in_unit"]))
    assert len(ranked) == 60 and len({r["win_rate"] for r in ranked}) < 60, ranked
    keys = [(-float(r["win_rate"]), -float(r["damage_dealt"]), float(r["damage_taken"])) for r in ranked]
    assert keys == sorted(keys), keys
    few = sorted((r for r in read(tmp / "few.finalists.tsv") if r["unit"] == "Crowd"),
                 key=lambda r: int(r["rank_in_unit"]))
    assert few == ranked[:5], (few, ranked[:5])               # the shortlist drops nobody it shouldn't

    # Same seed, other thread count: identical results.
    run(screen, src, "-o", tmp / "again", "--top", 2, "-n", 4, "-t", 1)
    assert (tmp / "again.screen.bin").read_bytes() == raw
    # An interrupted run (cut mid-record) continues and ends up the same.
    Path(f"{out}.screen.bin").write_bytes(raw[:16 + 8 * 5 + 3])
    log = run(screen, src, "-o", out, "--top", 2, "-n", 4)
    assert "Continuing: 5 of 14" in log, log
    assert Path(f"{out}.screen.bin").read_bytes() == raw
    # Other options would mix two different runs: refused unless --fresh.
    assert "--fresh" in run(screen, src, "-o", out, "-n", 5, ok=False)
    assert Path(f"{out}.screen.bin").read_bytes() == raw
    run(screen, src, "-o", out, "-n", 5, "--fresh")
    run(screen, src, "--top", "x", ok=False)

    # A run made before Buffs became single use: only the loadouts with one are replayed.
    src2, out2 = tmp / "buffs.json", tmp / "buffs"
    units = loadout("Plain", 100, 6) + loadout("Buffed", 100, 6, "Tough(3), Precision Attacks Buff") + loadout("Other", 90, 5)
    src2.write_text(json.dumps({"factions": [{"name": "GF - One", "units": units}]}), encoding="utf-8")
    run(screen, src2, "-o", out2, "-n", 50)
    fresh = Path(f"{out2}.screen.bin").read_bytes()
    lines = [("GF - One", units[i], units[i + 1]) for i in (0, 3, 6)]
    panel = json.loads(Path(f"{out2}.panel.json").read_text(encoding="utf-8"))["factions"][0]["units"]
    old = fnv(re.search(r'previous_ruleset_revision\[\] = "([^"]+)"', RULESET.read_text(encoding="utf-8")).group(1))
    for part in [x for line in lines for x in line] + [x for x in panel if x]:
        old = fnv(part, old)
    old = mix(old ^ mix(50) ^ mix(mix(1)))
    stale = struct.pack("<II", 7, 7)
    Path(f"{out2}.screen.bin").write_bytes(fresh[:8] + struct.pack("<Q", old) + stale * 3)
    log = run(screen, src2, "-o", out2, "-n", 50)
    assert "1 loadouts played again" in log and "Continuing: 3 of 3" in log, log
    assert Path(f"{out2}.screen.bin").read_bytes() == fresh[:16] + stale + fresh[24:32] + stale

    # batch_sim plays the finalists all-vs-all.
    log = run(batch, f"{out}.finalists.json", "-q", "-t", 2, "-c", tmp / "ck", "-o", tmp / "finals.bin")
    assert "Loaded 9 units" in log, log   # Beast 5, Loner 1, Twin 2, Wolf 1

print("screen_sim checks passed")

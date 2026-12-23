#!/usr/bin/env python3
"""Recounts result files record by record and compares with what the tools report.

Usage: check_result_files.py <batch_sim> <chunk_sim> <analyze_results>
"""
import csv
import math
import struct
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

batch, chunk, analyze = [str(Path(arg).resolve()) for arg in sys.argv[1:4]]
UNITS = [(f"Unit{i}", 1 + 2 * (i % 3), 3 + i % 3, 40 + 20 * i, 1 + i % 4) for i in range(8)]


def units_text(units):
    return "\n".join(f'{name} [{models}] Q{q}+ D4+ | {pts}pts | Tough(3)\nRifle (24", A{a}), Sword (A{a})\n'
                     for name, models, q, pts, a in units)


def extended(path):
    """24-byte records: (a, b, winner, games a/b, rounds, wounds a/b, kills a/b, held a/b, endings)."""
    data = path.read_bytes()[16:]
    assert len(data) % 24 == 0
    return [struct.unpack("<IIBBBBHHBBBBBBxx", data[i:i + 24]) for i in range(0, len(data), 24)]


def compact_extended(path):
    data = path.read_bytes()[16:]
    out = []
    for i in range(0, len(data), 16):
        a, b, o, rounds, wa, wb, ka, kb, hold, x = struct.unpack("<II8B", data[i:i + 16])
        out.append((a, b, o & 3, o >> 2 & 3, o >> 4 & 3, rounds,
                    (x >> 2 & 3) * 1024 + wa * 4 + (x & 3), (x >> 6) * 1024 + wb * 4 + (x >> 4 & 3),
                    ka, kb, hold & 15, hold >> 4))
    return out


def aggregated(path):
    data = path.read_bytes()
    magic, version, count, opponents = struct.unpack_from("<4I", data)
    assert version == 5 and len(data) == 16 + 128 * count, (version, count, len(data))
    rows = [struct.unpack_from("<IHH6IQQIII", data, 16 + 128 * i) for i in range(count)]
    return {r[0]: dict(seats=r[2], n=r[3], wins=r[4], losses=r[5], draws=r[6], dealt=r[9], taken=r[10])
            for r in rows}


def recount(records):
    """Per unit from both seats, mirror matches left out."""
    s = defaultdict(lambda: [0, 0, 0, 0])   # matches, wins, wounds dealt, wounds taken
    for r in records:
        a, b, winner, wa, wb = r[0], r[1], r[2], r[6], r[7]
        if a == b:
            continue
        for unit, won, dealt, taken in ((a, winner == 0, wa, wb), (b, winner == 1, wb, wa)):
            for k, v in enumerate((1, won, dealt, taken)):
                s[unit][k] += v
    return s


with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)

    def run(*args, fails=False):
        r = subprocess.run([str(a) for a in args], cwd=root, text=True, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=120)
        assert bool(r.returncode) == fails, r.stdout
        return r.stdout

    def stats(results):
        run(analyze, "csv-stats", results, "units.txt", "stats.csv")
        with open(root / "stats.csv", newline="", encoding="utf-8") as f:
            return {int(r["unit_id"]): r for r in csv.DictReader(f)}

    n = len(UNITS)
    (root / "units.txt").write_text(units_text(UNITS), encoding="utf-8")

    # Every field of the big records is filled, and the tools' figures match a recount.
    run(batch, "units.txt", "-q", "-t", "2", "-n", "20", "-e", "-o", "e.bin")
    e = extended(root / "e.bin")
    assert len(e) == n * n * 20
    for r in e:
        played = r[3] + r[4]
        assert 2 <= r[5] <= 12, r                  # rounds of 2 or 3 games
        ends = [r[12] & 7, r[12] >> 3 & 7, r[12] >> 6 | (r[13] & 1) << 2]
        assert all(x <= 5 for x in ends) and played + ends.count(5) in (2, 3), r
    assert any(r[12] for r in e), "no game ended with a unit lost"

    run(batch, "units.txt", "-q", "-t", "2", "-n", "20", "-E", "-o", "x.bin")
    x = compact_extended(root / "x.bin")
    assert any(r[6] % 4 for r in x), "wounds are still multiples of 4"
    assert all(r[5] >= 2 for r in x)
    for name, records in (("e.bin", e), ("x.bin", x)):
        table, mine = stats(name), recount(records)
        for u, (m, wins, dealt, taken) in mine.items():
            assert m == 2 * (n - 1) * 20 and int(table[u]["matches"]) == m, table[u]
            assert int(table[u]["wins"]) == wins
            assert math.isclose(float(table[u]["avg_wounds_dealt"]), dealt / m, abs_tol=0.01)
            assert math.isclose(float(table[u]["avg_wounds_received"]), taken / m, abs_tol=0.01)
    mean = [sum(r[6] + r[7] for r in recs) / len(recs) for recs in (e, x)]
    assert abs(mean[0] - mean[1]) < 0.12 * mean[0], mean

    # -A counts both seats, so one match gives two rows: sums over all units must balance.
    log = run(batch, "units.txt", "-q", "-t", "2", "-n", "20", "-A", "-o", "a.bin")
    assert "1. Unit" in log, "no top units for -A"
    assert f"Total Matches: {n * (n - 1) * 20}" in log, log

    def balanced(rows, matches):
        assert len(rows) == n
        for r in rows.values():
            assert r["seats"] == 2 and r["n"] == matches, r
            assert r["wins"] + r["losses"] + r["draws"] == r["n"]
        assert sum(r["wins"] for r in rows.values()) == sum(r["losses"] for r in rows.values())
        assert sum(r["dealt"] for r in rows.values()) == sum(r["taken"] for r in rows.values())

    balanced(aggregated(root / "a.bin"), 2 * (n - 1) * 20)
    expected = recount(e)
    for u, r in aggregated(root / "a.bin").items():
        p = expected[u][1] / expected[u][0]
        assert abs(r["wins"] / r["n"] - p) < 0.2, (u, r, p)

    # Chunks: column-split aggregated runs and sampled runs give one row per unit.
    run(chunk, "plan", "units.txt", "--grid", "3,5", "-o", "grid", "-f", "aggregated")
    run(chunk, "run", "grid/manifest.txt", "--all", "-t", "2", "-q")
    run(chunk, "merge", "grid/manifest.txt", "-o", "grid.bin")
    balanced(aggregated(root / "grid.bin"), 2 * (n - 1))
    run(chunk, "plan", "units.txt", "-r", "3", "-o", "sampled")
    run(chunk, "run", "sampled/manifest.txt", "--all", "-t", "2", "-q", "--sample-rate", "0.5",
        "--showcase-strategy", "closest_win")
    run(chunk, "merge", "sampled/manifest.txt", "-o", "sampled.bin")
    balanced(aggregated(root / "sampled.bin"), 2 * (n - 1))
    replay = (root / "sampled/chunk_0_showcases.bin").read_bytes()
    count = struct.unpack_from("<I", replay, 8)[0]
    first = 32 + 8 * count + 32     # file header, index, match header and totals
    games = [replay[first + 84 * g: first + 84 * g + 3] for g in range(2)]
    assert count and all(1 <= g[1] <= 4 and g[2] <= 5 for g in games), games

    # A chunk of another format or size is refused, and nothing is written.
    before = (root / "sampled.bin").read_bytes()
    part = root / "sampled/chunk_000001.bin"
    good = part.read_bytes()
    part.write_bytes(good[:4] + struct.pack("<I", 1) + good[8:])
    assert "another result format" in run(chunk, "merge", "sampled/manifest.txt", "-o", "sampled.bin", fails=True)
    part.write_bytes(good[:-5])
    assert "expected size" in run(chunk, "merge", "sampled/manifest.txt", "-o", "sampled.bin", fails=True)
    assert (root / "sampled.bin").read_bytes() == before
    part.write_bytes(good)

    # A cut-off chunk stays "in progress" until it is asked for.
    status = root / "sampled/status.txt"
    lines = status.read_text().splitlines()
    k = next(i for i, l in enumerate(lines) if l.startswith("1\t"))
    fields = lines[k].split("\t")
    fields[1] = "1"
    lines[k] = "\t".join(fields)
    status.write_text("\n".join(lines) + "\n")
    assert "No chunks to process" in run(chunk, "run", "sampled/manifest.txt", "--all", "-q")
    assert "No chunks" not in run(chunk, "run", "sampled/manifest.txt", "--all", "--retry-running", "-q")

    # Resuming needs the same units and format. The save interval also works when it is
    # no multiple of the batch size.
    args = ("-q", "-t", "2", "-n", "20", "-b", "300", "-i", "500", "-c", "cp.bin", "-o", "r.bin")
    run(batch, "units.txt", *args)
    total = n * n * 20
    saved = (root / "cp.bin").read_bytes()
    assert len(saved) == 32 and struct.unpack_from("<QQ", saved) == (total, total)
    whole = (root / "r.bin").read_bytes()

    def cut(done=600):
        (root / "cp.bin").write_bytes(struct.pack("<Q", done) + saved[8:])
        (root / "r.bin").write_bytes(whole[:16 + 8 * done])

    cut()
    assert "RESUMING" in run(batch, "units.txt", *args, "-r")
    resumed = (root / "r.bin").read_bytes()
    assert len(resumed) == len(whole) and resumed[:16 + 4800] == whole[:16 + 4800]
    other = [list(u) for u in UNITS]
    other[3][4] += 1
    (root / "other.txt").write_text(units_text(other), encoding="utf-8")
    cut()
    assert "No valid checkpoint" in run(batch, "other.txt", *args, "-r")
    cut()
    assert "No valid checkpoint" in run(batch, "units.txt", *args, "-r", "-e")

    # Elo doesn't depend on the order of the file, and more wins never rate lower here.
    data = (root / "e.bin").read_bytes()
    recs = [data[i:i + 24] for i in range(16, len(data), 24)]
    (root / "back.bin").write_bytes(data[:16] + b"".join(reversed(recs)))

    def elo(results):
        run(analyze, "elo-iter", results, "units.txt", "elo.csv", "all")
        with open(root / "elo.csv", newline="", encoding="utf-8") as f:
            return {r["name"]: float(r["elo"]) for r in csv.DictReader(f)}

    fwd, back = elo("e.bin"), elo("back.bin")
    assert len(fwd) == n and all(abs(fwd[u] - back[u]) < 0.2 for u in fwd), (fwd, back)
    score = {f"Unit{u}": v[1] / v[0] for u, v in expected.items()}
    order = sorted(score, key=score.get)
    assert all(fwd[a] <= fwd[b] + 25 for a, b in zip(order, order[1:])), (score, fwd)

    # Games won in one pairing count past 255.
    run(batch, "units.txt", "-q", "-t", "2", "-n", "400", "-b", "20000", "-o", "many.bin")
    text = run(analyze, "matchup", "many.bin", "0", "1")
    won = [int(v.strip(",")) for v in text.split("Games won - A:")[1].replace("B:", "").split()]
    data = (root / "many.bin").read_bytes()
    counted = [0, 0]
    for i in range(16, len(data), 8):
        a, packed = struct.unpack_from("<II", data, i)
        if (a, packed & 0xFFFFF) == (0, 1):
            counted[0] += packed >> 22 & 3
            counted[1] += packed >> 24 & 3
    assert max(counted) > 255 and won == counted, (counted, text)
print("Result file checks passed")

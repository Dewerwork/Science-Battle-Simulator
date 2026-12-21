"""Checks docs/reduce_loadouts_by_bucket.py merges only loadouts the simulator plays alike.

Usage: check_loadout_reducer.py   (no arguments, no network)
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
script = root / "docs" / "reduce_loadouts_by_bucket.py"

A = "[FID:0000000A]"
B = "[FID:0000000B]"
factions = {"factions": [
    {"name": "GF - Alpha", "faction_id": "0000000A", "units": [
        # Same play, different names, order and points: one bucket, cheapest kept.
        f"Squad [UID:00000001] {A} [5] Q4+ D4+ | 110pts | Fearless, Tough(1)",
        '5x 24" Rifle (A1, AP(1)), 5x Hand Weapon (A1)', "",
        f"Squad [UID:00000002] {A} [5] Q4+ D4+ | 100pts | Tough(1), Fearless, Transport(6)",
        '5x Hand Weapon (A1), 5x 24" Gun (AP(1), A1)', "",
        # 9" vs 12": the old range buckets merged these.
        f"Squad [UID:00000003] {A} [5] Q4+ D4+ | 100pts | Fearless, Tough(1)",
        '5x 9" Pistol (A1, AP(1)), 5x Hand Weapon (A1)', "",
        f"Squad [UID:00000004] {A} [5] Q4+ D4+ | 100pts | Fearless, Tough(1)",
        '5x 12" Pistol (A1, AP(1)), 5x Hand Weapon (A1)', "",
        # Flying vs Strider, Hero vs none: different in the simulator.
        f"Rider [UID:00000005] {A} [1] Q4+ D4+ | 50pts | Flying, Tough(3)", "Lance (A3)", "",
        f"Rider [UID:00000006] {A} [1] Q4+ D4+ | 50pts | Strider, Tough(3)", "Lance (A3)", "",
        f"Rider [UID:00000007] {A} [1] Q4+ D4+ | 50pts | Strider, Tough(3), Hero", "Lance (A3)", "",
        # Another unit with the same profile as Rider UID 6 keeps its own entry.
        f"Other Rider [UID:00000008] {A} [1] Q4+ D4+ | 50pts | Strider, Tough(3)", "Lance (A3)", "",
    ]},
    {"name": "GF - Beta", "faction_id": "0000000B", "units": [
        # Same as Alpha's Rider UID 6, other faction: kept apart.
        f"Rider [UID:00000009] {B} [1] Q4+ D4+ | 50pts | Strider, Tough(3)", "Lance (A3)", "",
    ]},
]}

with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / "all_factions_merged.json"
    src.write_text(json.dumps(factions), encoding="utf-8")
    subprocess.run([sys.executable, str(script), str(src)], check=True, stdout=subprocess.DEVNULL)
    out = Path(tmp) / "all_factions_merged.reduced.json"
    data = json.loads(out.read_text(encoding="utf-8"))

    names = [f["name"] for f in data["factions"]]
    assert names == ["GF - Alpha", "GF - Beta"], names
    alpha = [l for l in data["factions"][0]["units"] if "pts |" in l]
    beta = [l for l in data["factions"][1]["units"] if "pts |" in l]
    squads = [l for l in alpha if l.startswith("Squad ")]
    assert len(squads) == 3, squads          # identical pair merged, 9" and 12" apart
    assert any("| 100pts | Tough(1), Fearless, Transport(6)" in l for l in squads), squads
    riders = [l for l in alpha if l.startswith("Rider ")]
    assert len(riders) == 3, riders          # Flying, Strider, Strider + Hero
    assert any(l.startswith("Other Rider ") for l in alpha), alpha
    assert len(beta) == 1 and B in beta[0], beta
    for l in alpha + beta:
        assert "[UID:" not in l and l.count("[BKT:") == 1 and l.count("[FID:") == 1, l

    # A .txt made by reading the JSON as text is refused, not reduced.
    bad = Path(tmp) / "quoted.txt"
    bad.write_text("\n".join(json.dumps(l) + "," for l in factions["factions"][0]["units"]))
    r = subprocess.run([sys.executable, str(script), str(bad)], capture_output=True, text=True)
    assert r.returncode != 0 and "JSON-quoted" in (r.stdout + r.stderr), r

print("loadout reducer checks passed")

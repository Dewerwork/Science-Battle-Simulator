"""Checks docs/reduce_loadouts_by_bucket.py merges only loadouts the simulator plays alike.

Usage: check_loadout_reducer.py   (no arguments, no network)
"""
import json
import re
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
        f"Squad [UID:00000002] {A} [5] Q4+ D4+ | 100pts | Tough(1), Fearless",
        '5x Hand Weapon (A1), 5x 24" Gun (AP(1), A1)', "",
        # Nothing in a duel, but army games use Transport.
        f"Squad [UID:0000000A] {A} [5] Q4+ D4+ | 100pts | Tough(1), Fearless, Transport(6)",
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
    assert len(squads) == 4, squads          # identical pair merged; 9", 12" and Transport apart
    assert sum("| 100pts | Tough(1), Fearless" in l for l in squads) == 2, squads
    riders = [l for l in alpha if l.startswith("Rider ")]
    assert len(riders) == 3, riders          # Flying, Strider, Strider + Hero
    assert any(l.startswith("Other Rider ") for l in alpha), alpha
    assert len(beta) == 1 and B in beta[0], beta
    for l in alpha + beta:
        assert "[UID:" not in l and l.count("[BKT:") == 1 and l.count("[FID:") == 1, l

    # Members list: one row per original loadout, pointing at its bucket.
    members = (Path(tmp) / "all_factions_merged.reduced.json.members.tsv").read_text(encoding="utf-8").splitlines()
    assert members[0].split("\t") == ["bkt", "rep", "faction", "faction_id", "unit", "uid", "points"], members[0]
    rows = [m.split("\t") for m in members[1:]]
    assert len(rows) == 10, len(rows)
    squad_rows = [r for r in rows if r[4] == "Squad" and r[5] in ("00000001", "00000002")]
    assert squad_rows[0][0] == squad_rows[1][0] and {r[1] for r in squad_rows} == {"0", "1"}, squad_rows

    # --merge-identical: identical loadouts of other units and factions merge too.
    subprocess.run([sys.executable, str(script), str(src), "--merge-identical", "-o",
                    str(Path(tmp) / "ident.json")], check=True, stdout=subprocess.DEVNULL)
    ident = json.loads((Path(tmp) / "ident.json").read_text(encoding="utf-8"))
    heads = [l for f in ident["factions"] for l in f["units"] if "pts |" in l]
    strider = [l for l in heads if l.endswith("| Strider, Tough(3)")]
    assert len(strider) == 1, strider    # Rider 6, Other Rider 8 and Beta's Rider 9 are one
    rows = [m.split("\t") for m in (Path(tmp) / "ident.json.members.tsv").read_text(encoding="utf-8").splitlines()[1:]]
    bkt = {r[0] for r in rows if r[5] in ("00000006", "00000008", "00000009")}
    assert len(bkt) == 1, rows

    # A .txt made by reading the JSON as text is refused, not reduced.
    bad = Path(tmp) / "quoted.txt"
    bad.write_text("\n".join(json.dumps(l) + "," for l in factions["factions"][0]["units"]))
    r = subprocess.run([sys.executable, str(script), str(bad)], capture_output=True, text=True)
    assert r.returncode != 0 and "JSON-quoted" in (r.stdout + r.stderr), r

# --- Special-rules reducer with docs/special_rules_buckets.xlsx -------------------
try:
    import pandas  # noqa: F401
    import openpyxl  # noqa: F401
except ImportError:
    print("pandas/openpyxl not installed: special-rules reducer checks skipped")
else:
    sr_script = root / "docs" / "reduce_loadouts_by_special_rules_buckets.py"
    L = lambda uid, pts, rules, weapons="Claws (A2)": [  # noqa: E731
        f"Beast [UID:{uid:08X}] {A} [1] Q4+ D4+ | {pts}pts | {rules}", weapons, ""]
    lines = (L(1, 50, "Bloodborn, Tough(3)") + L(2, 55, "Primal, Tough(3)")        # same rule
             + L(3, 50, "Bloodborn, Tough(6)")                                     # other value
             + L(4, 50, "Bloodborn, Tough(3), Transport(6)")                       # no effect
             + L(5, 50, "Flying, Tough(3)") + L(6, 50, "Strider, Tough(3)")        # differ
             + L(7, 50, "Tough(3)", "Claws (A2, Blast(3))") + L(8, 50, "Tough(3)", "Claws (A2, Blast(6))"))
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "all_factions_merged.json"
        src.write_text(json.dumps({"factions": [{"name": "GF - Alpha", "units": lines}]}), encoding="utf-8")
        subprocess.run([sys.executable, str(sr_script), str(src)], check=True, stdout=subprocess.DEVNULL)
        out = json.loads((Path(tmp) / "all_factions_merged.bucket_reduced.json").read_text(encoding="utf-8"))
        assert [f["name"] for f in out["factions"]] == ["GF - Alpha"], out
        heads = [l for l in out["factions"][0]["units"] if "pts |" in l]
        # 1, 2 and 4 merge (Primal = Bloodborn, Transport does nothing); the rest stay apart.
        assert len(heads) == 6, heads
        assert any("| 50pts | Bloodborn, Tough(3)" in l for l in heads), heads
        weapons = [l for l in out["factions"][0]["units"] if l.startswith("Claws")]
        assert "Claws (A2, Blast(3))" in weapons and "Claws (A2, Blast(6))" in weapons, weapons

        # The validator accepts the reducer's file, and sees a loadout or a price that isn't in the source.
        subprocess.run([sys.executable, str(script), str(src)], check=True, stdout=subprocess.DEVNULL)
        sys.path.insert(0, str(root / "scripts"))
        import validate_merged_loadouts as validator
        source = validator.parse_lines_to_entries(lines)
        kept = json.loads((Path(tmp) / "all_factions_merged.reduced.json").read_text(encoding="utf-8"))["factions"][0]["units"]

        def accepted(units):
            entries = validator.parse_lines_to_entries(units)
            return validator.validate_completeness(source, entries).passed, validator.validate_orphans(source, entries).passed
        assert accepted(kept) == (True, True)
        assert accepted(kept + L(9, 50, "Tough(3)", "Claws (A99)")) == (True, False)
        assert accepted(kept + L(1, 5, "Bloodborn, Tough(3)")) == (True, False)
        assert accepted([l.replace("| 50pts |", "| 5pts |") for l in kept]) == (True, False)

        # Bucket tags stay unique when the 8-hex hash collides (millions of buckets).
        import importlib.util
        spec = importlib.util.spec_from_file_location("sr_reducer", sr_script)
        sr = importlib.util.module_from_spec(spec)
        sys.modules["sr_reducer"] = sr
        spec.loader.exec_module(sr)
        sr.UnitLoadout.bucket_hash = lambda self, mapper=None: "DEADBEEF"
        coll = Path(tmp) / "collide.json"
        argv, sys.argv = sys.argv, [str(sr_script), str(src), "-o", str(coll)]
        try:
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                sr.main()
        finally:
            sys.argv = argv
        tags = [re.search(r"\[BKT:([0-9A-F]+)\]", l).group(1)
                for f in json.loads(coll.read_text(encoding="utf-8"))["factions"]
                for l in f["units"] if "pts |" in l]
        assert len(tags) == 6 and len(set(tags)) == 6, tags

print("loadout reducer checks passed")

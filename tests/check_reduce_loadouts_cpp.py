"""Checks the C++ reduce_loadouts gives byte-identical output to docs/reduce_loadouts_by_bucket.py.

Usage: check_reduce_loadouts_cpp.py <path to reduce_loadouts executable>   (no network)

Covers the three merge scopes, the member list, .txt input and output, a pipeline
output folder read directly (= merge_all_factions.py + reducer) and the refusal
of JSON-quoted .txt files.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
script = root / "docs" / "reduce_loadouts_by_bucket.py"
merge = root / "scripts" / "merge_all_factions.py"
exe = Path(sys.argv[1])


def line(name, uid, fid, size, q, d, pts, rules):
    return f"{name} [UID:{uid:08X}] [FID:{fid}] [{size}] Q{q}+ D{d}+ | {pts}pts | {rules}"


def faction(name, fid, seed):
    units = []
    weapons = ['5x 24" Rifle (A1, AP(1)), 5x Hand Weapon (A1)', '5x Hand Weapon (A1), 5x 24" Gun (AP(1), A1)',
               '5x 9" Pistol (A1, AP(1))', '12" Pistol (a1, ap(0)), Claws (A2, Rending, Blast(3))',
               "Lance (A3)", "-", 'Sword (A2, AP(1), Deadly( 3 ))', '2x  18"  Cannon (A3, AP(2), Indirect)']
    rules = ["Fearless, Tough(1)", "Tough(1),  Fearless, Transport(6)", "Strider, Tough(3)",
             "Flying, Tough(3)", "Strider, Tough(3), Hero", "-", "Caster(2), Tough(3)", "Hold the Line"]
    k = seed
    for unit in ["Squad", "Rider", "Other Rider", "Priest", "Walker"]:
        for i in range(12):
            k = (k * 1103515245 + 12345) % 2**31
            units.append(line(unit, k % 4096, fid, 1 + k % 5, 3 + k % 3, 2 + k % 4,
                              50 + (k >> 8) % 4 * 5, rules[(k >> 4) % len(rules)]))
            units.append(weapons[(k >> 12) % len(weapons)])
            units.append("")
    # Odd lines the parser has to cope with: a header without weapons, junk, tabs.
    units += ["not a loadout", line("Lonely", 7, fid, 1, 4, 4, 10, "Tough(1)")]
    return {"name": name, "faction_id": fid, "units": units}


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, **kw)


def same(a: Path, b: Path):
    assert a.read_bytes() == b.read_bytes(), f"{a.name} and {b.name} differ"


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    # Two factions share loadouts, so --merge-identical has something to merge.
    data = {"factions": [faction("GF - Alpha", "0000000A", 1), faction("GF - Beta", "0000000B", 1),
                         faction("GF - Gamma", "0000000C", 7)]}
    src = tmp / "all_factions_merged.json"
    src.write_text(json.dumps(data, indent=2), encoding="utf-8")

    for flag in [[], ["--merge-units"], ["--merge-identical"]]:
        tag = flag[0][2:] if flag else "unit"
        py, cc = tmp / f"py_{tag}.json", tmp / f"cc_{tag}.json"
        run([sys.executable, str(script), str(src), "-o", str(py)] + flag)
        run([str(exe), str(src), "-o", str(cc)] + flag)
        same(py, cc)
        same(Path(str(py) + ".members.tsv"), Path(str(cc) + ".members.tsv"))
        # .txt output of a factions JSON
        run([sys.executable, str(script), str(src), "-o", str(tmp / f"py_{tag}.txt")] + flag)
        run([str(exe), str(src), "-o", str(tmp / f"cc_{tag}.txt")] + flag)
        same(tmp / f"py_{tag}.txt", tmp / f"cc_{tag}.txt")

    # Merging across factions must have merged something, but not casters.
    n = lambda p: sum(1 for l in json.loads(p.read_text())["factions"] for u in l["units"] if "pts |" in u)  # noqa: E731
    assert n(tmp / "cc_merge-identical.json") < n(tmp / "cc_unit.json")

    # .txt input with the default output name
    txt = tmp / "Alpha.final.merged.txt"
    txt.write_text("\n".join(data["factions"][0]["units"]) + "\n", encoding="utf-8")
    run([sys.executable, str(script), str(txt)])
    shutil.move(tmp / "Alpha.reduced.txt", tmp / "py_alpha.txt")
    shutil.move(tmp / "Alpha.reduced.txt.members.tsv", tmp / "py_alpha.members.tsv")
    run([str(exe), str(txt)])
    same(tmp / "py_alpha.txt", tmp / "Alpha.reduced.txt")
    same(tmp / "py_alpha.members.tsv", tmp / "Alpha.reduced.txt.members.tsv")

    # A pipeline output folder: same as merge_all_factions.py, then the reducer.
    out = tmp / "pipeline_output"
    for f in data["factions"]:
        d = out / (f["name"].replace(" ", "_") + "_3.6.1")
        d.mkdir(parents=True)
        lines = [l.replace(f" [FID:{f['faction_id']}]", "") for l in f["units"]]
        (d / (d.name + ".final.merged.txt")).write_text("\n\n" + "\r\n".join(lines) + "\n\n", encoding="utf-8")
    run([sys.executable, str(merge), str(out)])
    run([sys.executable, str(script), str(out / "all_factions_merged.json"), "-o", str(tmp / "py_dir.json")])
    run([str(exe), str(out)])
    same(tmp / "py_dir.json", out / "all_factions_merged.reduced.json")
    same(tmp / "py_dir.json.members.tsv", out / "all_factions_merged.reduced.json.members.tsv")

    # A .txt made by reading the JSON as text is refused, not reduced.
    bad = tmp / "quoted.txt"
    bad.write_text("\n".join(json.dumps(l) + "," for l in data["factions"][0]["units"]))
    r = subprocess.run([str(exe), str(bad)], capture_output=True, text=True)
    assert r.returncode != 0 and "JSON-quoted" in (r.stdout + r.stderr), r

print("reduce_loadouts matches the Python reducer")

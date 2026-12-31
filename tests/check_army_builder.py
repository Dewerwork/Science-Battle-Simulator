"""End-to-end check of the army list builder: rebuild its data for the pinned sample
books, then check every list against OPR's limits and the legal loadouts.

    python check_army_builder.py <opr_pipeline> <reduce_loadouts> <army_battles>
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

SKIP = 77
ROOT = Path(__file__).resolve().parents[1]
HEAD = re.compile(r"^(.*?) \[(\d+)\] (Q\d\+ D\d\+) \| (\d+)pts \| (.*)$")

try:
    import numpy  # noqa: F401
except ImportError:
    print("numpy is not installed")
    sys.exit(SKIP)
if not shutil.which("node"):
    print("Node.js is not installed")
    sys.exit(SKIP)
sys.path.insert(0, str(ROOT / "scripts"))
import build_army_data as bad  # noqa: E402
import import_army_forge as af  # noqa: E402


def run(*cmd):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, f"{cmd}\n{p.stdout}\n{p.stderr}"
    return p.stdout


def check(army, legal):
    points, where = army["points"], (army["faction"], army["points"], army["lean"])
    units = []
    for head, weapons in army["units"]:
        m = HEAD.match(head)
        name, models, cost, rules = m[1], int(m[2]), int(m[4]), m[5]
        # A combined unit is two of the same legal squad.
        half = f"{name} [{models // 2}] {m[3]} | {cost // 2}pts | "
        combined = (head, weapons) not in legal
        assert not combined or any(
            h.startswith(half) and bad.doubled_rules(h[len(half):]) == rules and bad.doubled(w) == weapons and models > 2
            for h, w in legal), (where, head)
        toughness = re.search(r"(?:^|, )Tough\((\d+)\)", rules)
        units.append((name, models, cost, int(toughness[1]) if toughness else 1, "Hero" in rules, "Unique" in rules))
    host = army["host"]
    joined = [h for h in host if h >= 0]
    copies = Counter(u[0] for u in units)
    assert sum(u[2] for u in units) <= points, (where, "points")
    assert sum(u[1] * u[3] for u in units) <= points // 20, (where, "models and Tough")
    assert sum(u[4] for u in units) <= points // 500, (where, "heroes")
    assert max(copies.values()) <= 1 + points // 1000, (where, "copies")
    assert all(copies[u[0]] == 1 for u in units if u[5]), (where, "unique units")
    assert len(units) - len(joined) <= points // 200, (where, "units")
    assert len(joined) == len(set(joined)), (where, "two Heroes in one unit")
    for i, h in enumerate(host):
        cost = units[i][2] + sum(units[j][2] for j, x in enumerate(host) if x == i)
        assert cost <= points * 0.35, (where, "unit over 35%")
        if h >= 0:
            assert units[i][4] and units[i][3] <= 6 and not units[h][4] and units[h][1] > 1, (where, "can't join")
    heads = [h for h, _ in army["units"]]
    assert all(m in heads for m in army["must"]), (where, "must include")
    assert not {u[0] for u in units} & set(army["leaveOut"]), (where, "left out")


def main():
    pipeline, reducer, battles = (Path(a).resolve() for a in sys.argv[1:4])
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "books").mkdir()
        for sample in sorted((ROOT / "tests/data/army_forge").glob("*_sample.json")):
            book = af.convert_book(json.loads(sample.read_text(encoding="utf-8")))
            (tmp / "books" / af.output_filename(book)).write_text(json.dumps(book), encoding="utf-8")
        run(pipeline, tmp / "books", "-o", tmp / "loadouts", "-q")
        run(reducer, tmp / "loadouts", "-o", tmp / "reduced.json")
        run(sys.executable, ROOT / "scripts/build_army_data.py", tmp / "reduced.json", "-o", tmp / "data", "--work", tmp / "work",
            "--bin", battles.parent, "--armies", "40")
        legal = {faction: set(loadouts) for faction, loadouts in bad.read_books(tmp / "reduced.json").items()}
        lists = json.loads(run("node", ROOT / "tests/check_lists.js", tmp / "data"))
        assert len(lists) == 12 * len(legal), len(lists)
        for army in lists:
            check(army, legal[army["faction"]])

        # The same army on both sides wins as often from either side, and every game is counted.
        armies = (tmp / "work/random2000.armies").read_text().splitlines()
        (tmp / "a").write_text(armies[0] + "\n" + armies[0] + "\n")
        (tmp / "p").write_text("0 1 4000\n")
        run(battles, tmp / "work/units.txt", tmp / "a", tmp / "p", tmp / "o", "3")
        _, _, games, a, b, draws, *_ = map(float, (tmp / "o").read_text().split())
        assert a + b + draws == games and abs(a - b) < 4 * (a + b) ** 0.5, (a, b, draws)

        # army_games.py: lists as the page copies them, all against all
        text = ""
        for army in [a for a in lists if not a["must"]][:3]:
            text += f"== {army['faction']}, {army['points']} points\n"
            for i, (head, weapons) in enumerate(army["units"]):
                if army["host"][i] < 0:
                    text += f"{head}\n{weapons}\n"
                    text += "".join(f"+ {h}\n{w}\n" for (h, w), host in zip(army["units"], army["host"]) if host == i)
        (tmp / "lists.txt").write_text(text, encoding="utf-8")
        run(sys.executable, ROOT / "scripts/army_games.py", tmp / "lists.txt", "-o", tmp / "games", "-n", "20", "--bin", battles.parent)
        rows = (tmp / "games_lists.csv").read_text(encoding="utf-8").splitlines()
        assert len(rows) == 4 and len((tmp / "games_matchups.csv").read_text(encoding="utf-8").splitlines()) == 4, rows
        wins = [float(r.split(",")[-6]) for r in rows[1:]]
        assert abs(sum(wins) - 150) < 0.2 and wins == sorted(wins, reverse=True), wins   # three lists share the wins

    # The data that ships with the page
    data = ROOT / "web/army-builder/data"
    # The public copy of the repository leaves it out: it holds One Page Rules' unit profiles.
    index = json.loads((data / "index.json").read_text(encoding="utf-8")) if (data / "index.json").exists() else []
    for faction, file in index:
        d = json.loads((data / f"{file}.json").read_text(encoding="utf-8"))
        assert d["faction"] == faction and d["units"] and len(d["units"][0]) == 14
        for s in d["sizes"].values():
            assert all(len(s[k]) == len(d["units"]) for k in ("win", "surv", "kill"))
    print(len(lists), "lists are legal;", len(index), "factions ship with the page")


if __name__ == "__main__":
    main()

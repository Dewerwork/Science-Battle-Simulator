#!/usr/bin/env python3
"""Play full games between army lists and report how each list did.

    python scripts/army_games.py my_lists.txt -o games

The lists file holds one or more lists as the army builder page copies them:

    == Battle Brothers, 1990 points
    Pathfinders [10] Q4+ D4+ | 210pts | Battleborn, Fearless, Strider
    10x hand weapon (A1), 10x 18" heavy rifle (A1, AP(1))
    + Master Brother [1] Q3+ D3+ | 100pts | Battleborn, Fearless, Hero, Tough(3)
    hand weapon (A1), 18" burst heavy rifle (A3, AP(1))

Two lines per unit. "+" in front of a Hero joins it to the unit above. Add a name after
the points ("== Battle Brothers, 1990 points, gunline") to tell lists of one faction apart.

Every list plays every other list. Writes <output>_lists.csv (one row per list: winning,
damaging, surviving) and <output>_matchups.csv (one row per pair). Needs the built
program army_battles (--bin).
"""
import argparse
import csv
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POINTS = re.compile(r"\| (\d+)pts \|")


def read_lists(paths):
    lists = []
    for path in paths:
        unit = None
        for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            if line.startswith("=="):
                name = line.strip("= ")
                lists.append(dict(name=name, faction=name.split(",")[0].strip(), units=[]))
                unit = None
            elif not lists:
                sys.exit(f'{path}, line {number}: a list starts with a line like "== Battle Brothers, 2000 points"')
            elif unit is None:
                joined = line.startswith("+")
                head = line.lstrip("+ ")
                if not POINTS.search(head):
                    sys.exit(f"{path}, line {number}: expected a unit line with its points, got: {line}")
                unit = dict(head=head, joined=joined, points=int(POINTS.search(head)[1]))
                if joined and not any(not u["joined"] for u in lists[-1]["units"]):
                    sys.exit(f'{path}, line {number}: "+" joins a Hero to the unit above, and there is none')
            else:
                lists[-1]["units"].append(unit | dict(weapons=line))
                unit = None
        if unit:
            sys.exit(f"{path}: the last unit has no weapons line")
    names = [l["name"] for l in lists]
    for l in lists:                                  # the same list twice is fine, but must be told apart
        if names.count(l["name"]) > 1:
            l["name"] += f" #{sum(1 for o in lists[:lists.index(l) + 1] if o['name'].split(' #')[0] == l['name'].split(' #')[0])}"
    return lists


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lists", nargs="+", help="text files with army lists")
    ap.add_argument("-o", "--output", default="army_games", help="prefix of the two result files")
    ap.add_argument("-n", "--games", type=int, default=200, help="games per pair of lists (default 200)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--bin", type=Path, default=ROOT / "build", help="build folder with army_battles")
    args = ap.parse_args()

    lists = read_lists(args.lists)
    if len(lists) < 2:
        sys.exit("Need at least two lists to play a game.")
    exe = next((d / n for d in (args.bin, args.bin / "Release") for n in ("army_battles", "army_battles.exe") if (d / n).exists()), None)
    if not exe:
        sys.exit(f"army_battles was not found in {args.bin}. Build the project, or point --bin at its folder.")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        loadouts, armies = [], []
        for l in lists:
            words, host = [], -1
            for u in l["units"]:
                loadouts.append(f"{l['faction']}\x1f{u['head']}\n{u['weapons']}\n")
                if not u["joined"]:
                    host = len(words)
                words.append(f"{len(loadouts) - 1}>{host}" if u["joined"] else str(len(loadouts) - 1))
            armies.append(" ".join(words))
        pairs = [(a, b) for a in range(len(lists)) for b in range(a + 1, len(lists))]
        (tmp / "units.txt").write_text("\n".join(loadouts), encoding="utf-8")
        (tmp / "armies.txt").write_text("\n".join(armies) + "\n")
        (tmp / "pairs.txt").write_text("".join(f"{a} {b} {args.games}\n" for a, b in pairs))
        done = subprocess.run([exe, tmp / "units.txt", tmp / "armies.txt", tmp / "pairs.txt", tmp / "out.tsv", str(args.seed)],
                              capture_output=True, text=True)
        if done.returncode:
            sys.exit(done.stderr.strip() or "army_battles failed")
        rows = [[float(x) for x in line.split()] for line in (tmp / "out.tsv").read_text().splitlines()]

    points = [sum(u["points"] for u in l["units"]) for l in lists]
    total = [dict(games=0, wins=0, draws=0, held=0, enemy_held=0, destroyed=0, lost=0, enemy_points=0) for _ in lists]
    matchups = []
    for a, b, games, wins_a, wins_b, draws, held_a, held_b, lost_a, lost_b in rows:
        a, b = int(a), int(b)
        for me, foe, wins, held, enemy_held, lost, destroyed in ((a, b, wins_a, held_a, held_b, lost_a, lost_b),
                                                                 (b, a, wins_b, held_b, held_a, lost_b, lost_a)):
            t = total[me]
            t["games"] += games
            t["wins"] += wins
            t["draws"] += draws
            t["held"] += held * games
            t["enemy_held"] += enemy_held * games
            t["destroyed"] += destroyed * games
            t["lost"] += lost * games
            t["enemy_points"] += points[foe] * games
        matchups.append([lists[a]["name"], lists[b]["name"], int(games), f"{100 * wins_a / games:.1f}", f"{100 * wins_b / games:.1f}",
                         f"{100 * draws / games:.1f}", f"{held_a:.2f}", f"{held_b:.2f}",
                         f"{100 * lost_b / points[b]:.1f}", f"{100 * lost_a / points[a]:.1f}"])

    report = []
    for l, p, t in zip(lists, points, total):
        g = t["games"]
        report.append([l["name"], p, int(g), f"{100 * (t['wins'] + t['draws'] / 2) / g:.1f}", f"{100 * t['draws'] / g:.1f}",
                       f"{t['held'] / g:.2f}", f"{t['enemy_held'] / g:.2f}", f"{100 * t['destroyed'] / t['enemy_points']:.1f}",
                       f"{100 * (1 - t['lost'] / (p * g)):.1f}"])
    report.sort(key=lambda r: -float(r[3]))
    head = ["list", "points", "games", "winning: win % (draws count half)", "draw %", "objectives held", "objectives the enemy held",
            "damaging: % of the enemy army destroyed", "surviving: % of the army left"]
    with open(f"{args.output}_lists.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([head] + report)
    with open(f"{args.output}_matchups.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["list a", "list b", "games", "a wins %", "b wins %", "draw %", "objectives a", "objectives b",
                                  "a destroys % of b", "b destroys % of a"]] + matchups)

    width = max(len(r[0]) for r in report)
    print(f"{'List':{width}}  Win %  Objectives  Enemy destroyed %  Army left %")
    for r in report:
        print(f"{r[0]:{width}}  {r[3]:>5}  {r[5]:>10}  {r[7]:>17}  {r[8]:>11}")
    print(f"\nWrote {args.output}_lists.csv and {args.output}_matchups.csv ({args.games} games per pair)")


if __name__ == "__main__":
    main()

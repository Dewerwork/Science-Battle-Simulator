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

Every list plays every other list by the full rules (docs/FULL_GAME.md). Writes
<output>_lists.csv (one row per list: winning, damaging, surviving), <output>_units.csv (what
each unit did in its list), <output>_matchups.csv (one row per pair) and <output>_replay.txt
(the first game, move by move). Needs the built program army_battles (--bin).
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


def find_program(folder):
    # A build made in the repository itself ("cmake -B .") puts the programs there.
    folders = [folder] + ([ROOT] if folder == ROOT / "build" else [])
    exe = next((d / n for f in folders for d in (f, f / "Release") for n in ("army_battles", "army_battles.exe") if (d / n).exists()), None)
    if not exe:
        sys.exit(f"army_battles was not found in {' or '.join(map(str, folders))}. Build the project, or point --bin at its folder.")
    return exe


# Started from the app (pythonw), a program would open a console window of its own on Windows.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
threads = None              # cores to use, None for all: set by core_count()


def core_count(text):
    """The type of the scripts' -t option. play() uses the number from then on."""
    global threads
    if not text.isdecimal() or not 1 <= int(text) <= 9999:
        raise argparse.ArgumentTypeError("must be a whole number from 1 to 9999")
    threads = int(text)
    return threads


def play(exe, lists, pairs, games, seed=1, replay=None, options=()):
    """Plays `games` games for every pair of list numbers. Returns army_battles' rows as numbers:
    one per pair, and one per unit (see src/army_battles.cpp). `options`: more for the program."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        known, loadouts, armies = {}, [], []
        for l in lists:
            words, host = [], -1
            for u in l["units"]:
                text = f"{l['faction']}\x1f{u['head']}\n{u['weapons']}\n"
                if text not in known:
                    known[text] = len(loadouts)
                    loadouts.append(text)
                if not u["joined"]:
                    host = len(words)
                words.append(f"{known[text]}>{host}" if u["joined"] else str(known[text]))
            armies.append(" ".join(words))
        (tmp / "units.txt").write_text("\n".join(loadouts), encoding="utf-8")
        (tmp / "armies.txt").write_text("\n".join(armies) + "\n")
        (tmp / "pairs.txt").write_text("".join(f"{a} {b} {games}\n" for a, b in pairs))
        done = subprocess.run([exe, tmp / "units.txt", tmp / "armies.txt", tmp / "pairs.txt", tmp / "out.tsv", str(seed),
                               "--units", tmp / "each.tsv"] + (["--trace", tmp / "replay.txt"] if replay else [])
                              + (["--threads", str(threads)] if threads else []) + list(options),
                              capture_output=True, text=True, creationflags=NO_WINDOW)
        if done.returncode:
            sys.exit(done.stderr.strip() or "army_battles failed")
        if replay:
            a, b = pairs[0]
            Path(replay).write_text(f"A: {lists[a]['name']}\nB: {lists[b]['name']}\n" + (tmp / "replay.txt").read_text(encoding="utf-8"),
                                    encoding="utf-8")
        return [[[float(x) for x in line.split()] for line in (tmp / name).read_text().splitlines()] for name in ("out.tsv", "each.tsv")]


def cost(army):
    return sum(u["points"] for u in army["units"])


def totals(lists, rows):
    """Per list: games, win % (draws count half), draw %, objectives held and lost to the enemy,
    % of the enemy armies destroyed, % of its own army left."""
    points = [cost(l) for l in lists]
    total = [[0.0] * 7 for _ in lists]
    for a, b, games, wins_a, wins_b, draws, held_a, held_b, lost_a, lost_b in rows:
        a, b = int(a), int(b)
        for me, foe, wins, held, enemy_held, lost, destroyed in ((a, b, wins_a, held_a, held_b, lost_a, lost_b),
                                                                 (b, a, wins_b, held_b, held_a, lost_b, lost_a)):
            for k, x in enumerate((games, wins + draws / 2, draws, held * games, enemy_held * games,
                                   destroyed * games / points[foe], lost * games / points[me])):
                total[me][k] += x
    return [dict(games=int(g), win=100 * w / g, draw=100 * d / g, held=h / g, enemy_held=e / g, destroyed=100 * k / g,
                 left=100 * (1 - l / g)) if g else None for g, w, d, h, e, k, l in total]


def write_csv(path, head, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([head] + rows)


def write_reports(output, lists, rows, each, extra=()):
    """The three tables. `extra`: names of more keys in the lists to show. Returns the lists' rows, best first."""
    result = totals(lists, rows)
    report = []
    for l, t in zip(lists, result):
        if t:
            report.append([l["name"], cost(l), t["games"], f"{t['win']:.1f}", f"{t['draw']:.1f}", f"{t['held']:.2f}", f"{t['enemy_held']:.2f}",
                           f"{t['destroyed']:.1f}", f"{t['left']:.1f}"] + [l.get(k, "") for k in extra])
    report.sort(key=lambda r: (-float(r[3]), -float(r[7]), -float(r[8])))      # winning, then damaging, then surviving
    write_csv(f"{output}_lists.csv", ["list", "points", "games", "winning: win % (draws count half)", "draw %", "objectives held",
                                      "objectives the enemy held", "damaging: % of the enemy army destroyed", "surviving: % of the army left",
                                      *extra], report)
    points = [cost(l) for l in lists]
    write_csv(f"{output}_matchups.csv", ["list a", "list b", "games", "a wins %", "b wins %", "draw %", "objectives a", "objectives b",
                                         "a destroys % of b", "b destroys % of a"],
              [[lists[int(a)]["name"], lists[int(b)]["name"], int(n), f"{100 * wa / n:.1f}", f"{100 * wb / n:.1f}", f"{100 * d / n:.1f}",
                f"{ha:.2f}", f"{hb:.2f}", f"{100 * lb / points[int(b)]:.1f}", f"{100 * la / points[int(a)]:.1f}"]
               for a, b, n, wa, wb, d, ha, hb, la, lb in rows])
    units = []
    for army, entry, hero, games, wins, destroyed, left, held in each:
        l = lists[int(army)]
        u, h = l["units"][int(entry)], l["units"][int(hero)] if hero >= 0 else None
        spent = u["points"] + (h["points"] if h else 0)
        units.append([l["name"], u["head"].split(" |")[0], h["head"].split(" |")[0] if h else "", spent, int(games), f"{destroyed:.0f}",
                      f"{100 * left:.1f}", f"{held:.2f}", f"{destroyed / spent:.2f}", u["head"], u["weapons"], h["head"] if h else "",
                      h["weapons"] if h else ""])
    write_csv(f"{output}_units.csv", ["list", "unit", "joined Hero", "points", "games", "damaging: enemy points destroyed",
                                      "surviving: % left at the end", "scoring: rounds holding an objective (of 4)",
                                      "enemy points destroyed per point", "loadout", "weapons", "Hero loadout", "Hero weapons"], units)
    return report


def print_reports(report, most=30):
    width = max(len(r[0]) for r in report)
    print(f"{'List':{width}}  Win %  Objectives  Enemy destroyed %  Army left %")
    for r in report[:most]:
        print(f"{r[0]:{width}}  {r[3]:>5}  {r[5]:>10}  {r[7]:>17}  {r[8]:>11}")
    if len(report) > most:
        print(f"... and {len(report) - most} more")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lists", nargs="+", help="text files with army lists")
    ap.add_argument("-o", "--output", default="army_games", help="prefix of the result files")
    ap.add_argument("-n", "--games", type=int, default=200, help="games per pair of lists (default 200)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--bin", type=Path, default=ROOT / "build", help="build folder with army_battles")
    ap.add_argument("-t", "--threads", type=core_count, help="how many cores to use (default all); the results are the same")
    args = ap.parse_args()

    lists = read_lists(args.lists)
    if len(lists) < 2:
        sys.exit("Need at least two lists to play a game.")
    pairs = [(a, b) for a in range(len(lists)) for b in range(a + 1, len(lists))]
    rows, each = play(find_program(args.bin), lists, pairs, args.games, args.seed, f"{args.output}_replay.txt")
    print_reports(write_reports(args.output, lists, rows, each))
    print(f"\nWrote {args.output}_lists.csv, _units.csv, _matchups.csv and _replay.txt ({args.games} games per pair)")


if __name__ == "__main__":
    main()

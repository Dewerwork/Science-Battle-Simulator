#!/usr/bin/env python3
"""Check with a great many games whether an army list is really as good as it looks.

    python scripts/validate_list.py search_lists.txt -n 1000000
    python scripts/validate_list.py my_list.txt --against search_lists.txt -o mine

The list under test is the first one of the first file (or --name). Its rival is the first list
of --against, the best list so far. A quarter of the games are between these two. In the rest
both play every other list of --against, so that you see which of the two does better against
the same opponents. Without --against, the other lists of the first file are the opponents, and
the rival is the first of them from another faction.

-n is how many games to play now. With the same -o they are added to those already played, and
a stopped run keeps its games. --fresh starts over. Writes <output>_matchups.csv (one row per
opponent) and <output>_progress.json. Needs the built program army_battles (--bin).

More games only take out the luck of the dice. They can't show how the list does against armies
that are not in the files, or against people, who play differently from the simulator's AI.
"""
import argparse
import hashlib
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import army_games as ag

VERSION = 1
PASS = 20_000           # about this many games between two saves
CHUNK = 20              # games per line for the program, which shares out lines among the cores


def same(a, b):
    return a["faction"] == b["faction"] and a["units"] == b["units"]


def choose(files, name, against):
    """The list under test, its rival, and the other opponents."""
    lists = ag.read_lists(files)
    if not lists:
        sys.exit("There is no army list in the first file.")
    if name:
        found = [l for l in lists if l["name"] == name] or [l for l in lists if name.lower() in l["name"].lower()]
        if len(found) != 1:
            sys.exit(f'{len(found) or "No"} lists are called "{name}". The names are:\n  ' + "\n  ".join(l["name"] for l in found or lists))
        tested = found[0]
    else:
        tested = lists[0]
    others = []
    for l in ag.read_lists(against) if against else lists:
        if not any(same(l, o) for o in [tested] + others):
            others.append(l)
    if not others:
        sys.exit("There is no other list to play against. Add a file with opponents (--against).")
    # Within one file the next lists are often near copies of the first: take another faction's best
    rival = others[0] if against else next((l for l in others if l["faction"] != tested["faction"]), others[0])
    return tested, rival, [l for l in others if l is not rival]


def plan(others):
    """Match-ups of one pass: {(side, opponent): games}. Lists: 0 tested, 1 rival, 2... the others."""
    if not others:
        return {(0, 1): PASS}
    each = max(1, round(PASS * 0.75 / (2 * len(others)) / CHUNK)) * CHUNK
    duel = max(1, round(each * 2 * len(others) / 3 / CHUNK)) * CHUNK
    return {(0, 1): duel} | {(side, k + 2): each for k in range(len(others)) for side in (0, 1)}


def percent(row):
    """Win % (a draw counts half) and its 95% margin from the dice."""
    n, wins, losses, draws = row[:4]
    p = (wins + draws / 2) / n
    return 100 * p, 196 * math.sqrt(max((wins + draws / 4) / n - p * p, 0.25 / n) / n)


def field(rows, others):
    """Both lists against the others, every faction counting the same: (tested, rival, lead, its
    margin if other factions had been the opponents)."""
    by = defaultdict(list)
    for k, l in enumerate(others):
        by[l["faction"]].append((percent(rows[0, k + 2])[0], percent(rows[1, k + 2])[0]))
    means = [[sum(x) / len(some) for x in zip(*some)] for some in by.values()]
    leads, rnd = [a - b for a, b in means], random.Random(1)
    draws = sorted(sum(rnd.choices(leads, k=len(leads))) / len(leads) for _ in range(4000))
    mine, its = (sum(x) / len(means) for x in zip(*means))
    return mine, its, mine - its, (draws[3899] - draws[100]) / 2 if len(means) > 4 else math.nan


def report(output, tested, rival, others, rows):
    """Prints the findings and writes the table."""
    p, margin = percent(rows[0, 1])
    print(f"\nTested: {tested['name']}\nRival:  {rival['name']}\n")
    who = "no clear winner" if abs(p - 50) <= margin else "the tested list wins more" if p > 50 else "the rival wins more"
    print(f"Against each other: the tested list wins {p:.1f}% +-{margin:.1f} of {int(rows[0, 1][0]):,} games: {who}")
    if others:
        mine, its, lead, wide = field(rows, others)
        print(f"Against the same {len(others)} other lists, every faction counting the same: tested {mine:.1f}%, rival {its:.1f}%")
        if math.isnan(wide):
            print(f"  Lead {lead:+.1f}. Too few factions to say how much that depends on the choice of opponents")
        else:
            clear = "clear" if abs(lead) > wide else "not clear: with other opponents it could be the other way round"
            print(f"  Lead {lead:+.1f} +-{wide:.1f} ({clear})")
        bad = sorted((percent(rows[0, k + 2]) + (l["name"],) for k, l in enumerate(others)))
        losing = [b for b in bad if b[0] + b[1] < 50]
        print(f"  It clearly loses to {len(losing)} of them. Hardest opponents:")
        for w, m, name in bad[:5]:
            print(f"   {w:5.1f} +-{m:.1f}  {name}")
    table = []
    for k, l in enumerate([rival] + others, 1):
        n, wins, losses, draws, held, enemy_held, lost, destroyed = r = rows[0, k]
        w, m = percent(r)
        other = percent(rows[1, k]) if k > 1 else None
        table.append([l["name"], "rival" if k == 1 else "", int(n), f"{w:.2f}", f"{m:.2f}", f"{100 * draws / n:.1f}",
                      *([f"{other[0]:.2f}", f"{other[1]:.2f}"] if other else ["", ""]), f"{held / n:.2f}", f"{enemy_held / n:.2f}",
                      f"{100 * destroyed / n / ag.cost(l):.1f}", f"{100 * (1 - lost / n / ag.cost(tested)):.1f}"])
    table.sort(key=lambda r: (r[1] == "", float(r[3])))
    ag.write_csv(f"{output}_matchups.csv", ["opponent", "role", "games", "win % of the tested list (draws count half)", "+-", "draw %",
                                            "win % of the rival against the same", "+-", "objectives held", "objectives the enemy held",
                                            "damaging: % of the enemy army destroyed", "surviving: % of the army left"], table)
    print(f"\nWrote {output}_matchups.csv. Start it again with the same output name to add games.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lists", nargs="+", help="text file with the list to test (its first list, unless --name)")
    ap.add_argument("--name", help="the name of the list to test, or a part of it")
    ap.add_argument("--against", nargs="+", action="extend", help="text files with opponents, the best list so far first (default: the other lists of the first file)")
    ap.add_argument("-o", "--output", default="validation", help="prefix of the result files")
    ap.add_argument("-n", "--games", type=int, default=200_000, help="games to play now, in all (default 200000)")
    ap.add_argument("--fresh", action="store_true", help="throw away the games already played")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--bin", type=Path, default=ag.ROOT / "build", help="build folder with army_battles")
    ap.add_argument("-t", "--threads", type=ag.core_count, help="how many cores to use (default all); the results are the same")
    args = ap.parse_args()
    if args.games < 0:
        ap.error("--games can't be negative")

    tested, rival, others = choose(args.lists, args.name, args.against)
    lists, exe = [tested, rival] + others, ag.find_program(args.bin)
    setup = hashlib.sha256(json.dumps([VERSION, args.seed, PASS, CHUNK, lists]).encode()).hexdigest()
    saved, done, rows = Path(f"{args.output}_progress.json"), 0, {}
    if saved.exists() and not args.fresh:
        old = json.loads(saved.read_text(encoding="utf-8"))
        if old["setup"] != setup:
            sys.exit(f"{saved} holds games of other lists or another seed. Use another output name, or --fresh to start over.")
        done, rows = old["passes"], {(a, b): row for a, b, row in old["rows"]}
    todo = plan(others)
    size = sum(todo.values())
    lines = [pair for pair, games in todo.items() for _ in range(games // CHUNK)]
    passes = math.ceil(args.games / size)
    if not done and not passes:
        sys.exit("No games have been played yet: set the number of games.")
    print(f"{tested['name']} against {rival['name']}" + (f" and {len(others)} other lists" if others else ""))
    print(f"{done * size:,} games played before, {passes * size:,} to play now", flush=True)
    began = time.time()
    for n in range(1, passes + 1):
        for a, b, games, wins, losses, draws, held, enemy_held, lost, destroyed in ag.play(exe, lists, lines, CHUNK, args.seed * 1_000_000 + done)[0]:
            row = rows.setdefault((int(a), int(b)), [0] * 8)
            for k, x in enumerate((games, wins, losses, draws, held * games, enemy_held * games, lost * games, destroyed * games)):
                row[k] += x
        done += 1
        new = saved.with_suffix(".tmp")
        new.write_text(json.dumps(dict(setup=setup, passes=done, rows=[[a, b, row] for (a, b), row in rows.items()])), encoding="utf-8")
        os.replace(new, saved)
        p, margin = percent(rows[0, 1])
        left = (time.time() - began) / n * (passes - n) / 60
        print(f"{done * size:,} games: {p:.1f}% +-{margin:.1f} against the rival; about {left:.0f} minutes left", flush=True)
    report(args.output, tested, rival, others, rows)


if __name__ == "__main__":
    main()

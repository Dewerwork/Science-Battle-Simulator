#!/usr/bin/env python3
"""Play many army lists around every loadout, all equally often, without dropping any.

    python scripts/survey_armies.py finalists.tsv panel.tsv -o survey -p 2000,4000

The inputs are the .finalists.tsv tables that screen_sim writes, as for build_armies.py.

1. Lists. Every loadout gets --lists legal army lists that hold it. The rest of each list is
   drawn at random from its faction, every unit equally likely whatever its duels say: a third
   of the lists have few big units, a third some of both, a third many small ones.
2. Games. Every list meets --opponents random lists of other players (every faction equally
   likely) and plays each of them four times with the same dice, once per play style of the AI:
   winning, damaging, surviving, balanced. The opponent always plays to win. So the styles
   can be compared on the same lists, and the lists on the same style.

build_armies.py searches for strong lists and drops weak ones on the way. This doesn't: it
measures what every unit adds to an average list of its faction.

Writes <output>_factions.csv, _units.csv, _loadouts.csv, _lists.csv, and _lists.txt with the
lists for army_games.py. The state is kept in <output>_progress.pkl after every round of
opponents: a stopped run goes on, and a finished one goes on with a higher --opponents.
With several point sizes each has its own files (<output>_2000...).
"""
import argparse
import math
import pickle
import random
import sys
import time
from array import array
from collections import Counter, defaultdict
from pathlib import Path

import army_games as ag
import build_armies as ba

STYLES = ("winning", "damaging", "surviving", "balanced")      # as in play_styles(), army_ai.hpp
PAIRS = 10000               # match-ups per call of the program: it remembers every pair of units it meets


# --- Lists -------------------------------------------------------------------

def random_lists(books, lim, per_loadout, rnd):
    """Dicts: faction, army. Each loadout that fits gets `per_loadout` lists holding it."""
    lists = []
    for faction, pool in sorted(books.items()):
        builds = Counter(b["unit"] for b in pool)
        pool = [b | {"_even": -math.log(builds[b["unit"]]) / 5} for b in pool]      # fill() then draws units, not loadouts, evenly
        seen = set()
        for b in pool:
            if b["copies"] > 1 or not ba.fits_alone(b, lim):
                continue
            for i in range(per_loadout):
                best = None
                for _ in range(20):
                    army = ba.join_heroes(ba.fill([b], pool, "even", ba.SHAPES[i % len(ba.SHAPES)], lim, rnd), lim, rnd)
                    if ba.problems(army, lim) or ba.key(army) in seen:
                        continue
                    if not best or cost(army) > cost(best):
                        best = army
                    if cost(best) >= 0.97 * lim["points"]:
                        break
                if best:
                    seen.add(ba.key(best))
                    lists.append(dict(faction=faction, army=best))
    return lists


def cost(army):
    return sum(b["points"] for b, _ in army)


# --- Games -------------------------------------------------------------------

# Sums per list and style, and per loadout and style.
LIST_SUMS = ("games", "wins", "draws", "held", "destroyed", "left")      # draws count half in wins
UNIT_SUMS = ("games", "destroyed", "left", "held")


def play_round(number, state, exe, seed):
    """Every list plays one more opponent, in every style."""
    lists, texts, ids = state["lists"], state["texts"], state["ids"]
    rnd = random.Random(f"{seed} {number}")
    by_faction = defaultdict(list)
    for i, l in enumerate(lists):
        by_faction[l["faction"]].append(i)
    groups = [by_faction[f] for f in sorted(by_faction)]
    pairs = []
    for i in range(len(lists)):
        foe = i
        while foe == i:
            foe = rnd.choice(rnd.choice(groups))
        pairs.append((i, foe))
    new_lists, new_units = array("d", state["list_sums"]), array("d", state["unit_sums"])
    for start in range(0, len(pairs), PAIRS):
        part = pairs[start:start + PAIRS]
        used = sorted({i for pair in part for i in pair})
        at = {i: n for n, i in enumerate(used)}
        rows, each = ag.play(exe, [texts[i] for i in used], [(at[a], at[b]) for a, b in part], 1,
                             seed + 1000 * number + start // PAIRS, options=["--styles"])
        for a, b, _, wins, _, draws, held, _, lost, lost_b, style in rows:
            a, b = used[int(a)], used[int(b)]
            k = (a * len(STYLES) + int(style)) * len(LIST_SUMS)
            for x in (1, wins + draws / 2, draws, held, lost_b / ag.cost(texts[b]), 1 - lost / ag.cost(texts[a])):
                new_lists[k] += x
                k += 1
        for army, entry, _, games, _, destroyed, left, held, style in each:
            k = (ids[used[int(army)]][int(entry)] * len(STYLES) + int(style)) * len(UNIT_SUMS)
            for x in (games, destroyed * games, left * games, held * games):
                new_units[k] += x
                k += 1
    state |= dict(list_sums=new_lists, unit_sums=new_units, done=number)


# --- Reports -----------------------------------------------------------------

def average(values):
    """Mean, and how far off it may be (95%), from how much the lists differ."""
    n = len(values)
    mean = sum(values) / n
    return mean, 1.96 * math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1) / n) if n > 1 else float("nan")


def write_tables(output, state):
    lists, ids, sums, size = state["lists"], state["ids"], state["list_sums"], len(LIST_SUMS)

    def rate(i, style, what):
        k = (i * len(STYLES) + style) * size
        return 100 * sums[k + LIST_SUMS.index(what)] / sums[k]

    holding, by_unit, by_faction = defaultdict(list), defaultdict(list), defaultdict(list)
    for i, l in enumerate(lists):
        by_faction[l["faction"]].append(i)
        for b in set(ids[i]):
            holding[b].append(i)
        for unit in dict.fromkeys(b["unit"] for b, _ in l["army"]):
            by_unit[l["faction"], unit].append(i)

    shown = ("winning: win % (draws count half)", "damaging: % of the enemy army destroyed", "surviving: % of the army left")
    whats = ("wins", "destroyed", "left")
    base = {(f, s): [average([rate(i, s, w) for i in some])[0] for w in whats] for f, some in by_faction.items() for s in range(len(STYLES))}

    rows = []
    for faction, some in by_faction.items():
        for s, style in enumerate(STYLES):
            cells = [average([rate(i, s, w) for i in some]) for w in whats]
            rows.append([faction, style, len(some)] + [f"{x:.1f}" for c in cells for x in c])
    rows.sort(key=lambda r: (STYLES.index(r[1]), -float(r[3])))
    ag.write_csv(f"{output}_factions.csv", ["faction", "play style", "lists"] + [x for n in shown for x in (n, f"{n.split(':')[0]} +-")], rows)

    # A unit adds what lists with it do better than the average list of its faction.
    adds = ["adds to win %", "win +-", "adds to % destroyed", "destroyed +-", "adds to % left", "left +-"]

    def added(faction, some, s):
        out = []
        for w, b in zip(whats, base[faction, s]):
            mean, off = average([rate(i, s, w) for i in some])
            out += [f"{mean - b:+.1f}", f"{off:.1f}"]
        return out

    rows = [[f, unit, style, len(some)] + added(f, some, s) for (f, unit), some in by_unit.items() for s, style in enumerate(STYLES)]
    rows.sort(key=lambda r: (r[0], STYLES.index(r[2]), -float(r[4])))
    ag.write_csv(f"{output}_units.csv", ["faction", "unit", "play style", "lists with it"] + adds, rows)

    rows = []
    for n, (faction, b) in enumerate(state["builds"]):
        for s, style in enumerate(STYLES):
            k = (n * len(STYLES) + s) * len(UNIT_SUMS)
            games, destroyed, left, held = state["unit_sums"][k:k + len(UNIT_SUMS)]
            if games:
                rows.append([faction, b["unit"], b["points"], style, len(holding[n])] + added(faction, holding[n], s)
                            + [f"{destroyed / games:.0f}", f"{destroyed / games / b['points']:.2f}", f"{100 * left / games:.1f}", f"{held / games:.2f}",
                               b["head"], b["weapons"]])
    rows.sort(key=lambda r: (r[0], STYLES.index(r[3]), -float(r[5])))
    ag.write_csv(f"{output}_loadouts.csv", ["faction", "unit", "points", "play style", "lists with it"] + adds
                 + ["enemy points destroyed", "enemy points destroyed per point", "% of it left at the end",
                    "rounds holding an objective (of 4)", "loadout", "weapons"], rows)

    order = sorted(range(len(lists)), key=lambda i: (lists[i]["faction"], -rate(i, 0, "wins")))
    ag.write_csv(f"{output}_lists.csv", ["list", "faction", "points", "units", "opponents"] + [f"{style}: {w}" for style in STYLES
                                         for w in ("win %", "% destroyed", "% left")],
                 [[state["texts"][i]["name"], lists[i]["faction"], cost(lists[i]["army"]), len(lists[i]["army"]), int(sums[i * len(STYLES) * size])]
                  + [f"{rate(i, s, w):.1f}" for s in range(len(STYLES)) for w in whats] for i in order])


def write_lists(output, texts):
    with open(f"{output}_lists.txt", "w", encoding="utf-8") as f:
        for text in texts:
            f.write(f"== {text['name']}\n")
            for u in text["units"]:
                f.write(f"{'+ ' if u['joined'] else ''}{u['head']}\n{u['weapons']}\n")
            f.write("\n")


# --- The run -----------------------------------------------------------------

def survey(args, points, output):
    exe, lim = ag.find_program(args.bin), ba.limits(points)
    books = ba.read_builds(args.builds, lim)
    if args.faction:
        unknown = [f for f in args.faction if f not in books]
        if unknown:
            sys.exit(f"No builds for {', '.join(unknown)}. Factions: {', '.join(sorted(books))}")
        books = {f: books[f] for f in args.faction}
    progress = Path(f"{output}_progress.pkl")
    settings = (points, args.faction, args.lists, args.seed, books)
    state = None
    if progress.exists() and not args.fresh:
        with open(progress, "rb") as f:
            state = pickle.load(f)
        if state["settings"] != settings:
            sys.exit(f"{progress} is from a run with other settings or builds. Use another output name, or --fresh to replace it.")
        print(f"{points} points: going on after {state['done']} opponents per list", flush=True)
    else:
        print(f"{points} points: building the lists", flush=True)
        lists = random_lists(books, lim, args.lists, random.Random(args.seed))
        if len(lists) < 2:
            sys.exit("Not enough builds for two legal lists.")
        builds, ids, texts, numbers = {}, [], [], Counter()
        for l in lists:
            numbers[l["faction"]] += 1
            name = f"{l['faction']}, {cost(l['army'])} points, {numbers[l['faction']]}"
            texts.append(ba.as_text_list(name, l["faction"], l["army"]))
            # In the order of the text, where Heroes come right after their unit
            ids.append([builds.setdefault((l["faction"], u["head"], u["weapons"]), len(builds)) for u in texts[-1]["units"]])
        known = {(l["faction"], b["head"], b["weapons"]): b for l in lists for b, _ in l["army"]}
        state = dict(settings=settings, lists=lists, texts=texts, ids=ids, builds=[(k[0], known[k]) for k in builds], done=0,
                     list_sums=array("d", bytes(8 * len(lists) * len(STYLES) * len(LIST_SUMS))),
                     unit_sums=array("d", bytes(8 * len(builds) * len(STYLES) * len(UNIT_SUMS))))
        write_lists(output, texts)
    lists = state["lists"]
    units = {(l["faction"], b["unit"]) for l in lists for b, _ in l["army"]}
    every = {(f, b["unit"]) for f, pool in books.items() for b in pool}
    print(f"{len(lists):,} lists with {len(units):,} of {len(every):,} units and {len(state['builds']):,} loadouts"
          + (f". Too big for {points} points: {len(every - units)} units" if every - units else ""), flush=True)

    began, first = time.time(), state["done"]
    for number in range(first + 1, args.opponents + 1):
        play_round(number, state, exe, args.seed)
        partial = progress.with_suffix(".tmp")
        with open(partial, "wb") as f:       # written aside first, so that stopping here leaves the old one whole
            pickle.dump(state, f)
        partial.replace(progress)
        left = (time.time() - began) / (number - first) * (args.opponents - number) / 60
        print(f"Opponent {number} of {args.opponents}: {len(lists) * len(STYLES):,} games played, about {left:.0f} minutes left", flush=True)
    write_tables(output, state)
    print(f"Wrote {output}_factions.csv, _units.csv, _loadouts.csv, _lists.csv and _lists.txt\n", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("builds", nargs="+", help=".finalists.tsv tables: finalists and panel")
    ap.add_argument("-o", "--output", default="survey", help="prefix of the result files")
    ap.add_argument("-p", "--points", type=ba.point_sizes, default=[2000], help="points per army, default 2000; 2000,4000 does both, one after the other")
    ap.add_argument("-f", "--faction", action="append", help="only this faction (repeat for more)")
    ap.add_argument("--lists", type=int, default=9, help="lists built around each loadout (default 9)")
    ap.add_argument("--opponents", type=int, default=30, help="opponents per list, each met once per play style (default 30)")
    ap.add_argument("--fresh", action="store_true", help="start over instead of going on")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--bin", type=Path, default=ba.ROOT / "build", help="build folder with army_battles")
    ap.add_argument("-t", "--threads", type=ag.core_count, help="how many cores to use (default all); the results are the same")
    args = ap.parse_args()
    if args.lists < 1 or args.opponents < 1:
        ap.error("--lists and --opponents must be at least 1")
    for points in args.points:
        survey(args, points, f"{args.output}_{points}" if len(args.points) > 1 else args.output)


if __name__ == "__main__":
    main()

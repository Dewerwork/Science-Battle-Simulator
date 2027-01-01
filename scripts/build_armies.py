#!/usr/bin/env python3
"""Turn screening results into army lists, and find out in full games which are best.

    python scripts/build_armies.py finalists.tsv panel.tsv -o armies

The inputs are the .finalists.tsv tables that screen_sim writes: the finalists, and the panel
(run screen_sim on the .panel.json to get its table). Together they are the builds to choose from.

1. Lists. Every faction gets legal lists of four kinds, picked by what the builds did in
   their duels: "winning" by duels won, "damaging" by wounds dealt, "surviving" by the share
   of the unit left, "balanced" by all three. Some have few big units, some many small ones.
2. Full games. All lists play a random share of the others. The best of each kind stay,
   the rest are replaced by changed copies of them, and it starts again (--rounds).
3. Final. The best list of each kind and faction plays every other one in new games.

With --every-unit, each unit of a faction also gets lists that must hold it, improved for
winning in the same way, and the best of them plays in the final too. So every unit that
fits the points is tested in a good list. Takes hours for all factions; a stopped run goes
on after its last finished round when started again with the same settings.

Writes <output>.txt with the final lists (scripts/army_games.py can play them again), and
the tables <output>_lists.csv, _units.csv, _matchups.csv, _coverage.csv (every unit of every
faction: in how many final lists it is, and how far its best one is behind the faction's
best) and the game in _replay.txt.
Lists follow OPR's army building limits. Needs the built program army_battles (--bin).
"""
import argparse
import csv
import math
import pickle
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import army_games as ag

ROOT = Path(__file__).resolve().parents[1]
HEAD = re.compile(r"^(.*?) \[(\d+)\] (Q\d\+ D\d\+) \| (\d+)pts \| (.*)$")
TAG = re.compile(r" \[(?:FID|BKT|UID):[0-9A-Fa-f]+\]")
KINDS = ("winning", "damaging", "surviving", "balanced")
SHAPES = (4, 6, 9)          # how many units a list of 2,000 points aims for


# --- Builds ------------------------------------------------------------------

def limits(points):
    """OPR's army building limits, as Army Forge checks them."""
    return dict(points=points, heroes=points // 500, copies=1 + points // 1000, units=points // 200,
                largest=points * 0.35, tough=points // 20)


def split_weapons(weapons):
    parts, depth, part = [], 0, ""
    for c in weapons + ",":
        depth += (c == "(") - (c == ")")
        if c == "," and not depth:
            parts.append(part.strip())
            part = ""
        else:
            part += c
    return parts


def doubled(weapons):
    parts = [(re.match(r"(\d+)x (.*)", part), part) for part in split_weapons(weapons)]
    return ", ".join(f"{2 * int(m[1])}x {m[2]}" if m else f"2x {part}" for m, part in parts)


# What one model of a squad can carry for itself, in all 48 army books (checked December 2026: Army
# Forge never gives these to every model of a squad). Two combined squads have two such models. What
# also helps the rest of the unit, such as an Aura, Banner or Musician, or counts at its highest
# value, such as Fear(X), doesn't add up.
ONE_MODEL = ("Caster", "Sergeant", "Spell Accumulator", "Spell Drain", "Stealth Buff",
             "Precision Tag", "Piercing Tag", "Precision Target", "Piercing Target")


def doubled_rules(rules):
    """Combining two squads doubles the equipment that only some models carry: "1x Tough(3)", "Caster(1)"."""
    rules = re.sub(rf"(^|, )((?:{'|'.join(ONE_MODEL)})(?:\([^)]*\))?)(?=,|$)", r"\g<1>1x \2", rules)
    return re.sub(r"(^|, )(\d+)x ", lambda m: f"{m[1]}{2 * int(m[2])}x ", rules)


def extra_wounds(rules, tough):
    """What single tougher models add, such as a Weapon Team listed as "1x Tough(3)"."""
    return sum(int(n) * (int(t) - tough) for n, t in re.findall(r"(?:^|, )(\d+)x Tough\((\d+)\)", rules))


def make_build(faction, head, weapons):
    """A build from its text, or None if that can't be read."""
    m = HEAD.match(head)
    if not m:
        return None
    models, points, rules = int(m[2]), int(m[4]), m[5]
    t = re.search(r"(?:^|, )Tough\((\d+)\)", rules)
    tough = int(t[1]) if t else 1
    hero = bool(re.search(r"(?:^|, )(?:Unique )?Hero\b", rules))
    return dict(faction=faction, unit=m[1], points=points, models=models, wounds=models * tough + extra_wounds(rules, tough), hero=hero,
                unique=bool(re.search(r"(?:^|, )Unique\b", rules)), head=head, weapons=weapons, joins=hero and models == 1 and tough <= 6, copies=1)


def combined(b, lim):
    """The squad twice in one unit, or None if it may not be combined."""
    if not (1 < b["models"] <= 10 and not b["unique"] and 2 * b["points"] <= lim["largest"]):
        return None
    m = HEAD.match(b["head"])
    return b | dict(points=2 * b["points"], models=2 * b["models"], wounds=2 * b["wounds"], weapons=doubled(b["weapons"]), copies=2,
                    head=f"{m[1]} [{2 * b['models']}] {m[3]} | {2 * b['points']}pts | {doubled_rules(m[5])}")


def read_builds(paths, lim):
    """{faction: [build]}. Squads that may be combined are in it a second time, as two copies in one unit."""
    books, seen = defaultdict(list), set()
    for path in paths:
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                missing = {"faction", "header", "weapons", "win_rate", "damage_dealt", "damage_taken"} - set(r)
                if missing:
                    sys.exit(f"{path} has no column {', '.join(sorted(missing))}. It must be a .finalists.tsv made by the current screen_sim.")
                faction, head = r["faction"].removeprefix("GF - "), TAG.sub("", r["header"])
                if (faction, head, r["weapons"]) in seen:
                    continue
                seen.add((faction, head, r["weapons"]))
                b = make_build(faction, head, r["weapons"])
                if not b:
                    sys.exit(f"{path}: can't read this unit: {head}")
                # What 100 points of it do in a duel: chance to win, wounds dealt, share of it left.
                b |= dict(winning=float(r["win_rate"]) / 100, damaging=float(r["damage_dealt"]) / b["points"] * 100,
                          surviving=max(0.0, 1 - float(r["damage_taken"]) / b["wounds"]))
                books[faction].append(b)
                if two := combined(b, lim):
                    books[faction].append(two)
    for builds in books.values():            # 0 to 1 within the faction, so that they can be added up
        for kind in KINDS[:3]:
            values = sorted(b[kind] for b in builds)
            for b in builds:
                b[f"_{kind}"] = values.index(b[kind]) / max(1, len(values) - 1)
        for b in builds:
            b["_balanced"] = sum(b[f"_{k}"] for k in KINDS[:3]) / 3
    return books


# --- Lists -------------------------------------------------------------------
# A list is a list of (build, host): host is the position of the unit a Hero is in, or None.

def problems(army, lim):
    """What is wrong with a list, by OPR's limits."""
    builds, out = [b for b, _ in army], []
    hosts = [h for _, h in army if h is not None]
    copies = Counter()
    for b in builds:
        copies[b["unit"]] += 1               # a combined unit counts once
    if sum(b["points"] for b in builds) > lim["points"]:
        out.append("points")
    if sum(b["hero"] for b in builds) > lim["heroes"]:
        out.append("Heroes")
    if any(n > (1 if any(b["unique"] for b in builds if b["unit"] == u) else lim["copies"]) for u, n in copies.items()):
        out.append("copies")
    if len(builds) - len(hosts) > lim["units"]:
        out.append("units")
    if sum(b["wounds"] for b in builds) > lim["tough"]:
        out.append("models and Tough")
    if len(hosts) != len(set(hosts)):
        out.append("two Heroes in one unit")
    for i, (b, host) in enumerate(army):
        if host is not None and (not b["joins"] or army[host][0]["hero"] or army[host][0]["models"] < 2 or army[host][1] is not None):
            out.append("a Hero that can't join")
        if b["points"] + sum(h["points"] for h, at in army if at == i) > lim["largest"]:
            out.append("a unit over 35%")
    return out


def join_heroes(builds, lim, rnd):
    """Puts Heroes that may join a squad into the most expensive one with room, most of the time."""
    army = [(b, None) for b in builds]
    taken = set()
    for i, b in enumerate(builds):
        if not b["joins"] or rnd.random() < 0.15:
            continue
        hosts = [j for j, h in enumerate(builds) if h["models"] > 1 and not h["hero"] and j not in taken
                 and h["points"] + b["points"] <= lim["largest"] and h["models"] < 32]
        if hosts:
            taken.add(best := max(hosts, key=lambda j: builds[j]["points"]))
            army[i] = (b, best)
    return army


def fill(start, pool, kind, shape, lim, rnd):
    """Adds units to `start` until nothing fits: better ones for `kind` are likelier."""
    army = list(start)
    typical = 2000 / shape * (lim["points"] / 2000) ** 0.5     # bigger armies: more units and bigger ones
    weight = {id(b): math.exp(5 * b[f"_{kind}"] - abs(math.log(b["points"] / typical))) for b in pool}
    while True:
        points, wounds = sum(b["points"] for b in army), sum(b["wounds"] for b in army)
        heroes, copies = sum(b["hero"] for b in army), Counter(b["unit"] for b in army)
        fits = [b for b in pool if points + b["points"] <= lim["points"] and wounds + b["wounds"] <= lim["tough"]
                and heroes + b["hero"] <= lim["heroes"] and copies[b["unit"]] < (1 if b["unique"] else lim["copies"])
                and b["points"] <= lim["largest"] and len(army) - heroes < lim["units"]]
        if not fits:
            return army
        army.append(rnd.choices(fits, [weight[id(b)] for b in fits])[0])


def score(builds, kind):
    return sum(b["points"] * b[f"_{kind}"] for b in builds)


def make_list(start, pool, kind, shape, lim, rnd, tries):
    """The best of some random legal lists, judged by the duels."""
    best, top = None, -1
    for _ in range(tries):
        army = join_heroes(fill(start, pool, kind, shape, lim, rnd), lim, rnd)
        if not problems(army, lim) and (s := score([b for b, _ in army], kind)) > top:
            best, top = army, s
    return best


def fits_alone(b, lim):
    return b["points"] <= lim["largest"] and b["wounds"] <= lim["tough"]


def list_name(l):
    return f"{l['faction']}, {sum(b['points'] for b, _ in l['army'])} points, " + (f"with {l['must']}" if l["must"] else l["kind"])


def key(army):
    return tuple(sorted((b["head"], b["weapons"]) for b, _ in army))


def as_text_list(name, faction, army):
    """In the form army_games.py uses: Heroes right after the unit they are in."""
    units = []
    line = lambda b, joined: dict(head=b["head"], weapons=b["weapons"], points=b["points"], joined=joined)
    for i, (b, host) in enumerate(army):
        if host is None:
            units.append(line(b, False))
            units += [line(h, True) for h, at in army if at == i]
    return dict(name=name, faction=faction, units=units)


def room_for(unit, units, builds, lim, rnd):
    """Puts a build of `unit` into the units of a list, which gives up others until it fits."""
    build, units = rnd.choice(builds), list(units)
    while units and (sum(b["points"] for b in units) + build["points"] > lim["points"]
                     or sum(b["wounds"] for b in units) + build["wounds"] > lim["tough"]
                     or sum(b["hero"] for b in units) + build["hero"] > lim["heroes"]):
        units.pop(rnd.randrange(len(units)))
    return units + [build]


# --- Finding the best --------------------------------------------------------

def fitness(result, kind):
    parts = dict(winning=result["win"], damaging=result["destroyed"], surviving=result["left"])
    if kind != "balanced":                   # a list has to win too, whatever its strength
        return parts[kind] + (0 if kind == "winning" else 0.5 * result["win"])
    return sum(parts.values())


def random_pairs(n, foes, rnd):
    pairs = set()
    for _ in range(max(1, foes // 2)):
        order = rnd.sample(range(n), n)
        pairs |= {(min(a, b), max(a, b)) for a, b in zip(range(n), order) if a != b}
    return sorted(pairs)


def coverage(final, results, books, lim):
    """Per unit of every faction: how many final lists hold it, and its best one against the faction's best."""
    rows = []
    for faction, pool in sorted(books.items()):
        mine = [(r["win"], l) for l, r in zip(final, results) if l["faction"] == faction]
        best = max(win for win, _ in mine) if mine else None
        for unit in sorted({b["unit"] for b in pool}):
            having = [(win, l) for win, l in mine if any(b["unit"] == unit for b, _ in l["army"])]
            if having:
                win, l = max(having, key=lambda x: x[0])
                rows.append([faction, unit, len(having), f"{win:.1f}", f"{best - win:.1f}", list_name(l), ""])
            else:
                fits = any(fits_alone(b, lim) for b in pool if b["unit"] == unit)
                rows.append([faction, unit, 0, "", "", "", "in no final list" if fits else f"too big for {lim['points']} points"])
    return rows


def point_sizes(text):
    """"2000" or "2000,4000"."""
    try:
        sizes = [int(p) for p in text.split(",")]
    except ValueError:
        sizes = []
    if not sizes or min(sizes) < 500:
        raise argparse.ArgumentTypeError(f"expected points such as 2000 or 2000,4000, got {text}")
    return sizes


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("builds", nargs="+", help=".finalists.tsv tables: finalists and panel")
    ap.add_argument("-o", "--output", default="armies", help="prefix of the result files")
    ap.add_argument("-p", "--points", type=point_sizes, default=[2000], help="points per army, default 2000; 2000,4000 does both, one after the other")
    ap.add_argument("-f", "--faction", action="append", help="only this faction (repeat for more)")
    ap.add_argument("--rounds", type=int, default=4, help="rounds of playing and changing the lists (default 4; 0: only the duels decide)")
    ap.add_argument("--foes", type=int, default=30, help="opponents per list and round (default 30)")
    ap.add_argument("-n", "--games", type=int, default=20, help="games per pair of lists in the final (default 20)")
    ap.add_argument("--every-unit", action="store_true", help="also find the best list with each unit of a faction (takes hours for all factions)")
    ap.add_argument("--fresh", action="store_true", help="start over instead of going on with a stopped run")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--bin", type=Path, default=ROOT / "build", help="build folder with army_battles")
    ap.add_argument("-t", "--threads", type=ag.core_count, help="how many cores to use (default all); the results are the same")
    args = ap.parse_args()
    sizes, output = args.points, args.output
    for args.points in sizes:
        if len(sizes) > 1:                   # every size has its own files
            args.output = f"{output}_{args.points}"
        run(args)


def run(args):
    exe, lim, rnd = ag.find_program(args.bin), limits(args.points), random.Random(args.seed)
    books = read_builds(args.builds, lim)
    if args.faction:
        unknown = [f for f in args.faction if f not in books]
        if unknown:
            sys.exit(f"No builds for {', '.join(unknown)}. Factions: {', '.join(sorted(books))}")
        books = {f: books[f] for f in args.faction}
    print(f"{sum(map(len, books.values()))} builds of {len(books)} factions, {args.points} points")

    per_shape = 2
    # The kinds every faction gets a list of, and the unit those lists must hold, if any.
    wanted = [(faction, kind, None) for faction in sorted(books) for kind in KINDS]
    with_unit = defaultdict(list)            # the builds of each unit that a list can hold
    if args.every_unit:
        for faction, pool in sorted(books.items()):
            for b in pool:
                if fits_alone(b, lim):
                    with_unit[faction, b["unit"]].append(b)
        wanted += [(faction, "winning", unit) for faction, unit in with_unit]

    progress = Path(f"{args.output}_progress.pkl")
    settings = (args.points, args.faction, args.rounds, args.foes, args.seed, args.every_unit, books)
    saved = None
    if progress.exists() and not args.fresh:
        with open(progress, "rb") as f:
            saved = pickle.load(f)
        if saved["settings"] != settings:
            print("The stopped run had other settings or builds: starting over")
            saved = None

    lists = []                               # dicts: faction, kind, must, army, shape
    if saved:
        lists, done = saved["lists"], saved["done"]
        rnd.setstate(saved["random"])
        print(f"Going on after round {done} of the stopped run", flush=True)
    else:
        done = 0
        for faction, kind, must in wanted:
            seen = set()
            for shape in SHAPES * per_shape:
                start = [rnd.choice(with_unit[faction, must])] if must else []
                army = make_list(start, books[faction], kind, shape, lim, rnd, 25)
                if army and key(army) not in seen:
                    seen.add(key(army))
                    lists.append(dict(faction=faction, kind=kind, must=must, shape=shape, army=army, first=True))
    if len(lists) < 2:
        sys.exit("Not enough builds for two legal lists.")

    def results(some, pairs, games, seed, **more):
        texts = [as_text_list(list_name(l), l["faction"], l["army"]) for l in some]
        rows, each = ag.play(exe, texts, pairs, games, seed, **more)
        return texts, rows, each

    def best_first(group):
        return sorted(group, key=lambda l: -l["fit"])

    speed = None
    for number in range(done, args.rounds + 1):
        if args.rounds:
            pairs, began = random_pairs(len(lists), args.foes, rnd), time.time()
            texts, rows, _ = results(lists, pairs, 4, args.seed + 100 * (number + 1))
            speed = 4 * len(pairs) / max(0.1, time.time() - began)
            for l, r in zip(lists, ag.totals(texts, rows)):
                l["fit"] = fitness(r, l["kind"])
                l["win"] = r["win"]
        else:
            for l in lists:
                l["fit"] = score([b for b, _ in l["army"]], l["kind"])
        groups = defaultdict(list)
        for l in lists:
            groups[l["faction"], l["kind"], l["must"]].append(l)
        if number == args.rounds:
            break
        best = {}                            # the lists of each faction that won most, of any kind
        if args.every_unit:
            for faction in books:
                best[faction] = sorted((l for l in lists if l["faction"] == faction), key=lambda l: -l["win"])[:3]
        new, kept = [], 0
        for (faction, kind, must), group in groups.items():
            keep = best_first(group)[:max(2, len(group) // 3)]
            seen = {key(l["army"]) for l in keep}
            new += keep
            kept += len(keep)
            for _ in range(40):
                if len(seen) >= max(4, len(SHAPES) * per_shape):
                    break
                # Lists for winning can also learn from the faction's best ones.
                learn = args.every_unit and kind == "winning" and rnd.random() < 1 / 3
                parent = rnd.choice(best[faction] if learn else keep)
                units = [b for b, _ in parent["army"]]
                for b in rnd.sample(units, min(len(units), rnd.choice((1, 1, 2, 3)))):
                    units.remove(b)
                if must and not any(b["unit"] == must for b in units):
                    units = room_for(must, units, with_unit[faction, must], lim, rnd)
                shape = rnd.choice(SHAPES)
                army = make_list(units, books[faction], kind, shape, lim, rnd, 6)
                if army and key(army) not in seen:
                    seen.add(key(army))
                    new.append(dict(faction=faction, kind=kind, must=must, shape=shape, army=army, first=False))
        print(f"Round {number + 1} of {args.rounds}: {len(lists)} lists played, {len(new) - kept} new ones", flush=True)
        lists = new
        partial = progress.with_suffix(".tmp")
        with open(partial, "wb") as f:       # written aside first, so that stopping here leaves the old one whole
            pickle.dump(dict(settings=settings, lists=lists, done=number + 1, random=rnd.getstate()), f)
        partial.replace(progress)

    final = [best_first(group)[0] for group in groups.values()]
    unique = {}
    for l in final:                          # the same list can be the best of two kinds
        unique.setdefault((l["faction"], key(l["army"])), l)
    final = list(unique.values())
    for l in final:
        assert not problems(l["army"], lim), l
    pairs = [(a, b) for a in range(len(final)) for b in range(a + 1, len(final))]
    print(f"Final: {len(final)} lists, {len(pairs) * args.games:,} games"
          + (f", about {len(pairs) * args.games / speed / 60:.0f} minutes or less" if speed else ""), flush=True)
    texts, rows, each = results(final, pairs, args.games, args.seed + 7, replay=f"{args.output}_replay.txt")
    for text, l in zip(texts, final):
        text |= {"faction name": l["faction"], "kind": l["kind"], "must hold": l["must"] or "", "units": text["units"],
                 "from": "duel results" if l["first"] else "improved in full games"}
    report = ag.write_reports(args.output, texts, rows, each, ("faction name", "kind", "must hold", "from"))
    covered = coverage(final, ag.totals(texts, rows), books, lim)
    ag.write_csv(f"{args.output}_coverage.csv", ["faction", "unit", "final lists with it", "win % of the best one", "behind the faction's best list by",
                                                 "best list with it", "note"], covered)
    order = {r[0]: i for i, r in enumerate(report)}
    with open(f"{args.output}.txt", "w", encoding="utf-8") as f:
        for text in sorted(texts, key=lambda t: order[t["name"]]):
            f.write(f"== {text['name']}\n")
            for u in text["units"]:
                f.write(f"{'+ ' if u['joined'] else ''}{u['head']}\n{u['weapons']}\n")
            f.write("\n")
    ag.print_reports(report, 20)
    print(f"\n{sum(r[2] > 0 for r in covered)} of {len(covered)} units are in a final list, "
          f"{sum(r[6].startswith('too big') for r in covered)} are too big for {args.points} points")
    print(f"Wrote {args.output}.txt, _lists.csv, _units.csv, _matchups.csv, _coverage.csv and _replay.txt")
    progress.unlink(missing_ok=True)


if __name__ == "__main__":
    main()

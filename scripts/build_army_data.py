#!/usr/bin/env python3
"""Rebuild the army list builder's unit data (web/army-builder/data).

    python scripts/build_army_data.py all_factions_merged.reduced.json

Input: the loadouts file reduce_loadouts writes. Needs numpy, Node.js, and the built
programs army_profiles and army_battles (--bin). See docs/ARMY_BUILDER.md.

1. Every loadout plays a few duels against six kinds of enemy; each unit's best builds
   for each job go on, plus versions of squads combined into one double-sized unit.
2. Random legal armies play full games. A regression gives what each build adds to its
   army: games won, enemy points destroyed, own points lost.
3. Armies that are good by those numbers play each other, and the regression is redone
   with both rounds. This is repeated for each army size.
"""
import argparse
import json
import random
import re
import subprocess
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
TYPES = ["Hordes", "Infantry", "Elites & cavalry", "Light vehicles & beasts", "Monsters & walkers", "Tanks & titans"]
HEAD = re.compile(r"^(.*?) \[(\d+)\] (Q\d\+ D(\d)\+) \| (\d+)pts \| (.*)$")
AURA = re.compile(r"(?:^|, )([^,]*? Aura)(?=,|$)")
MELEE, SHOOTING, MIXED = 0, 1, 2


# --- Loadouts ----------------------------------------------------------------

def read_books(path):
    """{faction: [(header, weapons)]}, each unit's loadouts together, cheapest first."""
    books = {}
    for f in json.loads(Path(path).read_text(encoding="utf-8"))["factions"]:
        entries, entry = defaultdict(list), []
        for line in f["units"] + [""]:
            if line:
                entry.append(line)
            elif entry:
                head = re.sub(r" \[(?:FID|BKT|UID):[0-9A-Fa-f]+\]", "", entry[0])
                entries[head.split(" [")[0]].append((head, entry[1] if len(entry) > 1 else ""))
                entry = []
        books[f["name"].removeprefix("GF - ")] = [
            e for unit in entries.values() for e in sorted(unit, key=lambda e: int(HEAD.match(e[0])[5]))]
    return books


def write_loadouts(path, loadouts):
    with open(path, "w", encoding="utf-8") as f:
        for faction, head, weapons in loadouts:
            f.write(f"{faction}\x1f{head}\n{weapons}\n\n")


def tough(rules):
    m = re.search(r"(?:^|, )Tough\((\d+)\)", rules)
    return int(m[1]) if m else 1


def enemy_type(models, defense, rules):
    """Index into TYPES, or None for a Hero that would join a unit."""
    t = tough(rules)
    if models > 1:
        return 2 if t >= 3 else 0 if defense >= 5 else 1
    if t <= 6:
        return None if re.search(r"\bHero\b", rules) else 3
    return 4 if t <= 12 else 5


def write_field(books, per_type, prefix):
    """Opponents for the duels: units without upgrades, evenly spread over the prices of each type."""
    groups = [[] for _ in TYPES]
    for faction, loadouts in books.items():
        seen = set()
        for head, weapons in loadouts:
            m = HEAD.match(head)
            if m[1] in seen:
                continue
            seen.add(m[1])
            if not weapons or "Aircraft" in head or re.search(r"\b(Spawn|Split)\b", head + weapons):
                continue
            t = enemy_type(int(m[2]), int(m[4]), m[6])
            if t is not None:
                groups[t].append((int(m[5]), faction, head, weapons))
    chosen = [(t, sorted(g)[int((k + 0.5) * len(g) / per_type)]) for t, g in enumerate(groups) if g for k in range(per_type)]
    write_loadouts(f"{prefix}.txt", [c[1:] for _, c in chosen])
    Path(f"{prefix}.types").write_text("".join(f"{t}\n" for t, _ in chosen))


def smoothed(weapons, rules, y):
    """The best of 100,000 noisy numbers is mostly luck, so fit the results on the gear
    and lean on that fit."""
    n = len(weapons)
    if n < 60:
        return y
    index, rows = {}, []
    for w, r in zip(weapons, rules):
        row = {}
        for part in split_weapons(w):
            m = re.match(r"(?:(\d+)x )?(.*)", part)
            row[index.setdefault(m[2], len(index))] = int(m[1] or 1)
        for part in r.split(", "):
            row[index.setdefault("rule " + part, len(index))] = 1
        rows.append(row)
    x = np.zeros((n, len(index) + 1), np.float32)
    x[:, -1] = 1
    for i, row in enumerate(rows):
        for k, v in row.items():
            x[i, k] = v
    gram = (x.T @ x).astype(np.float64) + np.eye(x.shape[1])
    fit = x @ np.linalg.solve(gram, x.T.astype(np.float64) @ y)
    trust = 0.8 if n > 1000 else 0.6
    return trust * fit + (1 - trust) * y


def shortlist(job):
    """The builds of each unit worth trying in an army."""
    faction, loadouts, stats = job
    units, out = defaultdict(list), []
    for i in sorted(stats):
        units[HEAD.match(loadouts[i][0])[1]].append(i)
    for members in units.values():
        heads = [HEAD.match(loadouts[i][0]) for i in members]
        rules = [h[6] for h in heads]
        points = np.array([int(h[5]) for h in heads], float)
        y = smoothed([loadouts[i][1] for i in members], rules, np.array([stats[i] for i in members], float))
        kill, hold = np.maximum(y[:, 0::3], 0), y[:, 1::3].mean(axis=1) / points ** 0.5
        per_point = kill / points[:, None]
        kills = per_point.mean(axis=1)
        both = kills / max(kills.max(), 1e-9) + hold / max(hold.max(), 1e-9)
        chosen = {int(np.argmin(points))}
        chosen.update(int(k) for k in np.argsort(-both)[:3])
        for job_score in (kills, hold, kill.mean(axis=1)):
            chosen.update(int(k) for k in np.argsort(-job_score)[:2])
        chosen.update(int(np.argmax(per_point[:, t])) for t in range(kill.shape[1]))
        if re.search(r"\bHero\b", rules[0]):        # the best build with each aura or caster level
            best = {}
            for k in np.argsort(-both):
                best.setdefault(tuple(sorted(AURA.findall(rules[k]) + re.findall(r"Caster\(\d\)", rules[k]))), int(k))
            chosen.update(best.values())
        out += [(faction, *loadouts[members[k]]) for k in sorted(chosen)]
    return out


def split_weapons(text):
    parts, depth, part = [], 0, ""
    for c in text:
        depth += (c == "(") - (c == ")")
        if c == "," and depth == 0:
            parts.append(part.strip())
            part = ""
        else:
            part += c
    return parts + [part.strip()] if part.strip() else parts


def doubled(weapons):
    return ", ".join(f"{2 * int(m[1])}x {m[2]}" if (m := re.match(r"(\d+)x (.*)", p)) else f"2x {p}"
                     for p in split_weapons(weapons))


def doubled_rules(rules):
    """Combining two squads doubles the equipment that only some models carry, such as "1x Tough(3)"."""
    return re.sub(r"(^|, )(\d+)x ", lambda m: f"{m[1]}{2 * int(m[2])}x ", rules)


def extra_wounds(rules, tough):
    """What single tougher models add, such as a Weapon Team listed as "1x Tough(3)"."""
    return sum(int(n) * (int(t) - tough) for n, t in re.findall(r"(?:^|, )(\d+)x Tough\((\d+)\)", rules))


def attack_kind(weapons):
    dice = [0, 0]
    for part in split_weapons(weapons):
        if m := re.search(r"\(A(\d+)", part):
            count = re.match(r"(\d+)x ", part)
            dice[bool(re.search(r'\d+"', part))] += int(m[1]) * (int(count[1]) if count else 1)
    return MELEE if dice[0] > 1.5 * dice[1] else SHOOTING if dice[1] > dice[0] else MIXED


def army_units(builds, largest):
    """The builds as dicts, each squad also combined with a second one. Short keys: opt.js reads them.
    f faction, u unit, p points, n models, t Tough, w models x Tough, c combined, h header, wp weapons"""
    units = []
    for faction, head, weapons in builds:
        m = HEAD.match(head)
        if not weapons:
            continue
        n, points, rules = int(m[2]), int(m[5]), m[6]
        u = dict(f=faction, u=m[1], p=points, n=n, t=tough(rules), w=n * tough(rules) + extra_wounds(rules, tough(rules)), hero=bool(re.search(r"\bHero\b", rules)),
                 uniq=bool(re.search(r"\bUnique\b", rules)), h=head, wp=weapons, c=0)
        units.append(u)
        if 1 < n <= 10 and 2 * points <= 0.35 * largest and not u["uniq"]:
            units.append(u | dict(p=2 * points, n=2 * n, w=2 * u["w"], c=1, wp=doubled(weapons),
                                  h=f"{m[1]} [{2 * n}] {m[3]} | {2 * points}pts | {doubled_rules(rules)}"))
    return units


# --- Armies ------------------------------------------------------------------

def limits(points):
    """OPR's army building limits, as Army Forge checks them."""
    return dict(heroes=points // 500, copies=1 + points // 1000, units=points // 200,
                largest=int(points * 0.35) // 5 * 5, tough=points // 20)


def random_army(units, ids, points, lim, rnd):
    best = (-1, "")
    for _ in range(30):                             # a small book may not have enough units to spend it all
        army, spent, misses = [], 0, 0
        lean = rnd.choice((0, 0, 1, 2))             # some armies of cheap units, some of expensive ones
        while misses < 50 and points - spent >= 20:
            a = rnd.choice(ids)
            if lean:
                b = rnd.choice(ids)
                if (units[b]["p"] < units[a]["p"]) == (lean == 1):
                    a = b
            u, more = units[a], [units[i] for i in army] + [units[a]]
            copies = sum(x["u"] == u["u"] for x in more)
            if (u["p"] <= min(lim["largest"], points - spent) and sum(x["w"] for x in more) <= lim["tough"]
                    and sum(x["hero"] for x in more) <= lim["heroes"] and copies <= (1 if u["uniq"] else lim["copies"])):
                army.append(a)
                spent += u["p"]
                misses = 0
            else:
                misses += 1
        army.sort(key=lambda i: units[i]["hero"])
        words, hosts = [], set()
        for i in army:                              # Heroes join a random squad
            u, word = units[i], str(i)
            free = [j for j, h in enumerate(army) if u["hero"] and u["t"] <= 6 and not units[h]["hero"] and units[h]["n"] > 1
                    and j not in hosts and units[h]["p"] + u["p"] <= lim["largest"]]
            if free:
                hosts.add(j := rnd.choice(free))
                word += f">{j}"
            words.append(word)
        if len(words) - len(hosts) <= lim["units"]:
            best = max(best, (spent, " ".join(words)))
            if spent >= 0.93 * points:
                break
    if not best[1]:
        raise ValueError(f"no legal {points} point army found for {units[ids[0]]['f']}")
    return best[1]


def random_armies(job):
    units, ids, points, count = job
    rnd = random.Random(f"{units[ids[0]]['f']} {points}")
    return [random_army(units, ids, points, limits(points), rnd) for _ in range(count)]


def battles(args, work, name, matches):
    """Every army of <name>.armies plays `matches` others on average twice as often, two games each.
    Returns the armies and per army: games, and averages of won, objectives, enemy objectives,
    enemy points destroyed, own points lost."""
    armies = [[(int(w.split(">")[0]), int(w.split(">")[1]) if ">" in w else -1) for w in line.split()]
              for line in (work / f"{name}.armies").read_text().splitlines()]
    rnd, n = random.Random(9), len(armies)
    with open(work / f"{name}.pairs", "w") as f:
        for _ in range(matches):
            foes = rnd.sample(range(n), n)
            f.writelines(f"{i} {j} 2\n" for i, j in enumerate(foes))
    if not (args.resume and (work / f"{name}.tsv").exists()):
        subprocess.run([args.bin / "army_battles", work / "units.txt", work / f"{name}.armies", work / f"{name}.pairs",
                        work / f"{name}.part"], check=True)
        (work / f"{name}.part").replace(work / f"{name}.tsv")
    o = np.loadtxt(work / f"{name}.tsv", ndmin=2)
    games, y = np.zeros(n), np.zeros((n, 5))
    for side, cols in ((0, [3, 6, 7, 9, 8]), (1, [4, 7, 6, 8, 9])):
        who, m = o[:, side].astype(int), o[:, cols] * o[:, [2]]
        m[:, 0] = o[:, cols[0]] + o[:, 5] / 2
        games += np.bincount(who, o[:, 2], n)
        for k in range(5):
            y[:, k] += np.bincount(who, m[:, k], n)
    return armies, games, y / games[:, None]


def contributions(units, rounds):
    """Ridge regression per faction: a level per round, a common value per point, an effect per build."""
    value = np.zeros((len(units), 5))
    points, faction = np.array([u["p"] for u in units], float), np.array([u["f"] for u in units])
    for f in sorted(set(faction)):
        ids = np.nonzero(faction == f)[0]
        column = {i: k for k, i in enumerate(ids)}
        xs, ys, level, weight = [], [], [], []
        for r, (armies, games, y) in enumerate(rounds):
            for a, g, result in zip(armies, games, y):
                if a[0][0] in column:
                    row = np.zeros(len(ids))
                    for u, _ in a:
                        row[column[u]] += 1
                    xs.append(row)
                    ys.append(result)
                    level.append(r)
                    weight.append(g / 20)
        x, w = np.array(xs), np.sqrt(np.array(weight))[:, None]
        k = len(rounds)
        full = np.c_[np.eye(k)[level], x @ points[ids] / 1000, x] * w
        ridge = np.diag(np.r_[np.full(k, 1e-3), 0.1, np.full(len(ids), 5.0)])
        b = np.linalg.solve(full.T @ full + ridge, full.T @ (np.array(ys) * w))
        value[ids] = b[k + 1:] + np.outer(points[ids] / 1000, b[k])
    return value


def synergy(units, rounds, value):
    """What is left over when a Hero with an aura joins a melee, shooting or mixed squad,
    and when a Hero that could join has no squad. Few examples count for less."""
    kinds, auras = [attack_kind(u["wp"]) for u in units], [AURA.findall(HEAD.match(u["h"])[6]) for u in units]
    pairs, alone = defaultdict(list), []
    for armies, _, y in rounds:
        rest = y[:, 0] - np.array([sum(value[u, 0] for u, _ in a) for a in armies])
        faction = np.array([units[a[0][0]]["f"] for a in armies])
        for f in set(faction):
            rest[faction == f] -= rest[faction == f].mean()
        for a, e in zip(armies, rest):
            for u, host in a:
                if units[u]["hero"] and host >= 0:
                    for aura in auras[u]:
                        pairs[aura, kinds[a[host][0]]].append(e)
                elif units[u]["hero"] and units[u]["t"] <= 6:
                    alone.append(e)
    out = {}
    for (aura, kind), v in pairs.items():
        bonus = float(np.sum(v) / (len(v) + 800))
        if abs(bonus) > 0.002:
            out.setdefault(aura, [0, 0, 0])[kind] = round(bonus, 4)
    return out, round(float(np.mean(alone)), 4) if alone else 0


def learn(args, work, units, points, kills):
    by_faction = defaultdict(list)
    for i, u in enumerate(units):
        by_faction[u["f"]].append(i)
    first, second = f"random{points}", f"good{points}"
    if not (args.resume and (work / f"{first}.tsv").exists()):
        with Pool() as pool:
            armies = pool.map(random_armies, [(units, ids, points, args.armies) for ids in by_faction.values()], 1)
        (work / f"{first}.armies").write_text("\n".join(a for some in armies for a in some) + "\n")
    rounds = [battles(args, work, first, 5)]
    value = contributions(units, rounds)
    (work / "values.json").write_text(json.dumps(value[:, 0].tolist()))
    if not (args.resume and (work / f"{second}.tsv").exists()):
        subprocess.run([args.node, ROOT / "scripts/varied_lists.js", work / "units.json", work / "values.json", str(points),
                        str(max(1, args.armies // 13)), work / f"{second}.armies"], check=True)
    rounds.append(battles(args, work, second, 20))
    value = contributions(units, rounds)
    pairs, alone = synergy(units, rounds, value)

    # Winning, surviving and damaging on one scale: the spread they
    # give between random armies.
    armies = rounds[0][0]
    points = np.array([u["p"] for u in units], float)
    goals = np.c_[value[:, 0], points - value[:, 4], value[:, 3]]      # surviving: its points still on the table
    spread = np.array([goals[[u for u, _ in a]].sum(axis=0) for a in armies]).std(axis=0)
    goals *= spread[0] / np.maximum(spread, 1e-9)
    typical = np.mean([kills[[u for u, _ in a]].sum(axis=0) for a in armies], axis=0)
    return dict(goals=goals, syn=pairs, alone=alone, typ=[round(float(t)) for t in typical])


# --- Run ---------------------------------------------------------------------

def profiles(args, work, field, games, name, files):
    if not (args.resume and (work / name).exists()):
        subprocess.run([args.bin / "army_profiles", f"{field}.txt", f"{field}.types", str(games), work / f"{name}.part", *files],
                       check=True, stdout=subprocess.DEVNULL)
        (work / f"{name}.part").replace(work / name)
    with open(work / name, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            yield p[0], int(p[1]), None if p[3] else np.array(p[4:], np.float32)


def slug(faction):
    return re.sub("[^a-z]+", "-", faction.lower())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("loadouts", help="the .json that reduce_loadouts wrote")
    ap.add_argument("-o", "--output", type=Path, default=ROOT / "web/army-builder/data")
    ap.add_argument("--work", type=Path, default=Path("army_data_work"), help="folder for in-between files")
    ap.add_argument("--bin", type=Path, default=ROOT / "build", help="build folder with army_profiles and army_battles")
    ap.add_argument("--node", default="node", help="the Node.js program")
    ap.add_argument("--armies", type=int, default=4000, help="random armies per faction and size")
    ap.add_argument("--resume", action="store_true", help="reuse finished duels and games in the --work folder (same input only)")
    ap.add_argument("--points", type=int, nargs="+", default=[2000, 4000])
    args = ap.parse_args()
    work, args.bin = args.work, args.bin.resolve()
    if not any((args.bin / n).exists() for n in ("army_battles", "army_battles.exe")):
        if not any((args.bin / "Release" / n).exists() for n in ("army_battles", "army_battles.exe")):
            sys.exit(f"army_battles was not found in {args.bin}. Build the project, or point --bin at its folder.")
        args.bin = args.bin / "Release"                 # where Visual Studio puts it
    (work / "books").mkdir(parents=True, exist_ok=True)

    books = read_books(args.loadouts)
    files = []
    for faction, loadouts in books.items():
        files.append(work / "books" / f"{faction}.txt")
        write_loadouts(files[-1], [(faction, *e) for e in loadouts])
    write_field(books, 8, work / "field_small")
    write_field(books, 40, work / "field")

    print("Duels of", sum(map(len, books.values())), "loadouts against six kinds of enemy", flush=True)
    stats = defaultdict(dict)
    for faction, i, row in profiles(args, work, work / "field_small", 1, "stage1.tsv", files):
        if row is not None:
            stats[faction][i] = row
    with Pool() as pool:
        builds = [b for some in pool.imap(shortlist, [(f, books[f], stats[f]) for f in books], 1) for b in some]
    units = army_units(builds, max(args.points))
    write_loadouts(work / "units.txt", [(u["f"], u["h"], u["wp"]) for u in units])
    (work / "units.json").write_text(json.dumps(units), encoding="utf-8")
    kills, hold, left = np.zeros((len(units), len(TYPES))), np.zeros(len(units)), np.zeros(len(units))
    for _, i, row in profiles(args, work, work / "field", 2, "stage2.tsv", [work / "units.txt"]):
        if row is not None:
            kills[i, :len(row) // 3], hold[i], left[i] = row[0::3], row[1::3].mean(), 1 - row[2::3].mean()

    sizes = {}
    for points in args.points:
        print(f"Full games at {points} points with", len(units), "builds", flush=True)
        sizes[points] = learn(args, work, units, points, kills)

    args.output.mkdir(parents=True, exist_ok=True)
    index = []
    for faction in sorted(books):
        ids = [i for i, u in enumerate(units) if u["f"] == faction]
        if not ids:
            continue
        text = " ".join(units[i]["h"] for i in ids)
        data = dict(faction=faction, types=TYPES, sizes={}, units=[
            [u["f"], u["u"], u["h"], u["wp"], u["p"], u["n"], u["t"], int(u["hero"]), int(u["uniq"]), u["c"], attack_kind(u["wp"]),
             [round(float(k)) for k in kills[i]], round(float(hold[i]), 2), round(float(left[i]), 2)] for i in ids for u in [units[i]]])
        for points, s in sizes.items():
            columns = {k: [round(float(v), 4) for v in s["goals"][ids, c]] for c, k in enumerate(("win", "surv", "kill"))}
            data["sizes"][points] = columns | dict(alone=s["alone"], typ=s["typ"], syn={a: v for a, v in s["syn"].items() if a in text})
        (args.output / f"{slug(faction)}.json").write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        index.append([faction, slug(faction)])
    (args.output / "index.json").write_text(json.dumps(index), encoding="utf-8")
    print("Wrote", len(index), "factions to", args.output)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Search for the strongest army list, round by round. Start it again to add more rounds.

    python scripts/search_armies.py finalists.tsv panel.tsv -o search --rounds 10
    python scripts/search_armies.py finalists.tsv panel.tsv -o search --rounds 5     (5 more)

The inputs are the .finalists.tsv tables that screen_sim writes, as for build_armies.py. Those are
the loadouts that did best in duels. With --all-builds and the file of all legal loadouts
(all_factions_merged.reduced.json) the search may give a unit any of them: the tables are then only
where it starts.

What "strongest" means is up to two choices: who the lists play (--against) and what counts (--aim).

--against top       the other top lists (the default, described below)
--against factions  the best list found so far of every faction, each as often. Renewed every fourth round
--against random    random legal lists, one of every faction. Others every fourth round
--aim wins          the win rate (the default)
--aim minimum       the win rate, but lists that win less than --minimum % (default 50) of any match-up
                    come after all that don't
--aim margin        the objectives held more than the enemy. In a game where both hold as many, the
                    points destroyed more than lost decide: all of an army counts as one objective

Every other choice than the default is a search of its own, with its name in the output files.

Against the top lists the search keeps an archive of them, and works out the mix of them that is
hardest to beat (if each player picked the best answer to the other, they would end up with this mix).
New lists are made to beat that mix.

One round:
1. A model of all games so far says what each unit, loadout and trait of a list (how many units,
   Heroes in squads, range of the guns...) is worth.
2. Thousands of legal lists are drawn and the model picks --lists of them. They play the mix: half
   of it first, and the better half of the lists the rest.
3. The best lists of all play more games, so that a lucky one is found out.
Every fourth round the best new lists play the mix again with many more games. Those that beat it
join the archive, nobody ever leaves it, and the mix is worked out anew. When nothing new beats
the mix any more, the search has found what it can. In the first four rounds there is no archive
yet: the best list of every faction by the duels stands in.

A search like this can get stuck on the first good kind of list. Against that:
- Part of every round goes to expeditions: they must do without the units the best list of the
  faction leans on, and build on their own best lists for three rounds.
- New lists are changed copies of the best list around every main unit, not only of the leaders.
- Several models, each made from a random share of the evidence, do the picking. Where they
  disagree, more is tried.
- With --all-builds, a quarter of the round changes only the loadouts in strong lists, and every unit
  is offered loadouts that were never tried. What each weapon and upgrade is worth is learned from
  all loadouts of the unit that have it, so most of the millions need not be played.
- When two hunts in a row find nothing, more of each round goes to expeditions and random lists.
- --rivals adds the top lists of other searches (<output>_top_lists.txt) to the archive, or without
  an archive to the lists tried. Several
  searches with other seeds, and then one that gets all their top lists, is the best protection.

At the end there is a knock-out between the best lists, with many new games against the mix. Writes
<output>_lists.txt (the best lists, and the best of every faction; army_games.py can play them),
<output>_lists.csv, _top_lists.txt (the archive), _matchups.csv (the best lists against the
archive), _shape.csv (what strong lists have in common) and _rounds.csv (the progress).
The state is kept in <output>_progress.pkl after
every round, so a stopped run loses one round at most. Needs numpy.
"""
import argparse
import json
import math
import pickle
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import army_games as ag
import build_armies as ba

try:
    import numpy as np
except ImportError:
    sys.exit("This needs numpy. Install it with: python -m pip install numpy")

VERSION = 1                 # of the state file
HUNT = 4                    # rounds between two looks for lists that beat the mix
SLOTS = 40                  # opponents on the panel: the lists of the mix, each as often as its share
MEMORY = 4                  # panels back from which the model still uses games
EXPEDITION = 3              # rounds until an expedition starts over
MODELS = 4
LOOK, NEW = 120, 6          # with --all-builds: untried loadouts looked at per unit and round, and those that may be used
STALE = 2                   # hunts without a find before exploring more
PROMISING = 8               # factions that get more tries
DICE = 1500.0               # variance of one game's result (0, 50, 100) against a given opponent
LEAD = 22.0                 # with --aim margin a game's result is 50 and this much per objective held more: as much luck as in wins
EXTRA = 24                  # with --aim minimum: more opponents on the panel, from the match-ups below the minimum
AGAINST = dict(top="the top lists", factions="the best list of every faction", random="random lists")
AIMS = ("wins", "minimum", "margin")

# What the model knows about a list besides its units.
TRAITS = ("units", "Heroes in squads", "Heroes", "casters", "% of points with an Aura", "% of points in Ambush", "% of points in Scout",
          "% of points in transports", "% of points in Fast units", "% of points in Flying units", "% of points with Regeneration",
          "shooting per 100 points", "melee per 100 points", "average range of the guns", "% of points in units of 15% or more",
          "% of points in units of 6% or less", "models and Tough", "average Quality", "average Defense", "repeated units",
          "% of points in the biggest unit", "points")


# --- What a build is like ----------------------------------------------------

def has(rules, name):
    return re.search(rf"(?:^|, )(?:\d+x )?{name}(?:\(|,|$)", rules) is not None


def firepower(weapons, quality):
    """Rough damage of all weapons: shooting, melee, and shooting times range."""
    shooting = melee = ranged = 0.0
    for w in ba.split_weapons(weapons):
        m = re.match(r"(?:(\d+)x )?(?:(\d+)\" )?.*?\(A(\d+)(.*)$", w)
        if not m:
            continue
        ap, blast, deadly = (int(x[1]) if (x := re.search(rf"{n}\((\d+)\)", m[4])) else 0 for n in ("AP", "Blast", "Deadly"))
        v = int(m[1] or 1) * int(m[3]) * (7 - quality) / 6 * min(5, 3 + ap) / 6 * max(1, min(3, blast)) * max(1, min(2.5, deadly))
        if m[2]:
            shooting += v
            ranged += v * int(m[2])
        else:
            melee += v
    return shooting, melee, ranged


def gear_of(b):
    """A build's weapons and rules as (text, how many per model)."""
    weapons = [re.match(r"(?:(\d+)x )?(.*)", w).groups() for w in ba.split_weapons(b["weapons"])]
    rules = [re.match(r"(?:(\d+)x )?(.*)", w).groups() for w in ba.split_weapons(ba.HEAD.match(b["head"])[5]) if w]
    return [(t, int(n or 1) / b["models"]) for n, t in weapons] + [(t, 1.0) for _, t in rules]


NOT_IN_DUELS = re.compile(r"\b(?:Spawn|Split)\(|\| (?:[^|]*, )?Aircraft\b")      # rules only full games have


class AllBuilds:
    """Every legal loadout of the units, read from the file when needed: it is too big to keep."""

    def __init__(self, path, B):
        self.at, self.path, faction, last, unit = defaultdict(list), path, None, None, None
        self.known = {(b["faction"], b["head"], b["weapons"]) for b in B.all}
        try:
            self.file = open(path, "rb")
        except OSError as e:
            sys.exit(f"Can't read {path}: {e.strerror}")
        at = 0
        for line in self.file:
            if b"pts |" in line:
                name = line[:line.find(b" [")]
                if name != last:
                    last = name
                    key = (faction, json.loads(name.strip() + b'"'))
                    if faction in B.factions and NOT_IN_DUELS.search(line.decode("utf-8")):
                        B.meet(key)                       # the tables come from duels, which don't have these units
                    unit = B.number.get(key)
                if unit is not None:
                    self.at[unit].append(at)
            elif line.lstrip().startswith(b'"name"'):
                faction, last = json.loads(b"{" + line.strip().rstrip(b",") + b"}")["name"].removeprefix("GF - "), None
            at += len(line)
        self.at = {u: np.array(x) for u, x in self.at.items()}
        if not self.at:
            sys.exit(f"{path} has no loadouts of these units. It must be the .reduced.json file with all legal loadouts, one line each.")

    def some(self, B, unit, count, rnd):
        """Up to `count` random builds of a unit that are new to the search."""
        out, at = [], self.at.get(unit, ())
        for n in sorted(rnd.sample(range(len(at)), min(count, len(at)))):
            self.file.seek(int(at[n]))
            head, weapons = (json.loads(self.file.readline().strip().rstrip(b",")) for _ in range(2))
            faction, head = B.units[unit][0], ba.TAG.sub("", head)
            if weapons and (faction, head, weapons) not in self.known and (b := ba.make_build(faction, head, weapons)):
                out.append(b)
        return out


def untried(B, every, searched, model, rnd, dice):
    """For every unit some loadouts that were never played: most of them those that the model likes."""
    out = []
    worth = slope = None
    if model:
        worth = dict(zip(B.tokens, model.gear))
        slope = np.polyfit(B.points, model.builds, 1)[0]                  # the points could buy something else
        noise = model.builds.std() / 2
    for u, (faction, _) in enumerate(B.units):
        if B.factions.index(faction) not in searched:
            continue
        some = [b for b in every.some(B, u, LOOK if model else NEW, rnd) if ba.fits_alone(b, B.lim)]
        if model and len(some) > NEW:
            score = np.array([sum(x * worth.get((u, t), 0) for t, x in gear_of(b)) - slope * b["points"] for b in some])
            order = np.argsort(-(score + noise * dice.gumbel(size=len(some))), kind="stable")
            some = [some[i] for i in [*order[:NEW - 2], *order[-2:]]]
        for b in some:
            out.append(b)
            if (two := ba.combined(b, B.lim)) and ba.fits_alone(two, B.lim):
                out.append(two)
    return out


class Builds:
    """All builds that fit a list, by number, with everything the search needs as arrays."""

    def __init__(self, books, lim):
        self.lim, self.gear, self.all, self.warm, self.margin = lim, False, [], None, False
        found = [b for f in sorted(books) for b in books[f] if ba.fits_alone(b, lim)]
        self.factions = sorted({b["faction"] for b in found})
        self.units = sorted({(b["faction"], b["unit"]) for b in found})
        self.number = {u: i for i, u in enumerate(self.units)}
        self.tokens, self.ends = {}, []                   # every weapon and rule of every unit gets a number
        self.add(found)
        self.base = len(found)                            # the builds of the tables; what comes later is from --all-builds
        self.use(())

    def meet(self, unit):
        """A unit that the tables don't have gets a number, after all others."""
        if unit not in self.number:
            self.number[unit] = len(self.units)
            self.units.append(unit)

    def add(self, builds):
        """More builds, which get the next numbers."""
        if not builds:
            return
        cols = defaultdict(list)
        for b in builds:
            u = self.number[b["faction"], b["unit"]]
            self.all.append(b)
            q, d, rules = re.search(r"Q(\d)\+ D(\d)\+ \| \d+pts \| ?(.*)$", b["head"]).groups()
            p = b["points"]
            for k, x in dict(unit=u, faction=self.factions.index(b["faction"]), points=float(p), wounds=float(b["wounds"]), models=float(b["models"]),
                             hero=b["hero"], joins=b["joins"], cap=1 if b["unique"] else self.lim["copies"]).items():
                cols[k].append(x)
            cols["parts"].append([has(rules, "Caster") or has(rules, "Caster Group"), p * ("Aura" in rules)]
                                 + [p * has(rules, n) for n in ("Ambush", "Scout", "Transport")] + [p * (has(rules, "Fast") or has(rules, "Very Fast"))]
                                 + [p * has(rules, n) for n in ("Flying", "Regeneration")] + list(firepower(b["weapons"], int(q)))
                                 + [p * (p >= 0.15 * self.lim["points"]), p * (p <= 0.065 * self.lim["points"]), p * int(q), p * int(d)])
            gear = gear_of(b)
            cols["token"].append([self.tokens.setdefault((u, t), len(self.tokens)) for t, _ in gear])
            cols["amount"].append([x for _, x in gear])
            self.ends.append(len(self.tokens))
        cols["parts"] = np.array(cols["parts"], float).reshape(len(builds), -1)
        for k in ("token", "amount"):
            cols[k] = np.array(cols[k] + [None], object)[:-1]
        for k, x in cols.items():
            x = np.asarray(x)
            setattr(self, k, np.concatenate([getattr(self, k), x]) if len(self.all) > len(builds) else x)

    def drop(self, size):
        """Forgets all builds after the first `size`."""
        del self.all[size:], self.ends[size:]
        for k in ("unit", "faction", "points", "wounds", "models", "hero", "joins", "cap", "parts", "token", "amount"):
            setattr(self, k, getattr(self, k)[:size])
        self.tokens = {t: n for t, n in self.tokens.items() if n < self.ends[-1]}

    def use(self, more, tables=None):
        """New lists are drawn from the builds of the tables (or only these of them) and `more`."""
        ids = np.array(sorted(set(range(self.base) if tables is None else tables) | {i for i in more if i >= self.base}))
        self.pool = [ids[self.faction[ids] == f] for f in range(len(self.factions))]
        of_unit = np.bincount(self.unit[ids], minlength=len(self.units))
        self.even = -0.5 * np.log(np.maximum(1, of_unit)[self.unit])      # so that a unit with many loadouts isn't picked far more often

    def army(self, code):
        return [(self.all[i], h) for i, h in code]

    def traits(self, codes):
        out = np.empty((len(codes), len(TRAITS)))
        for n, code in enumerate(codes):
            ids = [i for i, _ in code]
            joined = sum(h is not None for _, h in code)
            points = self.points[ids]
            p = points.sum()
            s = self.parts[ids].sum(0)
            out[n] = (len(ids) - joined, joined, self.hero[ids].sum(), s[0], *(100 * s[1:8] / p), 100 * s[8] / p, 100 * s[9] / p,
                      s[10] / s[8] if s[8] else 0, 100 * s[11] / p, 100 * s[12] / p, self.wounds[ids].sum(), s[13] / p, s[14] / p,
                      len(ids) - len(set(self.unit[ids].tolist())), 100 * points.max() / p, p)
        return out


# --- The model ---------------------------------------------------------------

class Rows:
    """Lists as rows of a regression: faction, units, builds and repeated units (sparse), traits (dense)."""

    def __init__(self, B, codes, mid, spread, panels=None, panel=None):
        nf, nu, nb = len(B.factions), len(B.units), len(B.all)
        lens = np.array([len(c) for c in codes])
        ids = np.fromiter((i for c in codes for i, _ in c), int, lens.sum())
        row = np.repeat(np.arange(len(codes)), lens)
        units = B.unit[ids]
        pairs, count = np.unique(row * nu + units, return_counts=True)
        more = count > 1
        first = np.cumsum(lens) - lens
        n = np.arange(len(codes))
        r = [n, row, row, pairs[more] // nu]
        c = [B.faction[ids[first]], nf + units, nf + nu + ids, nf + nu + nb + pairs[more] % nu]
        v = [np.full(len(n), 3.0), np.ones(len(ids)), np.full(len(ids), 0.6), 0.7 * (count[more] - 1)]
        self.wide = nf + 2 * nu + nb
        if B.gear:                           # what a weapon or rule is worth, from all builds of the unit with it
            many = np.fromiter((len(t) for t in B.token[ids]), int, len(ids))
            r.append(np.repeat(row, many))
            c.append(self.wide + np.concatenate(B.token[ids]).astype(int))
            v.append(0.6 * np.concatenate(B.amount[ids]).astype(float))
            self.wide += len(B.tokens)
        if panels:                           # every panel has its own level
            r.append(n)
            c.append(self.wide + panel)
            v.append(np.full(len(n), 10.0))
        self.sparse = self.wide + (panels or 0)
        self.r, self.c, self.v = np.concatenate(r), np.concatenate(c), np.concatenate(v)
        z = np.clip((B.traits(codes) - mid) / spread, -4, 4)
        self.dense = np.hstack([z, (z ** 2 - 1) / 2])
        self.n, self.m = len(codes), self.sparse + self.dense.shape[1]

    def times(self, x):
        return np.bincount(self.r, self.v * x[self.c], self.n) + self.dense @ x[self.sparse:]

    def back(self, y):
        return np.concatenate([np.bincount(self.c, self.v * y[self.r], self.sparse), self.dense.T @ y])

    def fit(self, y, w, start=None, ridge=20.0):
        """Weighted ridge regression by conjugate gradients, from the effects `start` on. Returns the level and the effects."""
        mean = np.average(y, weights=w)
        b = self.back(w * (y - mean))
        scale = np.concatenate([np.bincount(self.c, self.v ** 2 * w[self.r], self.sparse), (self.dense ** 2).T @ w]) + ridge
        x = np.zeros(self.m) if start is None else start
        r = b if start is None else b - self.back(w * self.times(x)) - ridge * x
        z = r / scale
        p, rz, goal = z, r @ z, 1e-5 * np.linalg.norm(b)
        for _ in range(400):
            if np.linalg.norm(r) <= goal:
                break
            ap = self.back(w * self.times(p)) + ridge * p
            step = rz / (p @ ap)
            x, r = x + step * p, r - step * ap
            z = r / scale
            rz, old = r @ z, rz
            p = z + rz / old * p
        return mean, x


class Model:
    """What each part of a list is worth, from all games. `estimate` also uses each list's own games."""

    def __init__(self, B, state, share=None):
        codes, played, won = state["codes"], state["played"], state["won"]
        panels = played.shape[1]
        rows, panel = np.nonzero(played)
        late = panel >= panels - 1 - MEMORY
        rows, panel = rows[late], panel[late]
        n = played[rows, panel]
        y = won[rows, panel] / n
        w = n / 48 * 0.5 ** (panels - 1 - panel)          # older panels count less
        w = w / (1 + 0.15 * w)
        if share is not None:                             # a random part of the evidence, list by list
            w = w * share.exponential(size=len(codes))[rows] + 1e-9
        X = Rows(B, [codes[i] for i in rows], state["mid"], state["spread"], panels, panel)
        self.B, self.state = B, state
        mean, x = X.fit(y, w, B.warm if B.warm is not None and len(B.warm) == X.m else None)
        B.warm = x                                        # the next fit is much like this one
        self.level = mean + 10 * x[X.wide + panels - 1]
        self.x = np.delete(x, np.s_[X.wide:X.sparse])
        self.builds = self.x[len(B.factions) + B.unit] + 0.6 * self.x[len(B.factions) + len(B.units) + np.arange(len(B.all))]
        if B.gear:
            at = len(B.factions) + 2 * len(B.units) + len(B.all)
            self.gear = 0.6 * self.x[at:at + len(B.tokens)]
            many = np.array([len(t) for t in B.token])
            self.builds = self.builds + np.bincount(np.repeat(np.arange(len(B.all)), many), np.concatenate(B.amount).astype(float)
                                                    * self.gear[np.concatenate(B.token).astype(int)], len(B.all))
        off = (y - mean - X.times(x))[panel == panels - 1] ** 2
        now = n[panel == panels - 1]
        self.miss = max(9.0, np.average(off - DICE / now, weights=now)) if len(now) else 25.0

    def predict(self, codes):
        X = Rows(self.B, codes, self.state["mid"], self.state["spread"])
        return self.level + X.times(self.x)

    def estimate(self):
        n, won = self.state["played"][:, -1], self.state["won"][:, -1]
        a, b = 1 / self.miss, n / DICE
        return (self.predict(self.state["codes"]) * a + won / np.maximum(n, 1) * b) / (a + b)


# --- Drawing lists -----------------------------------------------------------

def fill(B, start, pool, liking, size, dice):
    """Adds builds from `pool` until nothing fits; those with more `liking` are likelier."""
    lim, ids = B.lim, list(start)
    points, wounds, heroes = B.points[ids].sum(), B.wounds[ids].sum(), B.hero[ids].sum()
    copies = np.bincount(B.unit[ids], minlength=len(B.units)) if ids else np.zeros(len(B.units), int)
    p, w, hero, unit, cap = B.points[pool], B.wounds[pool], B.hero[pool], B.unit[pool], B.cap[pool]
    chance = liking + B.even[pool] - np.abs(np.log(p / size))
    while True:
        fits = (p <= lim["points"] - points) & (w <= lim["tough"] - wounds) & (copies[unit] < cap)
        if heroes >= lim["heroes"]:
            fits &= ~hero
        if len(ids) - heroes >= lim["units"]:
            fits &= hero
        at = np.nonzero(fits)[0]
        if not len(at):
            return ids
        k = at[(chance[at] + dice.gumbel(size=len(at))).argmax()]
        ids.append(int(pool[k]))
        points, wounds, heroes = points + p[k], wounds + w[k], heroes + hero[k]
        copies[unit[k]] += 1


def join(B, ids, chance, rnd, placed=()):
    """Puts Heroes into random squads with room, each with this chance. `placed`: {Hero: squad} already."""
    code = [(i, dict(placed).get(n)) for n, i in enumerate(ids)]
    taken = set(dict(placed).values())
    for n, i in enumerate(ids):
        if code[n][1] is None and B.joins[i] and rnd.random() < chance:
            hosts = [m for m, h in enumerate(ids) if 1 < B.models[h] < 32 and not B.hero[h] and m not in taken
                     and B.points[h] + B.points[i] <= B.lim["largest"]]
            if hosts:
                taken.add(m := rnd.choice(hosts))
                code[n] = (i, m)
    return tuple(code)


def key(code):
    return tuple(sorted((i, -1 if h is None else code[h][0]) for i, h in code))


def draw(B, faction, liking, parents, tries, rnd, dice, banned=(), swap=False):
    """Legal lists of a faction: changed copies of `parents`, and new ones. `swap`: only other loadouts in the copies."""
    pool, out = B.pool[faction], {}
    if len(banned):
        pool = pool[~np.isin(B.unit[pool], banned)]
        parents = [p for p in parents if not any(B.unit[i] in banned for i, _ in p)]
    full = B.lim["points"] / 2000
    for _ in range(tries):
        ids, hosts = [], {}                               # hosts: where the Heroes of the copied list are
        if parents and (swap or rnd.random() < 0.65):
            code = rnd.choice(parents)
            ids, hosts = [i for i, _ in code], {n: h for n, (_, h) in enumerate(code) if h is not None}
        spare = B.lim["points"] - B.points[ids].sum()
        if swap and ids:
            for n in rnd.sample(range(len(ids)), min(len(ids), rnd.choice((1, 1, 2, 2, 3)))):
                other = pool[(B.unit[pool] == B.unit[ids[n]]) & (B.points[pool] <= B.points[ids[n]] + spare) & (pool != ids[n])]
                if len(other):
                    i = int(other[(liking[other] / rnd.choice((0.5, 1, 2)) + 1.5 * (other >= B.base) + dice.gumbel(size=len(other))).argmax()])
                    spare += B.points[ids[n]] - B.points[i]
                    ids[n] = i
        elif ids:
            gone = set(rnd.sample(range(len(ids)), min(len(ids), rnd.choice((1, 1, 2, 2, 3, 4)))))
            left = [n for n in range(len(ids)) if n not in gone]
            hosts = {left.index(n): left.index(h) for n, h in hosts.items() if n not in gone and h not in gone}
            ids = [ids[n] for n in left]
        if rnd.random() < 0.2:
            hosts = {}
        size = rnd.choice((90, 130, 180, 250, 350)) * full ** 0.5
        if not swap or spare >= 50:
            ids = fill(B, ids, pool, liking[pool] / rnd.choice((0.5, 1, 2)), size, dice)
        if not ids or B.points[ids].sum() < 0.925 * B.lim["points"]:
            continue
        for chance in (rnd.choice((0, 0, 0.5)), 1):       # with too many units, Heroes must join
            code = join(B, ids, chance, rnd, hosts)
            if not ba.problems(B.army(code), B.lim):
                out[key(code)] = code
                break
    return out


# --- Games -------------------------------------------------------------------

def play(exe, B, codes, foes, games, seed, wins=False):
    """Result of every list (rows) against every opponent (columns): win % (draws count half), or with
    --aim margin 50 and LEAD per objective ahead. `wins`: win % whatever the aim."""
    margin = B.margin and not wins
    texts = [text_list(B, c, str(n)) for n, c in enumerate(codes)] + [text_list(B, c, f"foe {n}") for n, c in enumerate(foes)]
    out = np.zeros((len(codes), len(foes)))
    pairs = [(a, len(codes) + b) for a in range(len(codes)) for b in range(len(foes))]
    for start in range(0, len(pairs), 24000):
        for r in ag.play(exe, texts, pairs[start:start + 24000], games, seed + start // 24000,
                         options=["--tie-points"] if margin else ())[0]:
            out[int(r[0]), int(r[1]) - len(codes)] = (50 + LEAD * (r[6] - r[7] + r[10] / B.lim["points"]) if margin
                                                      else 100 * (r[3] + r[5] / 2) / r[2])
    return out


def text_list(B, code, name):
    army = B.army(code)
    return ba.as_text_list(name, army[0][0]["faction"], army)


def record(state, codes, results, games):
    """Adds results against the panel to the state."""
    new = []
    for c in codes:
        if key(c) not in state["index"]:
            state["index"][key(c)] = len(state["codes"])
            state["codes"].append(c)
            new.append(c)
    if new:
        empty = np.zeros((len(new), state["played"].shape[1]))
        state["played"], state["won"] = np.vstack([state["played"], empty]), np.vstack([state["won"], empty])
    at = [state["index"][key(c)] for c in codes]
    state["played"][at, -1] += games * results.shape[1]
    state["won"][at, -1] += games * results.sum(1)


# --- The search --------------------------------------------------------------

def core(B, code):
    """The unit a list spends most points on."""
    points = Counter()
    for i, _ in code:
        points[int(B.unit[i])] += B.points[i]
    return max(points, key=lambda u: (points[u], -u))


def best_first(B, state, estimate, of=lambda B, code: B.faction[code[0][0]], among=None):
    """{group: list numbers, best first}, by default per faction."""
    groups = defaultdict(list)
    for i in np.argsort(-estimate, kind="stable"):
        if among is None or i in among:
            groups[of(B, state["codes"][i])].append(int(i))
    return groups


def different(B, codes, order, count, most, seen=()):
    """The first `count` of `order` that differ in their units, at most `most` of a faction."""
    out, seen, of = [], set(seen), Counter()
    for i in order:
        f, units = B.faction[codes[i][0][0]], units_of(B, codes[i])
        if len(out) < count and of[f] < most and units not in seen:
            seen.add(units)
            of[f] += 1
            out.append(i)
    return out


def units_of(B, code):
    return tuple(sorted(B.unit[i] for i, _ in code))


def hardest_mix(games, won, dice):
    """How often to play each list of the archive so that no other one of it wins more than half of the
    games against you. The results have luck in them, so this is the average over 30 versions of them
    with other luck; a part goes to all lists that do about as well."""
    n = len(games)
    p = won / np.maximum(games, 1) - 50
    luck = dice.normal(size=(30, n, n)) * np.sqrt(DICE / np.maximum(games, 1))
    p = p + np.triu(luck, 1) - np.triu(luck, 1).transpose(0, 2, 1)
    p[:, range(n), range(n)] = 0
    regret, total = np.ones((30, n)), np.zeros((30, n))
    for step in range(3000):
        q = regret / np.maximum(regret.sum(1, keepdims=True), 1e-12)
        total += q * step
        gain = np.einsum("kij,kj->ki", p, q)
        regret = np.maximum(regret + gain, 0)
        regret[regret.sum(1) <= 0] = 1
    mix = (total / total.sum(1, keepdims=True)).mean(0)
    near = (won / np.maximum(games, 1)) @ mix
    near = (near >= near.max() - 5).astype(float)
    return 0.85 * mix + 0.15 * near / near.sum()


def enroll(B, state, exe, codes, games, seed):
    """Lists join the archive: they play all that are in it, and the mix and the panel are made anew."""
    old = state["archive"]
    everyone = old + [c for c in codes if key(c) not in {key(o) for o in old}]
    n, new = len(everyone), len(everyone) - len(old)
    if not new:
        return 0
    played, won = np.zeros((n, n)), np.zeros((n, n))
    played[:len(old), :len(old)], won[:len(old), :len(old)] = state["duels"]
    result = play(exe, B, everyone[len(old):], everyone, games, seed)
    for a in range(new):
        for b in range(n):
            if a + len(old) != b:
                played[a + len(old), b] += games
                played[b, a + len(old)] += games
                won[a + len(old), b] += games * result[a, b]
                won[b, a + len(old)] += games * (100 - result[a, b])
    state["games"] += games * result.size
    state["archive"], state["duels"] = everyone, (played, won)
    state["mix"] = mix = hardest_mix(played, won, np.random.default_rng([seed, 7]))
    slots = np.floor(mix * SLOTS).astype(int)
    for i in np.argsort(-(mix * SLOTS - slots), kind="stable")[:SLOTS - slots.sum()]:
        slots[i] += 1
    state["panels"].append([c for c, many in zip(everyone, slots) for _ in range(many)])
    empty = np.zeros((len(state["codes"]), 1))
    state["played"], state["won"] = np.hstack([state["played"], empty]), np.hstack([state["won"], empty])
    return new


def against_mix(state):
    """Win % of every list of the archive against the mix."""
    played, won = state["duels"]
    return (np.where(played > 0, won / np.maximum(played, 1), 50)) @ state["mix"]


def open_archive(B, state, exe, args, seed):
    """The first archive: the leaders, the best lists of the best factions, and lists of other searches."""
    estimate, codes = Model(B, state).estimate(), state["codes"]
    order = np.argsort(-estimate, kind="stable").tolist()
    first = different(B, codes, order, 12, 4)
    first += [some[0] for some in list(best_first(B, state, estimate).values())[:12]]
    state["archive"], state["duels"] = [], (np.zeros((0, 0)), np.zeros((0, 0)))
    enroll(B, state, exe, [codes[i] for i in dict.fromkeys(first)] + state.pop("rivals", []), share_of(args, 40), seed)


def share_of(args, games):
    """Games for the checks: fewer in a small search."""
    return max(1, round(games * min(1, args.lists / 600)))


def hunt(B, state, exe, args, seed):
    """Do the best new lists beat the mix? Those that do join the archive."""
    estimate, codes, panel = Model(B, state).estimate(), state["codes"], state["panels"][-1]
    inside = {key(c) for c in state["archive"]}
    order = [i for i in np.argsort(-estimate, kind="stable").tolist() if key(codes[i]) not in inside]
    some = different(B, codes, order, 12, 5)
    some += [v[0] for v in list(best_first(B, state, estimate, among=set(order)).values())[:6]]
    some = [codes[i] for i in dict.fromkeys(some)]
    found = dict(best=float("nan"), margin=float("nan"), faction="", added=0)
    if some:
        games = share_of(args, 10)
        first = play(exe, B, some, panel, games, seed).mean(1)
        some = [some[i] for i in np.argsort(-first, kind="stable")[:6]]
        again = play(exe, B, some, panel, 4 * games, seed + 20).mean(1)        # new dice: the first ones chose
        state["games"] += (len(first) * games + len(some) * 4 * games) * len(panel)
        luck = math.sqrt(DICE / (4 * games * len(panel)))
        winners = [some[i] for i in np.argsort(-again, kind="stable") if again[i] > 50 + luck][:4]
        # The one that was best the first time: its second result has no luck of being chosen in it
        found = dict(best=float(again[0]), margin=1.96 * luck, faction=B.factions[B.faction[some[0][0][0]]], added=len(winners))
        enroll(B, state, exe, winners, share_of(args, 40), seed + 40)
    state["hunts"].append(found | dict(round=state["round"], archive=len(state["archive"])))


def keep(B, state, every, codes, known):
    """Of the builds after the first `known`, only those that are in a list get a number for good."""
    used = sorted({i for c in codes for i, _ in c if i >= known})
    number_of, builds = {i: known + n for n, i in enumerate(used)}, [B.all[i] for i in used]
    B.drop(known)
    B.add(builds)
    state["extra"] += builds
    every.known |= {(b["faction"], b["head"], b["weapons"]) for b in builds if b["copies"] == 1}
    return [tuple((number_of.get(i, i), h) for i, h in c) for c in codes]


def random_lists(B, state, every, counts, name):
    """Random legal lists, `counts`: {faction: how many}. With --all-builds from all loadouts, otherwise from the tables."""
    rnd, known, out = random.Random(name), len(B.all), []
    dice = np.random.default_rng(rnd.getrandbits(64))
    if every:
        B.add(untried(B, every, list(counts), None, rnd, dice))
        new = {int(u) for u in B.unit[known:]}
        B.use(range(known, len(B.all)), [i for i in range(B.base) if int(B.unit[i]) not in new])
    for f, count in counts.items():
        some = {}
        for _ in range(20):
            if len(some) < count:
                some |= draw(B, f, np.zeros(len(B.all)), [], 2 * count, rnd, dice)
        out += list(some.values())[:count]
    if every:
        out = keep(B, state, every, out, known)
        B.use(range(B.base, known))
    return out


def set_field(B, state, every, args, field, name):
    """New opponents: one list of every faction, and with --aim minimum more of those that the best lists do badly against."""
    pull, more = state.get("pull", {}), Counter()
    total = sum(pull.values())
    if total:
        share = {f: EXTRA * x / total for f, x in pull.items()}
        more = Counter({f: int(x) for f, x in share.items()})
        for f in sorted(share, key=lambda f: (more[f] - share[f], f))[:EXTRA - sum(more.values())]:
            more[f] += 1
    more = {f: n for f, n in sorted(more.items()) if n}
    if args.against == "random":
        again = random_lists(B, state, every, more, name + " more") if more else []
    else:
        again = [c for c in field for _ in range(more.get(int(B.faction[c[0][0]]), 0))]
    state["field"] = field
    state["panels"].append(field + again)
    empty = np.zeros((len(state["codes"]), 1))
    state["played"], state["won"] = np.hstack([state["played"], empty]), np.hstack([state["won"], empty])


def matchups(B, codes, foes, result, games, lists=False):
    """The results by match-up: the faction of the opponents, or with `lists` every one of them.
    Returns the match-ups, the results (lists x match-ups) and the games in each. A list against itself doesn't count."""
    groups = defaultdict(list)
    for n, c in enumerate(foes):
        groups[key(c) if lists else int(B.faction[c[0][0]])].append(n)
    by = np.full((len(codes), len(groups)), float("nan"))
    for a, c in enumerate(codes):
        for b, some in enumerate(groups.values()):
            if some := [n for n in some if key(foes[n]) != key(c)]:
                by[a, b] = result[a, some].mean()
    return list(groups), by, games * np.array([len(v) for v in groups.values()])


def standing(args, average, by, games):
    """What the lists are ranked by: the average, but with --aim minimum a list with match-ups below it
    (more than dice can explain) comes after all without, the one that misses it by least first."""
    if args.aim != "minimum":
        return average
    short = np.nansum(np.maximum(0, args.minimum - 1.96 * np.sqrt(DICE / games) - by), axis=1)
    return np.where(short > 0, -short, average)


def renew(B, state, exe, args, every, seed):
    """Without an archive: new opponents, and is there a better list than four rounds ago?"""
    estimate, codes = Model(B, state).estimate(), state["codes"]
    if args.against == "random":
        field = random_lists(B, state, every, {f: 1 for f in range(len(B.factions))}, f"{seed} field")
    else:
        best = {int(f): codes[v[0]] for f, v in best_first(B, state, estimate).items()}
        field = [best.get(int(B.faction[c[0][0]]), c) for c in state["field"]]
    old = state.get("champion")
    some = [codes[i] for i in different(B, codes, np.argsort(-estimate, kind="stable").tolist(), 12, 5)]
    some = [old] * bool(old) + [c for c in some if not old or key(c) != key(old)]
    games = share_of(args, 10)
    result = play(exe, B, some, field, games, seed)
    _, by, n = matchups(B, some, field, result, games)
    order = np.argsort(-standing(args, result.mean(1), by, n), kind="stable").tolist()
    some = [some[i] for i in sorted(order[:6] + [0] * (bool(old) and 0 not in order[:6]))]
    again = play(exe, B, some, field, 4 * games, seed + 20)                   # new dice: the first ones chose
    state["games"] += result.size * games + again.size * 4 * games
    groups, by, n = matchups(B, some, field, again, 4 * games)
    value, average = standing(args, again.mean(1), by, n), again.mean(1)
    order = np.argsort(-value, kind="stable")
    luck = math.sqrt(DICE / again.shape[1] / (4 * games))
    top = int(order[0])
    better = not old or value[top] > value[0] + 1.96 * math.sqrt(2) * luck
    if better:
        state["champion"] = some[top]
    if args.aim == "minimum":
        short = np.nan_to_num(np.maximum(0, args.minimum - by[order[:3]])).mean(0)
        pull = state.get("pull", {})
        state["pull"] = {f: x for f, now in zip(groups, short) if (x := 0.5 * pull.get(f, 0) + float(now)) > 0.5}
    set_field(B, state, every, args, field, f"{seed} field")
    state["hunts"].append(dict(best=float(average[top]), margin=1.96 * luck, faction=B.factions[B.faction[some[top][0][0]]], added=int(better),
                               round=state["round"], archive=""))


def starting_state(B, seed):
    """The first opponents: the best list of every faction by the duels alone."""
    rnd, panel = random.Random(f"{seed} panel"), []
    for f in range(len(B.factions)):
        pool = [b | {"_n": int(i)} for i in B.pool[f] if i < B.base for b in (B.all[i],)]
        army = next((a for shape in ba.SHAPES[::-1] if (a := ba.make_list([], pool, "winning", shape, B.lim, rnd, 25))), None)
        if army:
            panel.append(tuple((b["_n"], h) for b, h in army))
    if len(panel) < 1 or sum(len(p) for p in B.pool) < 2:
        sys.exit("Not enough builds for legal lists.")
    return dict(version=VERSION, round=0, codes=[], index={}, played=np.zeros((0, 1)), won=np.zeros((0, 1)), panels=[panel], first=panel,
                mid=None, spread=None, history=[], hunts=[], lanes={}, games=0, random_traits=None)


def one_round(B, state, exe, args, searched, every=None):
    """Plays one round. `searched`: the factions that get new lists. `every`: all legal loadouts."""
    number = state["round"] + 1
    rnd = random.Random(f"{args.seed} {number}")
    dice = np.random.default_rng([args.seed, number])
    seed = args.seed * 1_000_000 + number * 1000
    B.warm = None
    codes, panel, wanted = state["codes"], state["panels"][-1], args.lists
    hunts = [h["added"] for h in state["hunts"]]
    stale = len(hunts) >= STALE and not any(hunts[-STALE:])
    shares = dict(main=0.40, expedition=0.40, random=0.20) if stale else dict(main=0.70, expedition=0.22, random=0.08)
    if every:                                             # some of it changes only loadouts
        shares = dict(shares, main=shares["main"] - (0.10 if stale else 0.25), gear=0.20 if stale else 0.25)
        if stale:
            shares["expedition"] = 0.30
    known_builds = len(B.all)

    # 1. Draw lists, and let the models pick
    if number == 1 or not codes:
        new = {}
        if every:
            B.add(untried(B, every, searched, None, rnd, dice))
            B.use(range(B.base, len(B.all)))
        for f in searched:
            new |= draw(B, f, np.zeros(len(B.all)), [], 2 * max(2, wanted // len(searched)), rnd, dice)
        new = list(new.values())
        rnd.shuffle(new)
        new = new[:wanted]
        state["mid"], state["spread"] = (t := B.traits(new)).mean(0), t.std(0) + 1e-6
        state["random_traits"] = {f: t[[B.faction[c[0][0]] == f for c in new]].mean(0) for f in searched if any(B.faction[c[0][0]] == f for c in new)}
        lanes = ["random"] * len(new)
    else:
        whole = Model(B, state)
        estimate = whole.estimate()
        leaders = best_first(B, state, estimate)
        cores = best_first(B, state, estimate, lambda B, c: (int(B.faction[c[0][0]]), core(B, c)))
        kept, niches = state.get("archive", []), defaultdict(list)
        ahead = {f: estimate[v[0]] for f, v in leaders.items()}
        promising = sorted(searched, key=lambda f: -ahead.get(f, 0))[:PROMISING]
        behind = {f for f in searched if ahead.get(f, 0) < max(ahead.values()) - 15}
        if args.even:                                     # every faction alike
            promising, behind = [], set()
        for (f, _), some in cores.items():
            niches[f].append(codes[some[0]])              # the best list around every main unit
        if B.gear:                                        # loadouts of strong lists stay in use, and new ones come
            strong = [i for f in searched for i in leaders.get(f, [])[:12]] + [i for trip in state["lanes"].values() for i in trip["lists"]]
            good = {i for n in strong for i, _ in codes[n]} | {i for some in [*niches.values(), kept] for c in some for i, _ in c}
            if every:
                B.add(untried(B, every, searched, whole, rnd, dice))
            B.use(good | set(range(known_builds, len(B.all))))
        models = [Model(B, state, dice) for _ in range(MODELS)]
        spread = [m.builds.std() + 1e-9 for m in models]
        new = []
        known = set(state["index"])
        tries = max(20, 12 * wanted // len(searched))
        for lane, share in shares.items():
            found = []                                    # (score, code)
            for f in searched:
                m = models[(f + number) % MODELS]
                liking = m.builds / spread[(f + number) % MODELS]
                banned = ()
                if lane in ("main", "gear"):
                    best = [codes[i] for i in leaders.get(f, [])[:12]]
                    parents = best + niches[f][:12] + [c for c in kept if B.faction[c[0][0]] == f]
                elif lane == "expedition":
                    trip = state["lanes"].get(f)
                    if not trip or number - trip["since"] >= EXPEDITION:
                        trip = state["lanes"][f] = new_expedition(B, state, leaders.get(f, []), number, rnd)
                    banned = trip["banned"]
                    own = sorted(trip["lists"], key=lambda i: -estimate[i])[:8]
                    parents = [codes[i] for i in own]
                else:
                    liking, parents = np.zeros(len(B.all)), []
                some = [c for k, c in draw(B, f, liking, parents, max(6, int(tries * share * (3 if args.even else 8 if f in promising and lane != "random" else 1))), rnd, dice, banned, lane == "gear").items() if k not in known]
                if some:
                    score = m.predict(some) if lane != "random" else dice.random(len(some))
                    found += list(zip(score.tolist(), some))
            picked = pick(B, found, max(1, round(wanted * share)), len(searched), lane, behind, args.even)
            known |= {key(c) for c in picked}
            new += [(lane, c) for c in picked]
        new, lanes = [c for _, c in new], [lane for lane, _ in new]
    if len(B.all) > known_builds:
        new = keep(B, state, every, new, known_builds)
        B.use(range(known_builds, len(B.all)))
    lane_of = {key(c): int(B.faction[c[0][0]]) for lane, c in zip(lanes, new) if lane == "expedition"}
    if args.against != "top":                             # the lists of other searches are tried like the new ones
        known = set(state["index"]) | {key(c) for c in new}
        new += list({key(c): c for c in state.pop("rivals", []) if key(c) not in known}.values())
    # 2. Half of the panel first, then the better half of the lists plays the rest
    order = list(range(len(panel)))
    rnd.shuffle(order)
    half = max(1, len(panel) // 2)
    some = [panel[i] for i in order[:half]]
    first = play(exe, B, new, some, 1, seed)
    record(state, new, first, 1)
    state["games"] += first.size
    estimate = Model(B, state).estimate()
    ranked = sorted(new, key=lambda c: -estimate[state["index"][key(c)]])
    if args.even:                                         # the better half of every faction's lists
        place, of = {}, Counter()
        for c in ranked:
            f = B.faction[c[0][0]]
            place[key(c)] = of[f]
            of[f] += 1
        ranked.sort(key=lambda c: (place[key(c)] + 0.5) / of[B.faction[c[0][0]]])
    better = ranked[:len(ranked) // 2]
    rest = [panel[i] for i in order[half:]]
    if better and rest:
        more = play(exe, B, better, rest, 1, seed + 100)
        record(state, better, more, 1)
        state["games"] += more.size
    for k, f in lane_of.items():
        state["lanes"][f]["lists"].append(state["index"][k])
    # 3. The best lists, and the best of every faction and expedition, prove it
    for again in range(2):
        estimate = Model(B, state).estimate()
        played = state["played"][:, -1]
        top = [int(i) for i in np.argsort(-estimate, kind="stable") if played[i] < 20 * len(panel)][:max(2, wanted // 20)]
        if again:
            top += [i for f, v in best_first(B, state, estimate).items() if f in searched for i in v[:2 if args.even else 1]]
            top += [max(state["lanes"][f]["lists"], key=lambda i: estimate[i]) for f in searched if state["lanes"].get(f, {}).get("lists")]
            top = [i for i in top if played[i] < 12 * len(panel)]
        top = [state["codes"][i] for i in dict.fromkeys(top)]
        if not top:
            continue
        proof = play(exe, B, top, panel, 4, seed + 200 + 100 * again)
        record(state, top, proof, 4)
        state["games"] += 4 * proof.size

    # How far it got: the ten best lists in new games against the same opponents
    estimate = Model(B, state).estimate()
    ten = [state["codes"][int(i)] for i in np.argsort(-estimate, kind="stable")[:10]]
    check = play(exe, B, ten, panel, 4, seed + 500)
    record(state, ten, check, 4)
    state["games"] += 4 * check.size
    names = Counter(B.factions[B.faction[c[0][0]]] for c in ten)
    state["round"] = number
    state["history"].append(dict(round=number, panel=len(state["panels"]), lists=len(state["codes"]), games=state["games"], top="archive" in state,
                                 leaders=check.mean(), against=args.against, factions=", ".join(f"{n} {f}" for f, n in names.most_common()), exploring=stale))
    if number % HUNT == 0:
        if args.against != "top":
            renew(B, state, exe, args, every, seed + 600)
        elif "archive" in state:
            hunt(B, state, exe, args, seed + 600)
        else:
            open_archive(B, state, exe, args, seed + 600)


def pick(B, found, wanted, factions, lane, behind=(), even=False):
    """The best-scored lists: a share for every faction first (less for those far behind), and no crowd of near copies."""
    found.sort(key=lambda x: -x[0])
    out, taken, of, same = [], set(), Counter(), Counter()
    least = max(1, wanted // factions) if even or lane in ("expedition", "random") else max(1, wanted // (2.5 * factions))
    for most in (least, least + 1 if even else max(least, wanted / 5 if factions > 8 else wanted), wanted):
        for n, (_, c) in enumerate(found):
            f, units = B.faction[c[0][0]], tuple(sorted(B.unit[i] for i, _ in c))
            if len(out) >= wanted:
                return out
            if n not in taken and of[f] < (max(1, most / 4) if most == least and f in behind else most) and same[units] < (12 if lane == "gear" else 4):
                taken.add(n)
                out.append(c)
                of[f] += 1
                same[units] += 1
    return out


def new_expedition(B, state, leaders, number, rnd):
    """Some of the units that the faction's best list spends most on are off limits."""
    points = Counter()
    for i, _ in state["codes"][leaders[0]] if leaders else ():
        points[int(B.unit[i])] += B.points[i]
    main = [u for u, _ in points.most_common(3)]
    banned = rnd.sample(main, min(len(main), rnd.choice((1, 1, 2))))
    if leaders and len(set(B.unit[B.pool[B.faction[state["codes"][leaders[0]][0][0]]]].tolist())) - len(banned) < 5:
        banned = []                                       # too few units left
    return dict(since=number, banned=banned, lists=[])


# --- Reports -----------------------------------------------------------------

def shown(args, x, digits=1):
    """A result as the reports give it: win %, or with --aim margin objectives ahead."""
    return f"{(x - 50) / LEAD:+.2f}" if args.aim == "margin" else f"{x:.{digits}f}"


def final(B, state, exe, args, every=None):
    """New games for the best list of every faction and the leaders, and the tables."""
    model = Model(B, state)
    if not state["played"][:, -1].any():                  # the panel has just changed: go by the last one
        old = state | dict(played=state["played"][:, :-1], won=state["won"][:, :-1])
        model = Model(B, old)
    estimate, codes = model.estimate(), state["codes"]
    groups = best_first(B, state, estimate)
    order = [int(i) for i in np.argsort(-estimate, kind="stable")]
    top = state.get("archive") or []
    panel = state["panels"][-1]
    seed = args.seed * 1_000_000 + 900_000_000 + state["round"] * 1000
    # 1. A knock-out against the mix: with every step fewer lists and more games, and only the last step counts
    near = [codes[i] for i in different(B, codes, order, 12 if top else 20, 5)] + [c for c in (state.get("champion"),) if c]
    near += [top[i] for i in (np.argsort(-against_mix(state), kind="stable")[:16] if top else ())]
    left = list({key(c): c for c in near}.values())
    versus_field = args.against != "top"
    if versus_field:
        panel = state["field"]
        if args.against == "random":                      # lists that none of them has met
            panel = random_lists(B, state, every, {f: 2 for f in range(len(B.factions))}, f"{seed} field")
    print(f"Knock-out between the {len(left)} best lists", flush=True)
    mixed = {}                                            # {list: (result, margin, standing, by match-up, match-ups clearly below the minimum)} from its last step
    for step, (most, many) in enumerate(((10, 10), (4, 40), (0, 320 if args.aim == "minimum" else 160))):
        many = share_of(args, many / (2 if args.against == "random" else 1))
        result = play(exe, B, left, panel, many, seed + 100 * step)
        meet, by, n = matchups(B, left, panel, result, many, not versus_field)
        result = result.mean(1)
        value = standing(args, result, by, n)
        under = (by < args.minimum - 1.96 * np.sqrt(DICE / n)).sum(1)
        for c, x, v, each, u in zip(left, result, value, by, under):
            mixed[key(c)] = (float(x), 196 * math.sqrt(DICE / 1e4 / (many * len(panel))), float(v), each, int(u))
        left = [left[i] for i in np.argsort(-value, kind="stable")[:most]]
        if step == 0:
            ten = left
        elif step == 1:
            four = {key(c) for c in left}
    ten = sorted(ten, key=lambda c: (key(c) not in four, -mixed[key(c)][2]))
    # 2. They and the best of every faction against an average field
    chosen = ten + [c for some in groups.values() for c in (codes[some[0]],) if key(c) not in {key(t) for t in ten}]
    faced = {key(c) for p in state["panels"] for c in p} | {key(c) for c in chosen}
    judges = []
    for f, some in groups.items():
        cores = set()
        for i in some:
            c = core(B, codes[i])
            if key(codes[i]) not in faced and c not in cores and len(cores) < 2:      # two lists around different units
                cores.add(c)
                judges.append(codes[i])
    # A faction that never got lists of its own (-f) sends its best by the duels, drawn anew
    fresh = starting_state(B, f"{args.seed} final")["first"] if len(groups) < len(B.factions) else []
    judges += [c for c in fresh if B.faction[c[0][0]] not in groups and key(c) not in faced]
    judges = judges or state["first"]
    lists = chosen
    games = 8 if len(judges) >= 40 else 8 * math.ceil(40 / len(judges))
    print(f"Average field: {len(lists)} lists against {len(judges)} that were never on the panel", flush=True)
    result = play(exe, B, lists, judges, games, seed + 300, wins=True)
    win = result.mean(1)
    # The opponents of one faction resemble each other: redraw whole factions for the margin
    of = np.array([B.faction[c[0][0]] for c in judges])
    by = np.array([result[:, of == f].mean(1) for f in sorted(set(of.tolist()))])
    margin = 1.96 * by.std(0, ddof=1) / math.sqrt(len(by)) if len(by) > 1 else np.full(len(lists), float("nan"))
    order = [*range(len(ten)), *sorted(range(len(ten), len(lists)), key=lambda n: -win[n])]
    # 3. The ten against the archive, one by one
    foes = [top[i] for i in np.argsort(-state["mix"], kind="stable")[:20]] if top else ten
    versus = None if versus_field else play(exe, B, ten, foes, share_of(args, 100), seed + 500)
    names, rows, numbers = {}, [], Counter()
    traits = B.traits(lists)

    def name_of(c):
        faction = B.factions[B.faction[c[0][0]]]
        numbers[faction] += 1
        return f"{faction}, {int(B.points[[i for i, _ in c]].sum())} points, {numbers[faction]}"
    for n in order:
        names[key(lists[n])] = name = name_of(lists[n])
        m, worst = mixed.get(key(lists[n])), ["", ""]
        if versus_field and m and not np.isnan(m[3]).all():
            at = int(np.nanargmin(m[3]))
            worst = [shown(args, m[3][at], 0), B.factions[meet[at]]]
        elif n < len(ten) and not versus_field:
            others = [b for b in range(len(foes)) if key(foes[b]) != key(lists[n])]
            worst = [shown(args, min(versus[n, others]), 0), min(others, key=lambda b: versus[n, b])] if others else worst
        played = int(state["played"][state["index"][key(lists[n])]].sum()) if key(lists[n]) in state["index"] else 0
        rows.append([name, B.factions[B.faction[lists[n][0][0]]], *([shown(args, m[0]), f"{m[1] / LEAD:.2f}" if args.aim == "margin" else f"{m[1]:.1f}"] if m else ["", ""]), f"{win[n]:.1f}", f"{margin[n]:.1f}",
                     *worst, *([m[4] if m else ""] if args.aim == "minimum" else []), played] + [f"{x:.1f}" for x in traits[n]] + [sum(i >= B.base for i, _ in lists[n])])
    for c in top:
        if key(c) not in names:
            names[key(c)] = name_of(c)
    for row in rows:
        if row[7] != "" and not versus_field:
            row[7] = names[key(foes[row[7]])]
    out, what = args.output, "objectives ahead" if args.aim == "margin" else "win %"
    ag.write_csv(f"{out}_lists.csv", ["list", "faction", f"{what} against {AGAINST[args.against]}", "+- (dice)", "win % against an average field", "+- (other factions)",
                                      f"{what} in its worst match-up", "worst match-up"]
                 + [f"match-ups clearly under {args.minimum:g}%"] * (args.aim == "minimum") + ["games in the search"]
                 + list(TRAITS) + ["loadouts from outside the tables"], rows)
    if top:
        with open(f"{out}_top_lists.txt", "w", encoding="utf-8") as f:
            for i in np.argsort(-state["mix"], kind="stable"):
                write_list(f, B, top[i], names[key(top[i])])
    with open(f"{out}_lists.txt", "w", encoding="utf-8") as f:
        for n in order:
            write_list(f, B, lists[n], names[key(lists[n])])
    if versus_field:
        ag.write_csv(f"{out}_matchups.csv", [f"{what} against {'random lists' if args.against == 'random' else 'the best list'} of"] + [names[key(c)] for c in ten],
                     [[B.factions[f]] + ["" if np.isnan(x := mixed[key(t)][3][b]) else shown(args, x, 0) for t in ten] for b, f in enumerate(meet)])
    else:
        ag.write_csv(f"{out}_matchups.csv", [f"{what} of the row against", "share of the mix %"] + [names[key(c)] for c in ten],
                     [[names[key(c)], f"{100 * state['mix'][[key(t) for t in top].index(key(c))]:.0f}" if top else ""]
                      + ["" if key(t) == key(c) else shown(args, 100 - versus[a, b], 0) for a, t in enumerate(ten)] for b, c in enumerate(foes)])
    # The shape: the best list of each faction against random ones of it, and what the model says a step is worth
    pairs = [(state["random_traits"][f], B.traits([codes[some[0]]])[0]) for f, some in groups.items() if f in state["random_traits"]]
    before, after = np.array([p[0] for p in pairs]), np.array([p[1] for p in pairs])
    effect = model.x[-2 * len(TRAITS):-len(TRAITS)]
    ag.write_csv(f"{out}_shape.csv", ["trait", "random list", "best list", "factions where it went up", "factions where it went down",
                                      "one step", f"{what} added per step, units being equal"],
                 [[t, f"{before[:, n].mean():.2f}", f"{after[:, n].mean():.2f}", int((after[:, n] > before[:, n] + 1e-9).sum()),
                   int((after[:, n] < before[:, n] - 1e-9).sum()), f"{state['spread'][n]:.2f}", f"{effect[n] / (LEAD if args.aim == 'margin' else 1):+.2f}"] for n, t in enumerate(TRAITS)])
    hunts = {h["round"]: h for h in state["hunts"]}
    ag.write_csv(f"{out}_rounds.csv", ["round", "lists tried so far", "games so far", f"{what} of the ten best", "against", "their factions", "explored more",
                                       f"hunt: best new list against the mix, {what}" if not versus_field else f"check: best list, {what}", "+-", "its faction", "lists that joined the archive" if not versus_field else "better than the last check (1: yes)", "lists in the archive"],
                 [[h["round"], h["lists"], h["games"], shown(args, h["leaders"]), AGAINST[h["against"]] if versus_field else "the mix" if h.get("top") else "the first opponents", h["factions"],
                   "yes" if h["exploring"] else ""]
                  + ([shown(args, x["best"]), f"{x['margin'] / LEAD:.2f}" if args.aim == "margin" else f"{x['margin']:.1f}", x["faction"], x["added"], x["archive"]] if (x := hunts.get(h["round"])) else [""] * 5)
                  for h in state["history"]])
    print(f"\nBest lists:  {what} against {AGAINST[args.against]} | win % against an average field | {what} in the worst match-up"
          + f" | match-ups clearly under {args.minimum:g}%" * (args.aim == "minimum"))
    for row in rows[:len(ten)]:
        print(f"  {row[2]:>5} +-{row[3]} | {row[4]:>5} | {row[6]:>3}{f' | {row[8]:>2}' if args.aim == 'minimum' else ''}  {row[0]}  (worst: {row[7]})")
    if args.aim == "minimum" and not any(mixed[key(c)][2] >= 0 for c in ten):
        print(f"None of them reaches {args.minimum:g}% in every match-up. The first ones miss it by least.")
    if len(state["hunts"]) >= STALE and not any(h["added"] for h in state["hunts"][-STALE:]):
        if versus_field:
            print(f"The last {STALE} checks found no better list: this search is probably done. To be surer, start others with other seeds and output names.")
            return
        print(f"The last {STALE} hunts found no list that beats the mix: this search is probably done. To be surer, start others with other seeds "
              "and output names, and give their _top_lists.txt files to this one (--rivals).")


def write_list(f, B, code, name):
    f.write(f"== {name}\n")
    for u in text_list(B, code, "")["units"]:
        f.write(f"{'+ ' if u['joined'] else ''}{u['head']}\n{u['weapons']}\n")
    f.write("\n")


def read_rivals(B, state, paths):
    """Lists of other searches as codes. Their loadouts may be new to this one."""
    number = {(b["faction"], b["head"], b["weapons"]): i for i, b in enumerate(B.all)}
    out, points, skipped = [], B.lim["points"], 0
    for l in ag.read_lists(paths):
        code, host, fresh = [], None, []
        for u in l["units"]:
            loadout = (l["faction"], u["head"], u["weapons"])
            b = ba.make_build(*loadout)
            if (l["faction"], b and b["unit"]) not in B.number:
                break
            if loadout not in number:
                number[loadout] = len(B.all) + len(fresh)
                fresh.append(b)
            if not u["joined"]:
                host = len(code)
            code.append((number[loadout], host if u["joined"] else None))
        else:
            B.add(fresh)
            if not ba.problems(B.army(code), B.lim) and B.points[[i for i, _ in code]].sum() > 0.9 * points:
                out.append(tuple(code))
                state["extra"] += fresh
                continue
            B.drop(len(B.all) - len(fresh))
        for b in fresh:
            del number[b["faction"], b["head"], b["weapons"]]
        skipped += 1
    if skipped:
        print(f"{skipped} lists of --rivals were left out: not legal at {points} points, or units that the tables don't have", flush=True)
    return out


def save(state, path):
    partial = path.with_suffix(".tmp")
    with open(partial, "wb") as f:           # written aside first, so that stopping here leaves the old one whole
        pickle.dump(state, f)
    partial.replace(path)


def search(args):
    exe, lim = ag.find_program(args.bin), ba.limits(args.size)
    books = ba.read_builds(args.builds, lim)
    B = Builds(books, lim)
    B.margin = args.aim == "margin"
    unknown = [f for f in args.faction or () if f not in B.factions]
    if unknown:
        sys.exit(f"No builds for {', '.join(unknown)}. Factions: {', '.join(B.factions)}")
    searched = [B.factions.index(f) for f in args.faction] if args.faction else list(range(len(B.factions)))
    path = Path(f"{args.output}_progress.pkl")
    every = AllBuilds(args.all_builds, B) if args.all_builds else None
    settings = (args.size, args.seed, [(b["faction"], b["head"], b["weapons"], b["copies"]) for b in B.all])
    state = None
    if path.exists() and not args.fresh:
        with open(path, "rb") as f:
            state = pickle.load(f)
        if state.get("version") != VERSION or state["settings"] != settings:
            sys.exit(f"{path} is from a search with another seed, other builds or an older version. Use another output name, or --fresh to replace it.")
        extra = state.setdefault("extra", [])             # loadouts from --all-builds that have been played
        for b in extra:
            B.meet((b["faction"], b["unit"]))
        B.add(extra)
        B.use(range(B.base, len(B.all)))
        if every:
            every.known |= {(b["faction"], b["head"], b["weapons"]) for b in extra if b["copies"] == 1}
        print(f"{args.size} points: going on after round {state['round']} ({state['games']:,} games so far)", flush=True)
    else:
        state = starting_state(B, args.seed) | dict(settings=settings, extra=[])
        print(f"{args.size} points: a new search with {len(B.all):,} builds of {len(B.factions)} factions", flush=True)
    if every:
        print(f"Any of {sum(map(len, every.at.values())):,} legal loadouts may be used", flush=True)
    state.setdefault("hunts", [])
    if args.against != "top" and "field" not in state:    # a new search: its first opponents
        field = state["panels"].pop()
        state["played"], state["won"] = np.zeros((0, 0)), np.zeros((0, 0))
        if args.against == "random":
            B.gear = bool(every)
            field = state["first"] = random_lists(B, state, every, {f: 1 for f in range(len(B.factions))}, f"{args.seed} field")
        set_field(B, state, every, args, field, f"{args.seed} field")
    checks = args.seed * 1_000_000 + 800_000_000 + state["round"] * 1000
    if args.rivals:
        rivals = read_rivals(B, state, args.rivals)
        B.use(range(B.base, len(B.all)))
        if args.against != "top":
            state["rivals"] = state.get("rivals", []) + rivals
            print(f"{len(rivals)} lists of other searches will be tried", flush=True)
        elif "archive" in state:
            new = enroll(B, state, exe, rivals, share_of(args, 40), checks)
            print(f"{new} lists of other searches joined the archive", flush=True)
        else:
            state["rivals"] = state.get("rivals", []) + rivals
    B.gear = bool(every or state["extra"])
    if args.against == "top" and state["round"] >= HUNT and "archive" not in state:  # a search from before there was an archive
        print("Making an archive of the top lists so far", flush=True)
        open_archive(B, state, exe, args, checks + 500)
    began, last = time.time(), state["round"] + args.rounds
    for n in range(1, args.rounds + 1):
        one_round(B, state, exe, args, searched, every)
        save(state, path)
        h = state["history"][-1]
        left = (time.time() - began) / n * (args.rounds - n) / 60
        print(f"Round {h['round']} of {last}: ten best lists {'are' if args.aim == 'margin' else 'win'} {shown(args, h['leaders'])}{' objectives ahead' if args.aim == 'margin' else '%'} "
              f"against {AGAINST[args.against] if args.against != 'top' else 'the mix of top lists' if h['top'] else 'the first opponents'} "
              f"({h['factions']}); {h['lists']:,} lists tried{', exploring more' if h['exploring'] else ''}; about {left:.0f} minutes left", flush=True)
        if state["hunts"] and state["hunts"][-1]["round"] == h["round"]:
            x = state["hunts"][-1]
            score = (f"is {shown(args, x['best'])} +-{x['margin'] / LEAD:.2f} objectives ahead" if args.aim == "margin"
                     else f"wins {x['best']:.1f}% +-{x['margin']:.1f}")
            if args.against == "top":
                print(f"  Hunt: the best new list ({x['faction']}) {score} against the mix; {x['added']} lists joined the archive, now {x['archive']}", flush=True)
            else:
                print(f"  Check: the best list ({x['faction']}) {score} against {AGAINST[args.against]}, "
                      f"{'the first check' if len(state['hunts']) == 1 else 'better than the last one' if x['added'] else 'no better than the last one'}", flush=True)
    if state["codes"]:
        final(B, state, exe, args, every)
        print(f"Wrote {args.output}_lists.txt, _lists.csv, {'_top_lists.txt, ' if args.against == 'top' else ''}_matchups.csv, _shape.csv and _rounds.csv. "
              "Start it again with the same choices and output name to add rounds.\n", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("builds", nargs="+", help=".finalists.tsv tables: finalists and panel")
    ap.add_argument("-o", "--output", default="search", help="prefix of the result files; the same one goes on with that search")
    ap.add_argument("--against", choices=list(AGAINST), default="top", help="who the lists play: the other top lists (default), the best list of every faction, or random legal lists")
    ap.add_argument("--aim", choices=AIMS, default="wins", help="what counts: the win rate (default), the win rate with a --minimum in every match-up, or the margin: "
                                                                  "objectives held more than the enemy, and points destroyed where that is a tie")
    ap.add_argument("--minimum", type=float, default=50, help="for --aim minimum: win %% that a list should have in every match-up (default 50). It may differ between runs")
    ap.add_argument("-p", "--points", type=ba.point_sizes, default=[2000], help="points per army, default 2000; 2000,4000 does both, one after the other")
    ap.add_argument("-r", "--rounds", type=int, default=10, help="rounds to play now, on top of those already played (default 10; 0: only the final check)")
    ap.add_argument("-f", "--faction", action="append", help="new lists only for this faction (repeat for more); the others stay as opponents")
    ap.add_argument("--all-builds", metavar="FILE", help="the .reduced.json file with all legal loadouts: units may use any of them, not only those in the tables")
    ap.add_argument("--rivals", action="append", metavar="FILE", help="lists to beat, for example <output>_top_lists.txt of another search (repeat for more). "
                                                                          "Without --against top: strong lists to start from")
    ap.add_argument("--even", action="store_true", help="the same number of new lists for every faction, instead of more for the strong ones")
    ap.add_argument("--lists", type=int, default=1200, help="new lists per round (default 1200)")
    ap.add_argument("--fresh", action="store_true", help="start over instead of going on")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--bin", type=Path, default=ba.ROOT / "build", help="build folder with army_battles")
    ap.add_argument("-t", "--threads", type=ag.core_count, help="how many cores to use (default all); the results are the same")
    args = ap.parse_args()
    if args.rounds < 0 or args.lists < 10 or args.seed < 0:
        ap.error("--rounds and --seed can't be negative, and --lists must be at least 10")
    if not 0 <= args.minimum <= 100:
        ap.error("--minimum is a win rate from 0 to 100")
    output = args.output + (f"_{args.against}_{args.aim}" if (args.against, args.aim) != ("top", "wins") else "")
    for args.size in args.points:
        args.output = f"{output}_{args.size}" if len(args.points) > 1 else output
        search(args)


if __name__ == "__main__":
    main()

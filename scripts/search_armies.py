#!/usr/bin/env python3
"""Search for the strongest army list, round by round. Start it again to add more rounds.

    python scripts/search_armies.py finalists.tsv panel.tsv -o search --rounds 10
    python scripts/search_armies.py finalists.tsv panel.tsv -o search --rounds 5     (5 more)

The inputs are the .finalists.tsv tables that screen_sim writes, as for build_armies.py.

One round:
1. A model of all games so far says what each unit, loadout and trait of a list (how many units,
   Heroes in squads, range of the guns...) is worth.
2. Thousands of legal lists are drawn and the model picks --lists of them. They play a panel of
   strong lists: half of it first, and the better half of the lists the rest.
3. The best lists of all play more games, so that a lucky one is found out.
Every fourth round the panel is replaced by the best list of every faction, the leaders, and the
lists that beat the leaders.

A search like this can get stuck on the first good kind of list. Against that:
- Part of every round goes to expeditions: they must do without the units the best list of the
  faction leans on, and keep their own best lists for a few rounds before they are compared.
- New lists are changed copies of the best list around every main unit, not only of the leaders.
- Several models, each made from a random share of the evidence, do the picking. Where they
  disagree, more is tried.
- When three rounds bring nothing better, more of each round goes to expeditions and random lists.

At the end the best lists play new games against lists that were never on the panel. Writes
<output>_lists.txt (the best list of every faction and the leaders; army_games.py can play them),
<output>_lists.csv, _matchups.csv (the leaders against each other), _shape.csv (what strong lists
have in common) and _rounds.csv (the progress). The state is kept in <output>_progress.pkl after
every round, so a stopped run loses one round at most. Needs numpy.
"""
import argparse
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
NEW_PANEL = 4               # rounds with the same panel
EXPEDITION = 3              # rounds until an expedition starts over
MODELS = 4
STALE = 3                   # rounds without a better list before exploring more
DICE = 1500.0               # variance of one game's result (0, 50, 100) against a given opponent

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


class Builds:
    """All builds that fit a list, by number, with everything the search needs as arrays."""

    def __init__(self, books, lim):
        self.lim = lim
        self.all = [b for f in sorted(books) for b in books[f] if ba.fits_alone(b, lim)]
        self.factions = sorted({b["faction"] for b in self.all})
        units = sorted({(b["faction"], b["unit"]) for b in self.all})
        number = {u: i for i, u in enumerate(units)}
        self.units = units
        self.unit = np.array([number[b["faction"], b["unit"]] for b in self.all])
        self.faction = np.array([self.factions.index(b["faction"]) for b in self.all])
        self.points, self.wounds, self.models = (np.array([b[k] for b in self.all], float) for k in ("points", "wounds", "models"))
        self.hero, self.joins = (np.array([b[k] for b in self.all]) for k in ("hero", "joins"))
        self.cap = np.array([1 if b["unique"] else lim["copies"] for b in self.all])
        of_unit = np.bincount(self.unit)
        self.even = -0.5 * np.log(of_unit[self.unit])     # a unit with many loadouts isn't picked more often for it
        self.pool = [np.nonzero(self.faction == f)[0] for f in range(len(self.factions))]
        rows = []
        for b in self.all:
            q, d, rules = re.search(r"Q(\d)\+ D(\d)\+ \| \d+pts \| ?(.*)$", b["head"]).groups()
            p = b["points"]
            rows.append([has(rules, "Caster") or has(rules, "Caster Group"), p * ("Aura" in rules)]
                        + [p * has(rules, n) for n in ("Ambush", "Scout", "Transport")] + [p * (has(rules, "Fast") or has(rules, "Very Fast"))]
                        + [p * has(rules, n) for n in ("Flying", "Regeneration")] + list(firepower(b["weapons"], int(q)))
                        + [p * (p >= 0.15 * lim["points"]), p * (p <= 0.065 * lim["points"]), p * int(q), p * int(d)])
        self.parts = np.array(rows, float)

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

    def fit(self, y, w, ridge=20.0):
        """Weighted ridge regression by conjugate gradients. Returns the level and the effects."""
        mean = np.average(y, weights=w)
        b = self.back(w * (y - mean))
        scale = np.concatenate([np.bincount(self.c, self.v ** 2 * w[self.r], self.sparse), (self.dense ** 2).T @ w]) + ridge
        x = np.zeros(self.m)
        r, z = b, b / scale
        p, rz, goal = z, b @ z, 1e-5 * np.linalg.norm(b)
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
        n = played[rows, panel]
        y = won[rows, panel] / n
        w = n / 48 * 0.5 ** (panels - 1 - panel)          # older panels count less
        w = w / (1 + 0.15 * w)
        if share is not None:                             # a random part of the evidence, list by list
            w = w * share.exponential(size=len(codes))[rows] + 1e-9
        X = Rows(B, [codes[i] for i in rows], state["mid"], state["spread"], panels, panel)
        self.B, self.state = B, state
        mean, x = X.fit(y, w)
        self.level = mean + 10 * x[X.wide + panels - 1]
        self.x = np.delete(x, np.s_[X.wide:X.sparse])
        self.builds = self.x[len(B.factions) + B.unit] + 0.6 * self.x[len(B.factions) + len(B.units) + np.arange(len(B.all))]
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


def join(B, ids, chance, rnd):
    """Puts Heroes into random squads with room, each with this chance."""
    code, taken = [(i, None) for i in ids], set()
    for n, i in enumerate(ids):
        if B.joins[i] and rnd.random() < chance:
            hosts = [m for m, h in enumerate(ids) if 1 < B.models[h] < 32 and not B.hero[h] and m not in taken
                     and B.points[h] + B.points[i] <= B.lim["largest"]]
            if hosts:
                taken.add(m := rnd.choice(hosts))
                code[n] = (i, m)
    return tuple(code)


def key(code):
    return tuple(sorted((i, -1 if h is None else code[h][0]) for i, h in code))


def draw(B, faction, liking, parents, tries, rnd, dice, banned=()):
    """Legal lists of a faction: changed copies of `parents`, and new ones."""
    pool, out = B.pool[faction], {}
    if len(banned):
        pool = pool[~np.isin(B.unit[pool], banned)]
        parents = [p for p in parents if not any(B.unit[i] in banned for i, _ in p)]
    full = B.lim["points"] / 2000
    for _ in range(tries):
        ids = []
        if parents and rnd.random() < 0.65:
            ids = [i for i, _ in rnd.choice(parents)]
            for i in rnd.sample(ids, min(len(ids), rnd.choice((1, 1, 2, 2, 3, 4)))):
                ids.remove(i)
        size = rnd.choice((90, 130, 180, 250, 350)) * full ** 0.5
        ids = fill(B, ids, pool, liking[pool] / rnd.choice((0.5, 1, 2)), size, dice)
        if not ids or B.points[ids].sum() < 0.925 * B.lim["points"]:
            continue
        for chance in (rnd.choice((0, 0, 0.5)), 1):       # with too many units, Heroes must join
            code = join(B, ids, chance, rnd)
            if not ba.problems(B.army(code), B.lim):
                out[key(code)] = code
                break
    return out


# --- Games -------------------------------------------------------------------

def play(exe, B, codes, foes, games, seed):
    """Win % (draws count half) of every list (rows) against every opponent (columns)."""
    texts = [text_list(B, c, str(n)) for n, c in enumerate(codes)] + [text_list(B, c, f"foe {n}") for n, c in enumerate(foes)]
    out = np.zeros((len(codes), len(foes)))
    pairs = [(a, len(codes) + b) for a in range(len(codes)) for b in range(len(foes))]
    for start in range(0, len(pairs), 24000):
        for r in ag.play(exe, texts, pairs[start:start + 24000], games, seed + start // 24000)[0]:
            out[int(r[0]), int(r[1]) - len(codes)] = 100 * (r[3] + r[5] / 2) / r[2]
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


def champions(state):
    """The lists that did best against the first opponents in any round, best first. The panel
    changes, and a search that only looks at the newest one forgets lists it had found."""
    return sorted(state["proof"], key=lambda i: (-state["proof"][i][1] / state["proof"][i][0], i))


def starting_state(B, seed):
    """The first opponents: the best list of every faction by the duels alone."""
    rnd, panel = random.Random(f"{seed} panel"), []
    for f in range(len(B.factions)):
        pool = [b | {"_n": int(i)} for i in B.pool[f] for b in (B.all[i],)]
        army = next((a for shape in ba.SHAPES[::-1] if (a := ba.make_list([], pool, "winning", shape, B.lim, rnd, 25))), None)
        if army:
            panel.append(tuple((b["_n"], h) for b, h in army))
    if len(panel) < 1 or sum(len(p) for p in B.pool) < 2:
        sys.exit("Not enough builds for legal lists.")
    return dict(version=VERSION, round=0, codes=[], index={}, played=np.zeros((0, 1)), won=np.zeros((0, 1)), panels=[panel], first=panel,
                mid=None, spread=None, history=[], proof={}, lanes={}, games=0, random_traits=None)


def one_round(B, state, exe, args, searched):
    """Plays one round. `searched`: the factions that get new lists."""
    number = state["round"] + 1
    rnd = random.Random(f"{args.seed} {number}")
    dice = np.random.default_rng([args.seed, number])
    seed = args.seed * 1_000_000 + number * 1000
    codes, panel, wanted = state["codes"], state["panels"][-1], args.lists
    past = [h["leaders"] for h in state["history"]]
    stale = len(past) > STALE and max(past[-STALE:]) < max(past[:-STALE]) + 0.5
    shares = dict(main=0.40, expedition=0.40, random=0.20) if stale else dict(main=0.65, expedition=0.25, random=0.10)

    # 1. Draw lists, and let the models pick
    if number == 1 or not codes:
        new = {}
        for f in searched:
            new |= draw(B, f, np.zeros(len(B.all)), [], 2 * max(2, wanted // len(searched)), rnd, dice)
        new = list(new.values())
        rnd.shuffle(new)
        new = new[:wanted]
        state["mid"], state["spread"] = (t := B.traits(new)).mean(0), t.std(0) + 1e-6
        state["random_traits"] = {f: t[[B.faction[c[0][0]] == f for c in new]].mean(0) for f in searched if any(B.faction[c[0][0]] == f for c in new)}
        lane_of = {}
    else:
        whole = Model(B, state)
        estimate = whole.estimate()
        models = [Model(B, state, dice) for _ in range(MODELS)]
        leaders = best_first(B, state, estimate)
        cores = best_first(B, state, estimate, lambda B, c: (int(B.faction[c[0][0]]), core(B, c)))
        kept, niches = champions(state)[:12], defaultdict(list)
        for (f, _), some in cores.items():
            niches[f].append(codes[some[0]])              # the best list around every main unit
        spread = [m.builds.std() + 1e-9 for m in models]
        new, lane_of = [], {}
        known = set(state["index"])
        tries = max(20, 12 * wanted // len(searched))
        for lane, share in shares.items():
            found = []                                    # (score, code)
            for f in searched:
                m = models[(f + number) % MODELS]
                liking = m.builds / spread[(f + number) % MODELS]
                banned = ()
                if lane == "main":
                    best = [codes[i] for i in leaders.get(f, [])[:12]]
                    parents = best + niches[f][:12] + [codes[i] for i in kept if B.faction[codes[i][0][0]] == f]
                elif lane == "expedition":
                    trip = state["lanes"].get(f)
                    if not trip or number - trip["since"] >= EXPEDITION:
                        trip = state["lanes"][f] = new_expedition(B, state, leaders.get(f, []), number, rnd)
                    banned = trip["banned"]
                    own = sorted(trip["lists"], key=lambda i: -estimate[i])[:8]
                    parents = [codes[i] for i in own]
                else:
                    liking, parents = np.zeros(len(B.all)), []
                some = [c for k, c in draw(B, f, liking, parents, max(6, int(tries * share)), rnd, dice, banned).items() if k not in known]
                if some:
                    score = m.predict(some) if lane != "random" else dice.random(len(some))
                    found += list(zip(score.tolist(), some))
            picked = pick(B, found, max(1, round(wanted * share)), len(searched), even=lane != "main")
            for c in picked:
                known.add(key(c))
                if lane == "expedition":
                    lane_of[key(c)] = int(B.faction[c[0][0]])
            new += picked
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
        top = [int(i) for i in np.argsort(-estimate, kind="stable") if played[i] < 40 * len(panel)][:max(2, wanted // 20)]
        if again:
            top += [v[0] for f, v in best_first(B, state, estimate).items() if f in searched]
            top += [max(state["lanes"][f]["lists"], key=lambda i: estimate[i]) for f in searched if state["lanes"].get(f, {}).get("lists")]
            top += champions(state)[:12]
            top = [i for i in top if played[i] < 12 * len(panel)]
        top = [state["codes"][i] for i in dict.fromkeys(top)]
        if not top:
            continue
        proof = play(exe, B, top, panel, 4, seed + 200 + 100 * again)
        record(state, top, proof, 4)
        state["games"] += 4 * proof.size

    # How far it got: the ten best lists against the first opponents, who stay the same
    estimate = Model(B, state).estimate()
    best = [int(i) for i in np.argsort(-estimate, kind="stable")[:10]]
    ten = [state["codes"][i] for i in best]
    check = play(exe, B, ten, state["first"], 4, seed + 500)
    state["games"] += 4 * check.size
    for i, won in zip(best, check):
        games, sum_ = state["proof"].get(i, (0, 0))
        state["proof"][i] = (games + 4 * won.size, sum_ + 4 * won.sum())
    names = Counter(B.factions[B.faction[c[0][0]]] for c in ten)
    state["round"] = number
    state["history"].append(dict(round=number, panel=len(state["panels"]), lists=len(state["codes"]), games=state["games"],
                                 leaders=check.mean(), factions=", ".join(f"{n} {f}" for f, n in names.most_common()), exploring=stale))
    if number % NEW_PANEL == 0:
        change_panel(B, state, exe, estimate, seed + 600)


def pick(B, found, wanted, factions, even):
    """The best-scored lists: a share for every faction first, and no crowd of near copies."""
    found.sort(key=lambda x: -x[0])
    out, taken, of, same = [], set(), Counter(), Counter()
    least = max(1, wanted // factions) if even else max(1, wanted // (2.5 * factions))
    for most in (least, max(least, wanted / 8 if factions > 8 else wanted), wanted):
        for n, (_, c) in enumerate(found):
            f, units = B.faction[c[0][0]], tuple(sorted(B.unit[i] for i, _ in c))
            if len(out) >= wanted:
                return out
            if n not in taken and of[f] < most and same[units] < 4:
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


def change_panel(B, state, exe, estimate, seed):
    """The best list of every faction, eight leaders, and four lists that beat the leaders."""
    codes = state["codes"]
    groups = best_first(B, state, estimate)
    panel = [codes[groups[f][0]] if f in groups else c for c in state["panels"][-1][:len(state["first"])] for f in (B.faction[c[0][0]],)]
    seen = {tuple(sorted(B.unit[i] for i, _ in c)) for c in panel}

    def add(order, count, most):
        of, added = Counter(), 0
        for i in order:
            c = codes[i]
            f, units = B.faction[c[0][0]], tuple(sorted(B.unit[j] for j, _ in c))
            if added < count and of[f] < most and units not in seen:
                seen.add(units)
                of[f] += 1
                added += 1
                panel.append(c)

    order = [int(i) for i in np.argsort(-estimate, kind="stable")]
    leaders = [codes[i] for i in order[:4]]
    rivals = [i for some in groups.values() for i in some[:3]]
    against = play(exe, B, [codes[i] for i in rivals], leaders, 8, seed).mean(1)
    state["games"] += 8 * len(rivals) * len(leaders)
    add(order, 8, 3)
    add([rivals[n] for n in np.argsort(-against, kind="stable") if against[n] > 50], 4, 2)
    state["panels"].append(panel)
    empty = np.zeros((len(codes), 1))
    state["played"], state["won"] = np.hstack([state["played"], empty]), np.hstack([state["won"], empty])


# --- Reports -----------------------------------------------------------------

def final(B, state, exe, args):
    """New games for the best list of every faction and the leaders, and the tables."""
    model = Model(B, state)
    if not state["played"][:, -1].any():                  # the panel has just changed: go by the last one
        old = state | dict(played=state["played"][:, :-1], won=state["won"][:, :-1])
        model = Model(B, old)
    estimate, codes = model.estimate(), state["codes"]
    groups = best_first(B, state, estimate)
    order = [int(i) for i in np.argsort(-estimate, kind="stable")]
    chosen, seen = [], set()
    for some, most in ((order, 12), (champions(state), 20)):      # leaders that differ in their units
        for i in some:
            units = tuple(sorted(B.unit[j] for j, _ in codes[i]))
            if len(chosen) < most and units not in seen:
                seen.add(units)
                chosen.append(i)
    chosen = list(dict.fromkeys(chosen + [some[0] for some in groups.values()]))
    faced = {key(c) for p in state["panels"] for c in p} | {key(codes[i]) for i in chosen}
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
    lists = [codes[i] for i in chosen]
    seed = args.seed * 1_000_000 + 900_000_000 + state["round"] * 1000
    games = 8 if len(judges) >= 40 else 8 * math.ceil(40 / len(judges))
    print(f"Final check: {len(lists)} lists, {len(lists) * len(judges) * games:,} new games against {len(judges)} lists that were never on the panel", flush=True)
    result = play(exe, B, lists, judges, games, seed)
    win = result.mean(1)
    # The opponents of one faction resemble each other: redraw whole factions for the margin
    of = np.array([B.faction[c[0][0]] for c in judges])
    by = np.array([result[:, of == f].mean(1) for f in sorted(set(of.tolist()))])
    margin = 1.96 * by.std(0, ddof=1) / math.sqrt(len(by)) if len(by) > 1 else np.full(len(lists), float("nan"))
    order = np.argsort(-win, kind="stable")
    names, rows, numbers = {}, [], Counter()
    traits = B.traits(lists)
    for n in order:
        army = B.army(lists[n])
        faction = army[0][0]["faction"]
        numbers[faction] += 1
        names[n] = f"{faction}, {sum(b['points'] for b, _ in army)} points, {numbers[faction]}"
        rows.append([names[n], faction, f"{win[n]:.1f}", f"{margin[n]:.1f}", int(state["played"][chosen[n]].sum())]
                    + [f"{x:.1f}" for x in traits[n]])
    out = args.output
    ag.write_csv(f"{out}_lists.csv", ["list", "faction", "win % in the final check", "+-", "games in the search"] + list(TRAITS), rows)
    with open(f"{out}_lists.txt", "w", encoding="utf-8") as f:
        for n in order:
            f.write(f"== {names[n]}\n")
            for u in text_list(B, lists[n], "")["units"]:
                f.write(f"{'+ ' if u['joined'] else ''}{u['head']}\n{u['weapons']}\n")
            f.write("\n")
    top = [n for n in order if numbers and names[n].endswith(", 1")][:6]
    top = sorted(set(top) | set(order[:10].tolist()), key=lambda n: -win[n])
    versus = play(exe, B, [lists[n] for n in top], [lists[n] for n in top], 40, seed + 500)
    versus = (versus + 100 - versus.T) / 2
    ag.write_csv(f"{out}_matchups.csv", ["win % of the row against"] + [names[n] for n in top],
                 [[names[n]] + ["" if a == b else f"{versus[a, b]:.0f}" for b in range(len(top))] for a, n in enumerate(top)])
    # The shape: the best list of each faction against random ones of it, and what the model says a step is worth
    pairs = [(state["random_traits"][f], B.traits([codes[some[0]]])[0]) for f, some in groups.items() if f in state["random_traits"]]
    before, after = np.array([p[0] for p in pairs]), np.array([p[1] for p in pairs])
    effect = model.x[-2 * len(TRAITS):-len(TRAITS)]
    ag.write_csv(f"{out}_shape.csv", ["trait", "random list", "best list", "factions where it went up", "factions where it went down",
                                      "one step", "win % added per step, units being equal"],
                 [[t, f"{before[:, n].mean():.2f}", f"{after[:, n].mean():.2f}", int((after[:, n] > before[:, n] + 1e-9).sum()),
                   int((after[:, n] < before[:, n] - 1e-9).sum()), f"{state['spread'][n]:.2f}", f"{effect[n]:+.2f}"] for n, t in enumerate(TRAITS)])
    ag.write_csv(f"{out}_rounds.csv", ["round", "panel", "lists tried so far", "games so far", "win % of the ten best against the first opponents",
                                       "their factions", "explored more"],
                 [[h["round"], h["panel"], h["lists"], h["games"], f"{h['leaders']:.1f}", h["factions"], "yes" if h["exploring"] else ""] for h in state["history"]])
    print("\nBest lists (win % against lists they never met):")
    for n in order[:10]:
        print(f"  {win[n]:5.1f} +-{margin[n]:.1f}  {names[n]}")
    worst = min(((versus[0, b], b) for b in range(1, len(top))), default=None)
    if worst and worst[0] < 50:
        print(f"The first one wins only {worst[0]:.0f}% against {names[top[worst[1]]]}")


def save(state, path):
    partial = path.with_suffix(".tmp")
    with open(partial, "wb") as f:           # written aside first, so that stopping here leaves the old one whole
        pickle.dump(state, f)
    partial.replace(path)


def search(args):
    exe, lim = ag.find_program(args.bin), ba.limits(args.size)
    books = ba.read_builds(args.builds, lim)
    B = Builds(books, lim)
    unknown = [f for f in args.faction or () if f not in B.factions]
    if unknown:
        sys.exit(f"No builds for {', '.join(unknown)}. Factions: {', '.join(B.factions)}")
    searched = [B.factions.index(f) for f in args.faction] if args.faction else list(range(len(B.factions)))
    path = Path(f"{args.output}_progress.pkl")
    settings = (args.size, args.seed, [(b["faction"], b["head"], b["weapons"], b["copies"]) for b in B.all])
    state = None
    if path.exists() and not args.fresh:
        with open(path, "rb") as f:
            state = pickle.load(f)
        if state.get("version") != VERSION or state["settings"] != settings:
            sys.exit(f"{path} is from a search with another seed, other builds or an older version. Use another output name, or --fresh to replace it.")
        print(f"{args.size} points: going on after round {state['round']} ({state['games']:,} games so far)", flush=True)
    else:
        state = starting_state(B, args.seed) | dict(settings=settings)
        print(f"{args.size} points: a new search with {len(B.all):,} builds of {len(B.factions)} factions", flush=True)
    began, last = time.time(), state["round"] + args.rounds
    for n in range(1, args.rounds + 1):
        one_round(B, state, exe, args, searched)
        save(state, path)
        h = state["history"][-1]
        left = (time.time() - began) / n * (args.rounds - n) / 60
        print(f"Round {h['round']} of {last}: ten best lists win {h['leaders']:.1f}% against the first opponents ({h['factions']}); "
              f"{h['lists']:,} lists tried{', exploring more' if h['exploring'] else ''}; about {left:.0f} minutes left", flush=True)
    if state["codes"]:
        final(B, state, exe, args)
        print(f"Wrote {args.output}_lists.txt, _lists.csv, _matchups.csv, _shape.csv and _rounds.csv. "
              "Start it again with the same output name to add rounds.\n", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("builds", nargs="+", help=".finalists.tsv tables: finalists and panel")
    ap.add_argument("-o", "--output", default="search", help="prefix of the result files; the same one goes on with that search")
    ap.add_argument("-p", "--points", type=ba.point_sizes, default=[2000], help="points per army, default 2000; 2000,4000 does both, one after the other")
    ap.add_argument("-r", "--rounds", type=int, default=10, help="rounds to play now, on top of those already played (default 10; 0: only the final check)")
    ap.add_argument("-f", "--faction", action="append", help="new lists only for this faction (repeat for more); the others stay as opponents")
    ap.add_argument("--lists", type=int, default=1200, help="new lists per round (default 1200)")
    ap.add_argument("--fresh", action="store_true", help="start over instead of going on")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--bin", type=Path, default=ba.ROOT / "build", help="build folder with army_battles")
    ap.add_argument("-t", "--threads", type=ag.core_count, help="how many cores to use (default all); the results are the same")
    args = ap.parse_args()
    if args.rounds < 0 or args.lists < 10 or args.seed < 0:
        ap.error("--rounds and --seed can't be negative, and --lists must be at least 10")
    output = args.output
    for args.size in args.points:
        args.output = f"{output}_{args.size}" if len(args.points) > 1 else output
        search(args)


if __name__ == "__main__":
    main()

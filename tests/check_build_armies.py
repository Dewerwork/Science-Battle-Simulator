"""End-to-end check of build_armies.py: a small run on made-up screening results of the
pinned sample books, whose lists are then checked against OPR's limits.

    python check_build_armies.py <opr_pipeline> <army_battles>
"""
import csv
import json
import pickle
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import army_games  # noqa: E402
import build_armies  # noqa: E402
import import_army_forge as af  # noqa: E402

HEAD = re.compile(r"^(.*?) \[(\d+)\] Q\d\+ D\d\+ \| (\d+)pts \| (.*)$")


def run(*cmd):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, f"{cmd}\n{p.stdout}\n{p.stderr}"
    return p.stdout


def check_doubling():
    """A combined unit has both squads' special models. Rules that don't add up stay as they are."""
    for one, two in {"Caster(1), Fearless": "2x Caster(1), Fearless",
                     "Banner, Fast, Sergeant": "Banner, Fast, 2x Sergeant",
                     "Piercing Tag(2), Tough(3), 1x Tough(6)": "2x Piercing Tag(2), Tough(3), 2x Tough(6)",
                     "1x Caster(1), 3x Defense(3)": "2x Caster(1), 6x Defense(3)",
                     "Caster Group, Stealth Buff": "Caster Group, 2x Stealth Buff",
                     "Fear(2), Regeneration Aura": "Fear(2), Regeneration Aura", "": ""}.items():
        assert build_armies.doubled_rules(one) == two, (one, build_armies.doubled_rules(one))
    # Army Forge gives these to one model of a squad, never to all.
    for path in (ROOT / "tests/data/army_forge").glob("*.json"):
        for unit in af.convert_book(json.loads(path.read_text(encoding="utf-8")))["units"]:
            if unit["size"] == 1:
                continue
            given = [(r, unit["size"]) for r in unit["special_rules"]]
            for g in unit["upgrade_groups"]:
                n = {"exactly": (g.get("affects") or {}).get("value"), "up to": 1}.get((g.get("affects") or {}).get("type"), unit["size"])
                given += [(r, n) for o in g["options"] for r in o["rules_granted"]]
            assert all(n == 1 for r, n in given if r.split("(")[0] in build_armies.ONE_MODEL), (path.name, unit["name"], given)


def check(name, units, points):
    """Written apart from build_armies.problems(), from the finished text."""
    read, squads = [], []                    # squads: points of each unit with its Hero
    for u in units:
        m = HEAD.match(u["head"])
        model, count, cost, rules = m[1], int(m[2]), int(m[3]), m[4]
        tough = re.search(r"(?:^|, )Tough\((\d+)\)", rules)
        hero = "Hero" in rules
        if u["joined"]:
            assert hero and count == 1 and (not tough or int(tough[1]) <= 6), (name, "can't join", u)
            assert not read[-1][3] and read[-1][1] > 1, (name, "joined a Hero or a single model", u)
            squads[-1] += cost
        else:
            squads.append(cost)
        read.append((model, count, cost, hero, count * (int(tough[1]) if tough else 1)))
    assert sum(r[2] for r in read) <= points, (name, "points")
    assert sum(r[3] for r in read) <= points // 500, (name, "Heroes")
    assert max(Counter(r[0] for r in read).values()) <= 1 + points // 1000, (name, "copies")
    assert len(squads) <= points // 200, (name, "units")
    assert max(squads) <= 0.35 * points, (name, "unit over 35%")
    assert sum(r[4] for r in read) <= points // 20, (name, "models and Tough")


def rejects_illegal_lists():
    lim = build_armies.limits(2000)
    unit = dict(unit="Squad", points=200, models=10, wounds=10, hero=False, unique=False, joins=False)
    hero = unit | dict(unit="Hero", points=60, models=1, wounds=3, hero=True, joins=True)
    other = lambda i: unit | dict(unit=f"Squad {i}")  # noqa: E731
    legal = [(unit, None), (unit, None), (unit, None), (hero, 0)]
    assert not build_armies.problems(legal, lim)
    for wrong in ([(unit, None)] * 4,                                          # copies
                  [(other(i), None) for i in range(11)],                       # points, units, models
                  [(hero | dict(unit=str(i)), None) for i in range(5)],        # Heroes
                  [(unit, None), (hero, 0), (hero, 0)],                        # two Heroes in one unit
                  [(hero, None), (hero, 0)],                                   # a Hero in a Hero
                  [(unit | dict(points=650), None), (hero, 0)],                # over 35% with its Hero
                  [(unit | dict(unique=True), None)] * 2):
        assert build_armies.problems(wrong, lim), wrong


def main():
    rejects_illegal_lists()
    check_doubling()
    pipeline, battles = (Path(a).resolve() for a in sys.argv[1:3])
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "books").mkdir()
        for sample in sorted((ROOT / "tests/data/army_forge").glob("*_sample.json")):
            book = af.convert_book(json.loads(sample.read_text(encoding="utf-8")))
            (tmp / "books" / af.output_filename(book)).write_text(json.dumps(book), encoding="utf-8")
        run(pipeline, tmp / "books", "-o", tmp / "loadouts", "-q")
        with open(tmp / "f.tsv", "w", encoding="utf-8", newline="") as f:
            out = csv.writer(f, delimiter="\t")
            out.writerow("faction unit points win_rate damage_dealt damage_taken header weapons".split())
            for file in sorted((tmp / "loadouts").rglob("*.txt")):
                lines = [x.strip() for x in file.read_text(encoding="utf-8").splitlines() if x.strip()]
                for i, (head, weapons) in enumerate(zip(lines, lines[1:])):
                    m = HEAD.match(build_armies.TAG.sub("", head))
                    if m and i % 40 < 2:
                        out.writerow([file.stem.split("@")[0], m[1], m[3], i % 100, i % 11, i % 5, head, weapons])

        args = [ROOT / "scripts/build_armies.py", tmp / "f.tsv", "--rounds", "1", "--foes", "4", "-n", "4", "--bin", battles.parent]
        run(sys.executable, *args, "-o", tmp / "one")
        run(sys.executable, *args, "-o", tmp / "two")
        for end in (".txt", "_lists.csv", "_units.csv", "_matchups.csv", "_replay.txt"):
            assert (tmp / f"one{end}").read_bytes() == (tmp / f"two{end}").read_bytes(), f"{end} differs between two equal runs"
        lists = army_games.read_lists([tmp / "one.txt"])
        for l in lists:
            check(l["name"], l["units"], 2000)
        with open(tmp / "one_lists.csv", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        wins = [float(r["winning: win % (draws count half)"]) for r in rows]
        assert len(rows) == len(lists) > 2 and wins == sorted(wins, reverse=True) and abs(sum(wins) / len(wins) - 50) < 0.1, wins
        assert "Round 4" in (tmp / "one_replay.txt").read_text(encoding="utf-8")

        # Every unit that fits is in a list, and a stopped run ends like one that wasn't stopped.
        args = [ROOT / "scripts/build_armies.py", tmp / "f.tsv", "--every-unit", "--rounds", "2", "--foes", "4", "-n", "2"]
        run(sys.executable, *args, "--bin", battles.parent, "-o", tmp / "whole")
        assert not (tmp / "whole_progress.pkl").exists()
        stop = ("import sys, army_games, build_armies\n"
                "play, calls = army_games.play, []\n"
                "def stopping(*a, **k):\n"
                "    calls.append(1)\n"
                "    if len(calls) == 2: sys.exit(9)\n"
                "    return play(*a, **k)\n"
                "army_games.play = stopping\n"
                "build_armies.main()\n")
        rest = [str(a) for a in args[1:]] + ["--bin", str(battles.parent), "-o", str(tmp / "stopped")]
        p = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r})\n{stop}", *rest], capture_output=True, text=True)
        assert p.returncode == 9 and (tmp / "stopped_progress.pkl").exists(), p.stderr
        assert "Going on after round 1" in run(sys.executable, *args, "--bin", battles.parent, "-o", tmp / "stopped")
        for end in (".txt", "_lists.csv", "_units.csv", "_matchups.csv", "_coverage.csv"):
            assert (tmp / f"whole{end}").read_bytes() == (tmp / f"stopped{end}").read_bytes(), f"{end} differs after a stop"
        for l in army_games.read_lists([tmp / "whole.txt"]):
            check(l["name"], l["units"], 2000)
        with open(tmp / "whole_coverage.csv", encoding="utf-8", newline="") as f:
            covered = list(csv.DictReader(f))
        missing = [r["unit"] for r in covered if r["final lists with it"] == "0" and not r["note"].startswith("too big")]
        assert covered and not missing, missing

        # The survey: legal lists, every loadout that fits, all played equally, and the same after a stop.
        head, *table = (tmp / "f.tsv").read_text(encoding="utf-8").splitlines(keepends=True)
        (tmp / "few.tsv").write_text(head + "".join(table[::25]), encoding="utf-8", newline="")
        args = [ROOT / "scripts/survey_armies.py", tmp / "few.tsv", "--lists", "2", "--bin", battles.parent]
        run(sys.executable, *args, "--opponents", "2", "-p", "2000,4000", "-o", tmp / "s")
        run(sys.executable, *args, "--opponents", "1", "-t", "1", "-o", tmp / "t")
        assert "going on after 1" in run(sys.executable, *args, "--opponents", "2", "-o", tmp / "t")
        for end in ("_factions.csv", "_units.csv", "_loadouts.csv", "_lists.csv", "_lists.txt"):
            assert (tmp / f"s_2000{end}").read_bytes() == (tmp / f"t{end}").read_bytes(), f"{end} differs after going on"
        for points in (2000, 4000):
            surveyed = army_games.read_lists([tmp / f"s_{points}_lists.txt"])
            for l in surveyed:
                check(l["name"], l["units"], points)
            used = {(l["faction"], u["head"], u["weapons"]) for l in surveyed for u in l["units"]}
            lim = build_armies.limits(points)
            fit = {(f, b["head"], b["weapons"]) for f, pool in build_armies.read_builds([tmp / "few.tsv"], lim).items()
                   for b in pool if b["copies"] == 1 and build_armies.fits_alone(b, lim)}
            assert fit and fit <= used, fit - used
            with open(tmp / f"s_{points}_lists.csv", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            assert len(rows) == len(surveyed) and {r["opponents"] for r in rows} == {"2"}

        # Validating a list: games added later give the same as all at once, on any number of cores.
        # It agrees with the plain games between the same lists, and refuses to mix in other lists.
        small = ("import validate_list\nvalidate_list.PASS = 400\nvalidate_list.main()\n")
        start = [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r})\n{small}", tmp / "one.txt", "--bin", battles.parent]
        least = int(re.search(r"([\d,]+) to play now", run(*start, "-n", "1", "-t", "1", "-o", tmp / "w"))[1].replace(",", ""))
        run(*start, "-n", 2 * least, "-o", tmp / "w")
        both = run(*start, "-n", 3 * least, "-o", tmp / "v")
        report = run(*start, "-n", "0", "-o", tmp / "w")
        assert (tmp / "v_matchups.csv").read_bytes() == (tmp / "w_matchups.csv").read_bytes(), "games added later differ"
        assert both[both.index("Tested:"):both.index("Wrote")] == report[report.index("Tested:"):report.index("Wrote")]
        with open(tmp / "v_matchups.csv", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        assert {r["opponent"] for r in rows} == {l["name"] for l in lists[1:]} and rows[0]["role"] == "rival"
        mixed = subprocess.run([str(c) for c in (*start, "--name", lists[1]["name"], "-o", tmp / "w")], capture_output=True, text=True)
        assert mixed.returncode and "holds games of other lists" in mixed.stderr, mixed.stderr

        # Points destroyed count only in games where both sides hold as many objectives.
        for seed in range(1, 12):
            row, = army_games.play(battles, lists[:2], [(0, 1)], 1, seed, options=["--tie-points"])[0]
            assert abs(row[10] - (row[9] - row[8] if row[5] else 0)) < 0.1 and bool(row[5]) == (row[6] == row[7]), row

        # The search: rounds added later give the same as all at once, and legal lists come out.
        try:
            import numpy  # noqa: F401
        except ImportError:
            print("numpy is missing: the search was not tested")
        else:
            args = [ROOT / "scripts/search_armies.py", tmp / "few.tsv", "--lists", "12", "--bin", battles.parent]
            run(sys.executable, *args, "--rounds", "9", "-o", tmp / "a")
            run(sys.executable, *args, "--rounds", "5", "-t", "1", "-o", tmp / "b")
            assert "going on after round 5" in run(sys.executable, *args, "--rounds", "4", "-o", tmp / "b")
            for end in ("_lists.csv", "_lists.txt", "_top_lists.txt", "_matchups.csv", "_shape.csv", "_rounds.csv"):
                assert (tmp / f"a{end}").read_bytes() == (tmp / f"b{end}").read_bytes(), f"{end} differs after going on"
            found = army_games.read_lists([tmp / "a_lists.txt"])
            assert found
            for l in found:
                check(l["name"], l["units"], 2000)
            with open(tmp / "a_rounds.csv", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            assert [r["round"] for r in rows] == [str(n) for n in range(1, 10)]
            assert rows[7]["lists in the archive"] and not rows[6]["lists in the archive"], "no hunt in round 8"


            # Other opponents and aims: searches of their own, which also go on as if never stopped.
            for against, aim in (("factions", "margin"), ("random", "minimum"), ("top", "minimum")):
                goal = [*args, "--against", against, "--aim", aim, "--minimum", "40", "--rivals", tmp / "a_top_lists.txt"]
                run(sys.executable, *goal, "--rounds", "5", "-o", tmp / "g")
                run(sys.executable, *goal[:-2], "--rounds", "0", "-o", tmp / "g")
                name = f"_{against}_{aim}"
                with open(tmp / f"g{name}_lists.csv", encoding="utf-8", newline="") as f:
                    rows = list(csv.DictReader(f))
                score = f"{'objectives ahead' if aim == 'margin' else 'win %'} against " + dict(top="the top lists", random="random lists",
                                                                                               factions="the best list of every faction")[against]
                assert rows[0][score] and ("match-ups clearly under 40%" in rows[0]) == (aim == "minimum"), rows[0]
                for l in army_games.read_lists([tmp / f"g{name}_lists.txt"]):
                    check(l["name"], l["units"], 2000)
            for file, rounds in (("h", ["6"]), ("i", ["4", "2"])):
                for n in rounds:
                    run(sys.executable, *args, "--against", "random", "--aim", "margin", "--rounds", n, "-o", tmp / file)
            for end in ("_lists.csv", "_lists.txt", "_matchups.csv", "_shape.csv", "_rounds.csv"):
                assert (tmp / f"h_random_margin{end}").read_bytes() == (tmp / f"i_random_margin{end}").read_bytes(), f"{end} differs after going on"

            # Top lists of another search join the archive, also before there is one.
            top = {str(l["units"]) for l in army_games.read_lists([tmp / "a_top_lists.txt"])}
            for rounds in ("2", "4"):
                run(sys.executable, *args, "--seed", "2", "--even", "--rounds", rounds, "--rivals", tmp / "a_top_lists.txt", "-o", tmp / "e")
            mine = {str(l["units"]) for l in army_games.read_lists([tmp / "e_top_lists.txt"])}
            assert top < mine, "lists to beat are missing in the archive"

            # With all legal loadouts: the same when it goes on, and only loadouts from that file, also new ones.
            books, legal = [], set()
            for file in sorted((tmp / "loadouts").rglob("*.txt")):
                lines = [x.strip() for x in file.read_text(encoding="utf-8").splitlines() if "pts |" in x or "(A" in x]
                at = [i for i, x in enumerate(lines[:-1]) if HEAD.match(build_armies.TAG.sub("", x)) and "(A" in lines[i + 1]]
                faction = file.stem.split("@")[0]
                books.append(dict(name=faction, units=[x for i in at for x in (lines[i], lines[i + 1], "")]))
                # A unit that no table has, as the duels leave it out: it brings another one in the middle of a game.
                nest = (f"Nest [1] Q4+ D3+ | {190 + len(books)}pts | Spawn(Spores [5]), Tough(9)", '24" spit (A9, AP(1)), claws (A6, AP(1))')
                jet = (f"Jet [1] Q3+ D2+ | {190 + len(books)}pts | Aircraft, Tough(9)", '18" gun (A12, AP(2))')
                books[-1]["units"] += [*nest, "", *jet, ""]
                legal |= {(faction.removeprefix("GF - "), build_armies.TAG.sub("", lines[i]), lines[i + 1]) for i in at} | {(faction.removeprefix("GF - "), *nest), (faction.removeprefix("GF - "), *jet)}
            (tmp / "all.json").write_text(json.dumps(dict(factions=books), indent=2), encoding="utf-8")
            args += ["--all-builds", tmp / "all.json"]
            run(sys.executable, *args, "--rounds", "5", "-o", tmp / "c")
            run(sys.executable, *args, "--rounds", "3", "-t", "1", "-o", tmp / "d")
            run(sys.executable, *args, "--rounds", "2", "-o", tmp / "d")
            for end in ("_lists.csv", "_lists.txt", "_top_lists.txt", "_matchups.csv", "_shape.csv", "_rounds.csv"):
                assert (tmp / f"c{end}").read_bytes() == (tmp / f"d{end}").read_bytes(), f"{end} differs after going on with all loadouts"
            with open(tmp / "c_progress.pkl", "rb") as f:
                extra = {b["unit"] for b in pickle.load(f)["extra"]}
            assert {"Nest", "Jet"} <= extra, f"a unit with Spawn or an Aircraft was never played: {extra}"
            for file, rounds in (("j", ["5"]), ("k", ["4", "1"])):
                for n in rounds:
                    run(sys.executable, *args, "--against", "random", "--aim", "minimum", "--rounds", n, "-o", tmp / file)
            assert (tmp / "j_random_minimum_lists.csv").read_bytes() == (tmp / "k_random_minimum_lists.csv").read_bytes()
            tables = {(f, b["head"], b["weapons"]) for f, pool in build_armies.read_builds([tmp / "few.tsv"], build_armies.limits(2000)).items() for b in pool}
            doubles = {(f, two["head"], two["weapons"]) for f, h, w in legal if (b := build_armies.make_build(f, h, w))
                       and (two := build_armies.combined(b, build_armies.limits(2000)))}
            found = army_games.read_lists([tmp / "c_lists.txt"])
            for l in found:
                check(l["name"], l["units"], 2000)
            used = {(l["faction"], u["head"], u["weapons"]) for l in found for u in l["units"]}
            assert used <= legal | doubles | tables, used - legal - doubles - tables
            assert used - tables, "no loadout from outside the tables"
    print(len(lists), "legal lists")


if __name__ == "__main__":
    main()

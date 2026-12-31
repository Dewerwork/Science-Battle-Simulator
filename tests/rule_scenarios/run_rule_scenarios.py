#!/usr/bin/env python3
"""Rule scenario checker.

Runs every scenario in scenarios.py through batch_test (full games with the
detailed logger), loads the CSV logs into SQLite and runs each scenario's
checks. A check is a set of logged rows (the "population") plus a condition
that must never be true for any of them. A check with an empty population is
reported as NOT EXERCISED, so a rule that never fires cannot pass by accident.

Usage:
    python tests/rule_scenarios/run_rule_scenarios.py
        [--batch-test PATH] [--out DIR] [--only NAME] [--iterations N]

Without --batch-test the program is looked for in build/ (and build/Release
etc. for Visual Studio builds). With --out the CSV logs, a SQLite file with
everything loaded and report.csv are kept for a closer look.

Exit code is 1 if any check fails or is not exercised.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenarios as S  # noqa: E402

TABLES = ["matchups", "iterations", "games", "rounds", "movements", "morale",
          "attacks", "rule_triggers", "rolls", "spells"]
KEY = "matchup_id, iteration, game"

# Views give every row the scenario name and the real unit ("A" or "B" as
# written in the scenario). The raw files label board sides, which swap in
# game 2 of each best-of-3 match.
VIEWS = f"""
CREATE INDEX ix_att ON attacks(matchup_id, iteration, game, round, attacker, attack_seq);
CREATE INDEX ix_rolls ON rolls(matchup_id, iteration, game, round, attacker, attack_seq);
CREATE INDEX ix_trig ON rule_triggers(matchup_id, iteration, game, round, attacker, attack_seq);
CREATE INDEX ix_games ON games({KEY});

CREATE TABLE att AS
SELECT m.matchup_name AS scenario, a.*,
       CASE WHEN g.positions_swapped = 1 THEN (CASE a.attacker WHEN 'A' THEN 'B' ELSE 'A' END)
            ELSE a.attacker END AS active,
       CASE WHEN a.weapon LIKE '%A' THEN 'A' WHEN a.weapon LIKE '%B' THEN 'B' ELSE NULL END AS owner0
FROM attacks a JOIN matchups m USING (matchup_id) JOIN games g USING ({KEY});
ALTER TABLE att ADD COLUMN owner;
UPDATE att SET owner = COALESCE(owner0, active);   -- Impact hits belong to the charger
ALTER TABLE att ADD COLUMN role;
UPDATE att SET role = CASE WHEN is_melee = 0 THEN 'shoot'
                           WHEN is_charge = 1 AND owner = active THEN 'charge'
                           ELSE 'strike_back' END;
CREATE INDEX ix_att2 ON att(matchup_id, iteration, game, round, owner);
-- fresh = the unit has not fought in an earlier activation this round, so it
-- cannot be Fatigued yet.
ALTER TABLE att ADD COLUMN fresh;
UPDATE att SET fresh = CASE WHEN is_melee = 0 THEN 1 WHEN EXISTS (
    SELECT 1 FROM att p WHERE p.matchup_id = att.matchup_id AND p.iteration = att.iteration
      AND p.game = att.game AND p.round = att.round AND p.owner = att.owner
      AND p.is_melee = 1 AND p.attacker <> att.attacker AND p.attack_order < att.attack_order)
    THEN 0 ELSE 1 END;
ALTER TABLE att ADD COLUMN fought_earlier;
UPDATE att SET fought_earlier = 1 - fresh;
-- A Shaken unit counts as Fatigued, so it is not fresh either. Morale rows do
-- not say when a unit rallied, so any earlier failed test in the game counts.
CREATE INDEX ix_mor ON morale(matchup_id, iteration, game, unit);
UPDATE att SET fresh = 0 WHERE fresh = 1 AND is_melee = 1 AND EXISTS (
    SELECT 1 FROM morale o WHERE o.matchup_id = att.matchup_id AND o.iteration = att.iteration
      AND o.game = att.game AND o.round <= att.round AND o.final_passed = 0
      AND o.unit = (CASE WHEN att.owner = att.active THEN att.attacker
                         ELSE (CASE att.attacker WHEN 'A' THEN 'B' ELSE 'A' END) END));

-- enemy_fresh = the other unit has not fought this round and never failed morale.
ALTER TABLE att ADD COLUMN enemy_fresh;
UPDATE att SET enemy_fresh = CASE WHEN fought_earlier = 1 OR EXISTS (
    SELECT 1 FROM morale o WHERE o.matchup_id = att.matchup_id AND o.iteration = att.iteration
      AND o.game = att.game AND o.round <= att.round AND o.final_passed = 0
      AND o.unit <> (CASE WHEN att.owner = att.active THEN att.attacker
                          ELSE (CASE att.attacker WHEN 'A' THEN 'B' ELSE 'A' END) END))
    THEN 0 ELSE 1 END;
-- first_act = this attack happens in the first activation of the round.
-- enemy_moved = the other unit already activated this round and moved, which
-- switches off rules that need a target that "hasn't activated or didn't move".
CREATE INDEX ix_rounds ON rounds(matchup_id, iteration, game, round);
CREATE INDEX ix_trig0 ON rule_triggers(matchup_id, iteration, game, round, attacker, attack_seq, rule_name);
ALTER TABLE att ADD COLUMN first_act;
UPDATE att SET first_act = (SELECT (att.attacker = 'A') = (r.unit_a_first = 1) FROM rounds r
    WHERE r.matchup_id = att.matchup_id AND r.iteration = att.iteration AND r.game = att.game AND r.round = att.round);
CREATE INDEX ix_mv ON movements(matchup_id, iteration, game, round, unit);
ALTER TABLE att ADD COLUMN enemy_moved;
UPDATE att SET enemy_moved = CASE WHEN first_act = 0 AND EXISTS (
    SELECT 1 FROM movements v WHERE v.matchup_id = att.matchup_id AND v.iteration = att.iteration
      AND v.game = att.game AND v.round = att.round AND v.unit <> att.attacker
      AND v.move_type IN ('advance', 'rush', 'charge') AND v.distance_moved <> 0) THEN 1 ELSE 0 END;
-- self_moved = the attacking side moved with an action earlier in this activation.
ALTER TABLE att ADD COLUMN self_moved;
UPDATE att SET self_moved = EXISTS (
    SELECT 1 FROM movements v WHERE v.matchup_id = att.matchup_id AND v.iteration = att.iteration
      AND v.game = att.game AND v.round = att.round AND v.unit = att.attacker
      AND v.move_type IN ('advance', 'rush', 'charge') AND v.distance_moved <> 0);
-- boosted = a single-use Buff, Mark or Debuff is switched on during this attack:
-- switched on in this or an earlier activation and not used up in between (using
-- it up is logged after the attack). Always 1 in scenarios without such a rule.
CREATE TABLE single AS
SELECT matchup_id, iteration, game, round * 2 + (attacker = 'B') AS act, effect = 'switched_on' AS up
FROM rule_triggers WHERE effect IN ('switched_on', 'used_up');
CREATE INDEX ix_single ON single(matchup_id, iteration, game, up, act);
ALTER TABLE att ADD COLUMN boosted;
UPDATE att SET boosted = matchup_id NOT IN (SELECT matchup_id FROM single) OR EXISTS (
    SELECT 1 FROM single n WHERE n.matchup_id = att.matchup_id AND n.iteration = att.iteration AND n.game = att.game
      AND n.up = 1 AND n.act <= att.round * 2 + (att.attacker = 'B') AND NOT EXISTS (
        SELECT 1 FROM single u WHERE u.matchup_id = att.matchup_id AND u.iteration = att.iteration AND u.game = att.game
          AND u.up = 0 AND u.act >= n.act AND u.act < att.round * 2 + (att.attacker = 'B')));

CREATE TABLE roll AS
SELECT a.scenario, a.boosted, a.owner, a.role, a.fresh, a.enemy_fresh, a.fought_earlier, a.enemy_moved, a.weapon, a.distance, a.defender_wounds_remaining + a.wounds_allocated AS defender_wounds_before, r.*
FROM rolls r JOIN att a USING ({KEY}, round, attacker, attack_seq)
WHERE r.phase <> 'morale';
CREATE INDEX ix_roll ON roll(matchup_id, iteration, game, round, attacker, attack_seq, phase);
CREATE INDEX ix_roll_s ON roll(scenario, owner, phase);
CREATE INDEX ix_att_s ON att(scenario, weapon);

-- Triggers logged during an attack also carry that attack's weapon, owner and role.
CREATE TABLE trig AS
SELECT m.matchup_name AS scenario, t.*,
       CASE WHEN g.positions_swapped = 1 THEN (CASE t.attacker WHEN 'A' THEN 'B' ELSE 'A' END)
            ELSE t.attacker END AS active,
       a.weapon, a.owner, a.role, a.fresh, a.boosted, a.hits, a.hit_sixes, a.total_hits, a.wounds, a.wounds_allocated
FROM rule_triggers t JOIN matchups m USING (matchup_id) JOIN games g USING ({KEY})
LEFT JOIN att a ON t.phase = 'combat' AND a.matchup_id = t.matchup_id AND a.iteration = t.iteration
     AND a.game = t.game AND a.round = t.round AND a.attacker = t.attacker AND a.attack_seq = t.attack_seq;
CREATE INDEX ix_trig_s ON trig(scenario, rule_name);
CREATE INDEX ix_trig_k ON trig(matchup_id, iteration, game, round, attacker, attack_seq, rule_name);

CREATE TABLE mv AS
SELECT m.matchup_name AS scenario, v.*,
       CASE WHEN g.positions_swapped = 1 THEN (CASE v.unit WHEN 'A' THEN 'B' ELSE 'A' END)
            ELSE v.unit END AS who,
       (v.unit = 'A') = (r.unit_a_first = 1) AS first_act
FROM movements v JOIN matchups m USING (matchup_id) JOIN games g USING ({KEY})
JOIN rounds r USING ({KEY}, round);

-- moved_before = the testing unit activated first this round and moved, so it
-- no longer counts as "hasn't activated yet or didn't move".
CREATE TABLE mor AS
SELECT m.matchup_name AS scenario, o.*,
       CASE WHEN g.positions_swapped = 1 THEN (CASE o.unit WHEN 'A' THEN 'B' ELSE 'A' END)
            ELSE o.unit END AS who,
       ((o.unit = 'A') = (r.unit_a_first = 1)) AND EXISTS (
           SELECT 1 FROM movements v WHERE v.matchup_id = o.matchup_id AND v.iteration = o.iteration
             AND v.game = o.game AND v.round = o.round AND v.unit = o.unit
             AND v.move_type IN ('advance', 'rush', 'charge') AND v.distance_moved <> 0) AS moved_before
FROM morale o JOIN matchups m USING (matchup_id) JOIN games g USING ({KEY})
JOIN rounds r USING ({KEY}, round);

-- One row per unit per round: where it started and ended, whether it holds the
-- objective. A start position of +-24 means the unit is still in reserve.
CREATE TABLE rnd AS
SELECT m.matchup_name AS scenario, r.matchup_id, r.iteration, r.game, r.round,
       CASE WHEN g.positions_swapped = 1 THEN 'B' ELSE 'A' END AS who,
       r.unit_a_start_pos AS start_pos, r.unit_a_end_pos AS end_pos,
       r.unit_b_start_pos AS enemy_start_pos, r.unit_b_end_pos AS enemy_end_pos,
       r.a_controls_objective AS controls, r.unit_a_status AS status, r.unit_b_status AS enemy_status,
       r.unit_a_wounds_remaining AS wounds_left, r.unit_b_wounds_remaining AS enemy_wounds_left
FROM rounds r JOIN matchups m USING (matchup_id) JOIN games g USING ({KEY})
UNION ALL
SELECT m.matchup_name, r.matchup_id, r.iteration, r.game, r.round,
       CASE WHEN g.positions_swapped = 1 THEN 'A' ELSE 'B' END,
       r.unit_b_start_pos, r.unit_b_end_pos, r.unit_a_start_pos, r.unit_a_end_pos,
       r.b_controls_objective, r.unit_b_status, r.unit_a_status,
       r.unit_b_wounds_remaining, r.unit_a_wounds_remaining
FROM rounds r JOIN matchups m USING (matchup_id) JOIN games g USING ({KEY});
CREATE INDEX ix_rnd ON rnd(scenario, who);
CREATE INDEX ix_rnd_k ON rnd(matchup_id, iteration, game, round, who);
CREATE INDEX ix_mv_k ON mv(matchup_id, iteration, game, round, who);
CREATE INDEX ix_mv_s ON mv(scenario, who);

-- One row per casting attempt; who = the caster as written in the scenario.
CREATE TABLE spl AS
SELECT m.matchup_name AS scenario, p.*,
       CASE WHEN g.positions_swapped = 1 THEN (CASE p.caster WHEN 'A' THEN 'B' ELSE 'A' END)
            ELSE p.caster END AS who
FROM spells p JOIN matchups m USING (matchup_id) JOIN games g USING ({KEY});
CREATE INDEX ix_spl ON spl(scenario, who);
"""


def write_matchups(scens, path, iterations):
    with open(path, "w", encoding="utf-8") as f:
        for i, s in enumerate(scens):
            f.write(f"Matchup_name: {s.name}\niterations: {iterations or s.iterations}\n"
                    f"seed: {1000 + i}\n" + "".join(f"faction_{k}: {v}\n" for k, v in (("a", s.faction_a), ("b", s.faction_b)) if v)
                    + f"\n{s.a}\n\n{s.b}\n\n\n")


def num(v):
    """CSV text to a number where it is one; empty stays NULL."""
    if v == "":
        return None
    try:
        return int(v)
    except ValueError:
        return v


def load(db, out):
    for t in TABLES:
        with open(out / f"{t}.csv", newline="", encoding="utf-8") as f:
            rows = csv.reader(f)
            head = next(rows)
            db.execute(f"CREATE TABLE {t} ({', '.join(head)})")
            db.executemany(f"INSERT INTO {t} VALUES ({', '.join('?' * len(head))})",
                           ([num(v) for v in r] for r in rows if len(r) == len(head)))
    db.executescript(VIEWS)


def run_check(db, scen, chk):
    src = chk.rows.replace("{s}", f"scenario = '{scen.name}'")
    n = db.execute(f"SELECT COUNT(*) FROM {src}").fetchone()[0]
    cur = db.execute(f"SELECT * FROM {src} AND ({chk.bad}) LIMIT 3")
    cols = [c[0] for c in cur.description]
    examples = [dict(zip(cols, r)) for r in cur.fetchall()]
    bad = db.execute(f"SELECT COUNT(*) FROM {src} AND ({chk.bad})").fetchone()[0]
    status = "NOT EXERCISED" if n < chk.min_rows else ("FAIL" if bad else "PASS")
    if status == "FAIL" and chk.known_issue:
        status = "KNOWN ISSUE"
    return n, bad, status, examples


def strip_rule(unit_text, rule):
    """The unit definition with the rule removed from its unit and weapon rules."""
    lines = unit_text.split("\n")
    head, _, rules = lines[0].rpartition("|")
    kept = [r.strip() for r in rules.split(",") if r.strip() and r.strip() != rule]
    out = [f"{head}| {', '.join(kept) if kept else 'Tough(1)'}"]
    for w in lines[1:]:
        name, _, body = w.partition("(")
        parts = [x.strip() for x in body.rsplit(")", 1)[0].split(",")]
        out.append(f"{name}({', '.join(x for x in parts if x != rule)})")
    return "\n".join(out)


def self_test(exe, scens, iterations):
    """Remove each rule from its own scenarios; its checks must then stop passing."""
    import copy
    mutants = []
    for s in scens:
        if s.rule.startswith("("):
            continue
        m = copy.copy(s)
        m.a, m.b = strip_rule(s.a, s.rule), strip_rule(s.b, s.rule)
        if (m.a, m.b) != (s.a, s.b):
            mutants.append(m)
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        write_matchups(mutants, out / "scenarios.txt", iterations)
        r = subprocess.run([exe, str(out / "scenarios.txt"), "--output", str(out)], capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            sys.exit(f"batch_test failed:\n{r.stdout}\n{r.stderr}")
        db = sqlite3.connect(":memory:")
        load(db, out)
        noticed = {}
        for m in mutants:
            hit = any(run_check(db, m, c)[2] != "PASS" for c in m.checks)
            noticed[m.rule] = noticed.get(m.rule, False) or hit
        db.close()
    blind = sorted(r for r, ok in noticed.items() if not ok)
    untested = sorted({s.rule for s in scens if not s.rule.startswith("(")} - set(noticed))
    print(f"Self-test: removed each rule from its scenarios. {len(noticed) - len(blind)} of {len(noticed)} "
          f"rules were noticed missing.")
    for r in blind:
        print(f"  BLIND      {r}: checks still pass without the rule")
    for r in untested:
        print(f"  NOT TESTED {r}: could not remove the rule from its scenario")
    return 1 if blind or untested else 0


def find_batch_test():
    root = Path(__file__).resolve().parents[2]
    for sub in ("", "Release", "RelWithDebInfo", "Debug", "MinSizeRel"):
        for name in ("batch_test.exe", "batch_test"):
            p = root / "build" / sub / name
            if p.is_file():
                return str(p)
    sys.exit("batch_test not found in build/. Build the project first or pass --batch-test.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--batch-test", help="path to the batch_test program")
    ap.add_argument("--out", help="keep CSV logs, the SQLite file and the report here")
    ap.add_argument("--only", help="run scenarios whose rule or name contains this text")
    ap.add_argument("--texts", type=Path,
                    help='JSON of official rule texts {"rule name": "text"} to show in the report')
    ap.add_argument("--iterations", type=int, help="override matches per scenario")
    ap.add_argument("--self-test", action="store_true",
                    help="check the checks: remove each rule and confirm its checks stop passing")
    args = ap.parse_args()

    scens = [s for s in S.SCENARIOS
             if not args.only or args.only.lower() in (s.rule + " " + s.name).lower()]
    if not scens:
        sys.exit("no scenario matches")
    names = [s.name for s in scens]
    assert len(names) == len(set(names)), "duplicate scenario names"

    texts = {}
    if args.texts:
        texts = {k.lower(): v for k, v in json.loads(args.texts.read_text(encoding="utf-8")).items()}

    exe = args.batch_test or find_batch_test()
    if args.self_test:
        return self_test(exe, scens, args.iterations)
    tmp = None if args.out else tempfile.TemporaryDirectory()
    out = Path(args.out or tmp.name)
    out.mkdir(parents=True, exist_ok=True)
    write_matchups(scens, out / "scenarios.txt", args.iterations)
    r = subprocess.run([exe, str(out / "scenarios.txt"), "--output", str(out)],
                       capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        sys.exit(f"batch_test failed:\n{r.stdout}\n{r.stderr}")

    dbfile = out / "rule_scenarios.sqlite"
    dbfile.unlink(missing_ok=True)
    db = sqlite3.connect(dbfile)
    load(db, out)
    db.commit()

    parsed = {row[0]: row[1:] for row in db.execute(
        "SELECT matchup_name, unit_a_rules || ' / ' || unit_a_weapons, "
        "unit_b_rules || ' / ' || unit_b_weapons FROM matchups")}

    results = []
    for s in scens:
        if s.name not in parsed:
            results.append((s, None, 0, 0, "NOT PARSED", []))
            continue
        for c in s.checks:
            try:
                n, bad, status, ex = run_check(db, s, c)
            except sqlite3.Error as e:
                n, bad, status, ex = 0, 0, "CHECK ERROR", [{"error": str(e)}]
            results.append((s, c, n, bad, status, ex))

    counts = {}
    with open(out / "report.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rule", "scenario", "check", "status", "rows_checked", "rows_wrong",
                    "official_text", "example_wrong_row", "note"])
        for s, c, n, bad, status, ex in results:
            counts[status] = counts.get(status, 0) + 1
            w.writerow([s.rule, s.name, c.what if c else "", status, n, bad,
                        texts.get(re.sub(r"\s*\(.*\)$", "", s.rule).lower(), ""),
                        "; ".join(f"{k}={v}" for k, v in ex[0].items()) if ex else "",
                        c.known_issue if c else ""])
            line = f"{status:<14}{s.rule:<22}{(c.what if c else ''):<62}{bad}/{n}"
            print(line)
            if status == "KNOWN ISSUE":
                print("              " + c.known_issue)
            if status in ("FAIL", "CHECK ERROR", "KNOWN ISSUE") and ex:
                keep = ("iteration", "game", "round", "weapon", "role", "fresh", "distance",
                        "total_attacks", "hit_target", "hits", "hit_sixes", "total_hits",
                        "ap_applied", "defense_target", "saves", "wounds", "wounds_allocated",
                        "phase", "roll_value", "reroll_value", "target", "move_type",
                        "distance_moved", "rule_name", "effect", "value", "error")
                print("              e.g. " + ", ".join(f"{k}={v}" for k, v in ex[0].items() if k in keep))
    rules = {}
    for s, c, n, bad, status, ex in results:
        rules.setdefault(s.rule, []).append(status)
    ok = sum(all(x == "PASS" for x in v) for v in rules.values())
    print(f"\n{len(rules)} rules, {len(results)} checks: " +
          ", ".join(f"{v} {k}" for k, v in sorted(counts.items())) +
          f". Rules fully passing: {ok}/{len(rules)}")
    if args.out:
        print(f"Logs, SQLite file and report.csv are in {out}")
    db.close()
    if tmp:
        tmp.cleanup()
    return 0 if set(counts) <= {"PASS", "KNOWN ISSUE"} else 1


if __name__ == "__main__":
    sys.exit(main())

"""Scenarios and checks for the rule scenario checker.

Each scenario is a 1v1 matchup that isolates one rule, plus checks written
from the official v3.6.1 rule text (not from the simulator's code).

Conventions the checks rely on:
  * Unit A's weapons end in "A", unit B's in "B", so a logged attack can be
    tied to its owner.
  * Tables: att (one row per weapon attack), roll (one row per die),
    trig (rule trigger log), mv (movement), mor (morale tests).
  * att.role is 'shoot', 'charge' (the charger's strikes) or 'strike_back'.
    att.fresh = 1 when the unit cannot be Fatigued or Shaken;
    att.fought_earlier = 1 when it already fought in this round.
  * In a check, {s} expands to "scenario = '<this scenario>'".
"""
from dataclasses import dataclass, field


@dataclass
class Check:
    what: str          # plain-English statement that must hold
    rows: str          # "table WHERE {s} AND ..." = rows the statement is about
    bad: str           # SQL condition that marks a row as wrong
    min_rows: int = 20  # fewer rows than this = NOT EXERCISED


@dataclass
class Scenario:
    rule: str
    name: str
    text: str          # official rule text
    a: str
    b: str
    checks: list = field(default_factory=list)
    iterations: int = 60


SCENARIOS = []


def unit(name, rules, *weapons, models=1, q=4, d=4, tough=24):
    r = ", ".join(x for x in ([f"Tough({tough})"] if tough else []) + ([rules] if rules else []))
    return f"{name} [{models}] Q{q}+ D{d}+ | 100pts | {r}\n" + "\n".join(weapons)


def add(rule, text, a, b, *checks, name=None, iterations=60):
    SCENARIOS.append(Scenario(rule, name or rule.replace(" ", "_").replace("(", "").replace(")", ""),
                              text, a, b, list(checks), iterations))


def blade(rules="", a=10, ap=0):
    parts = [f"A{a}"] + ([f"AP({ap})"] if ap else []) + ([rules] if rules else [])
    return f"BladeA ({', '.join(parts)})"


def gun(rules="", a=10, ap=0, rng=24):
    parts = [f"A{a}"] + ([f"AP({ap})"] if ap else []) + ([rules] if rules else [])
    return f"GunA ({rng}\", {', '.join(parts)})"


FIST = "FistB (A2)"
DUMMY = unit("Def", "", FIST)

# Row sets used again and again.
A_MELEE = "att WHERE {s} AND weapon = 'BladeA'"
A_CHARGE = A_MELEE + " AND role = 'charge'"
A_BACK = A_MELEE + " AND role = 'strike_back'"
A_SHOOT = "att WHERE {s} AND weapon = 'GunA'"
A_HITDICE = "roll WHERE {s} AND owner = 'A' AND phase = 'hit'"
SAME_ATTACK = ("r.matchup_id = att.matchup_id AND r.iteration = att.iteration AND r.game = att.game "
               "AND r.round = att.round AND r.attacker = att.attacker AND r.attack_seq = att.attack_seq")
ONES = f"(SELECT COUNT(*) FROM roll r WHERE {SAME_ATTACK} AND r.phase = 'defense' AND r.roll_value = 1)"
REGEN_DICE = f"(SELECT COUNT(*) FROM roll r WHERE {SAME_ATTACK} AND r.phase = 'regeneration')"
A_DEFDICE = "roll WHERE {s} AND owner = 'A' AND phase IN ('defense', 'rending_defense')"

# ---------------------------------------------------------------- baseline
add("(no rule)", "Baseline: Quality 4+ attacks against Defense 4+.",
    unit("Att", "", blade()), DUMMY,
    Check("Unfatigued attacks hit on 4+", A_MELEE + " AND fresh = 1", "hit_target <> 4"),
    Check("A hit die succeeds exactly when it meets the target", A_HITDICE,
          "(roll_value >= target) <> success AND roll_value NOT IN (1, 6)"),
    Check("A 6 always hits and a 1 always misses", A_HITDICE,
          "(roll_value = 6 AND success = 0) OR (roll_value = 1 AND success = 1)"),
    Check("One die rolled per attack", A_MELEE,
          "total_attacks <> (SELECT COUNT(*) FROM roll r WHERE r.matchup_id = att.matchup_id AND r.iteration = att.iteration "
          "AND r.game = att.game AND r.round = att.round AND r.attacker = att.attacker AND r.attack_seq = att.attack_seq AND r.phase = 'hit')"),
    Check("No extra hits without a rule", A_MELEE, "total_hits <> hits"),
    Check("Defense rolled on 4+ with no AP", A_MELEE + " AND total_hits > 0", "defense_target <> 4"),
    Check("Wounds = hits minus saves", A_MELEE, "wounds <> total_hits - saves"),
    Check("Each wound removes one point of Tough", A_MELEE, "wounds_allocated <> wounds"),
    Check("A unit that already fought this round is Fatigued and hits on 6", A_MELEE + " AND fought_earlier = 1",
          "hit_target <> 6", min_rows=5),
    name="Baseline")

# ---------------------------------------------------------------- hit rolls
add("Reliable", "Attacks at Quality 2+.",
    unit("Att", "", blade("Reliable")), DUMMY,
    Check("Unfatigued attacks hit on 2+", A_MELEE + " AND fresh = 1", "hit_target <> 2"))

add("Precise", "Gets +1 to hit rolls when attacking.",
    unit("Att", "", blade("Precise")), DUMMY,
    Check("Unfatigued attacks hit on 3+", A_MELEE + " AND fresh = 1", "hit_target <> 3"))

add("Thrust", "When charging, gets +1 to hit rolls and AP(+1) in melee.",
    unit("Att", "", blade("Thrust")), DUMMY,
    Check("Charging: hits on 3+", A_CHARGE + " AND fresh = 1", "hit_target <> 3"),
    Check("Charging: AP(1), so Defense 4+ saves on 5+", A_CHARGE + " AND total_hits > 0", "defense_target <> 5"),
    Check("Striking back: hits on 4+", A_BACK + " AND fresh = 1", "hit_target <> 4"),
    Check("Striking back: no AP", A_BACK + " AND total_hits > 0", "defense_target <> 4"))

add("Stealth", "When units where most models have this rule are shot from over 9\" away, enemy units get -1 to hit rolls.",
    unit("Att", "", gun()), unit("Def", "Stealth", FIST),
    Check("Shot from over 9\": hits on 5+", A_SHOOT + " AND distance > 9", "hit_target <> 5"),
    Check("Shot from 9\" or less: hits on 4+", A_SHOOT + " AND distance <= 9", "hit_target <> 4", min_rows=5))

# ---------------------------------------------------------------- extra hits
add("Furious", "When charging, unmodified result of 6 to hit deal 1 extra hit (only the original hit counts as a 6 for special rules).",
    unit("Att", "Furious", blade()), DUMMY,
    Check("Charging: one extra hit per 6", A_CHARGE, "total_hits <> hits + hit_sixes"),
    Check("Striking back: no extra hits", A_BACK, "total_hits <> hits"))

add("Surge", "For each unmodified result of 6 to hit, this weapon deals 1 extra hit (only the original hit counts as a 6 for special rules).",
    unit("Att", "", blade("Surge")), DUMMY,
    Check("One extra hit per 6, charging or not", A_MELEE, "total_hits <> hits + hit_sixes"))

add("Relentless", "When this model shoots at enemies over 9\" away, unmodified result of 6 to hit deal 1 extra hit (only the original hit counts as a 6 for special rules).",
    unit("Att", "Relentless", gun()), DUMMY,
    Check("Over 9\": one extra hit per 6", A_SHOOT + " AND distance > 9", "total_hits <> hits + hit_sixes"),
    Check("9\" or less: no extra hits", A_SHOOT + " AND distance <= 9", "total_hits <> hits", min_rows=5))

add("Blast(3)", "If the target is hit all models within 4\" of it are also hit by this weapon. (Each hit is multiplied by X, up to the number of models in the target.)",
    unit("Att", "", gun("Blast(3)", a=4)), unit("Def", "", FIST, models=5, tough=6),
    Check("Each hit becomes 3 hits against 3+ models", A_SHOOT + " AND defender_wounds_remaining + wounds_allocated > 12",
          "total_hits <> hits * 3"),
    name="Blast_vs_many")
add("Blast(3)", "As above, against a single model.",
    unit("Att", "", gun("Blast(3)", a=4)), DUMMY,
    Check("Against one model each hit stays one hit", A_SHOOT, "total_hits <> hits"),
    name="Blast_vs_one")

# ---------------------------------------------------------------- AP and defense
add("AP(2)", "Targets get -X to Defense rolls when blocking hits.",
    unit("Att", "", blade(ap=2)), DUMMY,
    Check("Defense 4+ saves on 6+ against AP(2)", A_MELEE + " AND total_hits > 0", "defense_target <> 6"),
    Check("A defense die saves exactly when it meets the target", A_DEFDICE,
          "(roll_value >= target) <> success AND roll_value NOT IN (1, 6)"))

add("AP(4)", "Targets get -X to Defense rolls when blocking hits. An unmodified 6 always saves.",
    unit("Att", "", blade(ap=4)), DUMMY,
    Check("A defense roll of 6 still saves against AP(4)", A_DEFDICE + " AND roll_value = 6", "success <> 1"),
    Check("Nothing below 6 saves", A_DEFDICE + " AND roll_value < 6", "success <> 0"))

add("Rending", "Ignores Regeneration, and for each unmodified result of 6 to hit, those hits get AP(+4).",
    unit("Att", "", blade("Rending")), unit("Def", "Regeneration", FIST),
    Check("Every 6 to hit becomes a rending hit", A_MELEE, "rending_hits <> hit_sixes"),
    Check("Rending hits are saved only on a 6", "roll WHERE {s} AND owner = 'A' AND phase = 'rending_defense'",
          "success <> (roll_value = 6)"),
    Check("Other hits are saved on 4+", "roll WHERE {s} AND owner = 'A' AND phase = 'defense'",
          "success <> (roll_value >= 4)"),
    Check("No Regeneration rolls against Rending", A_MELEE + " AND wounds > 0",
          "regen_saved <> 0 OR wounds_allocated <> wounds"))

add("Fracture", "For each unmodified result of 6 to hit, those hits get AP(+2).",
    unit("Att", "", blade("Fracture")), DUMMY,
    Check("Hits from a 6 are saved on 6+ (AP+2)", "roll WHERE {s} AND owner = 'A' AND phase = 'rending_defense'",
          "success <> (roll_value >= 6)"),
    Check("Other hits are saved on 4+", "roll WHERE {s} AND owner = 'A' AND phase = 'defense'",
          "success <> (roll_value >= 4)"),
    Check("Number of AP(+2) dice equals the 6s rolled to hit", A_MELEE, "rending_hits <> hit_sixes"))

add("Fortified", "When units where most models have this rule take hits, those hits count as having AP(-1), to a min. of AP(0).",
    unit("Att", "", blade(ap=2)), unit("Def", "Fortified", FIST),
    Check("AP(2) counts as AP(1): saves on 5+", A_MELEE + " AND total_hits > 0", "defense_target <> 5"),
    name="Fortified_vs_AP2")
add("Fortified", "As above, minimum AP(0).",
    unit("Att", "", blade()), unit("Def", "Fortified", FIST),
    Check("AP(0) stays AP(0): saves on 4+", A_MELEE + " AND total_hits > 0", "defense_target <> 4"),
    name="Fortified_vs_AP0")

add("Bane", "Ignores Regeneration, and when attacking, the target must re-roll unmodified Defense results of 6.",
    unit("Att", "", blade("Bane")), unit("Def", "Regeneration", FIST),
    Check("Every defense 6 is re-rolled", A_DEFDICE + " AND roll_value = 6", "reroll_value IS NULL"),
    Check("Nothing else is re-rolled", A_DEFDICE + " AND roll_value < 6", "reroll_value IS NOT NULL"),
    Check("A re-rolled die saves on the new result", A_DEFDICE + " AND roll_value = 6", "success <> (reroll_value >= 4)"),
    Check("No Regeneration against Bane", A_MELEE + " AND wounds > 0", "wounds_allocated <> wounds"))

add("Lacerate", "When attacking, the target must re-roll unmodified Defense results of 6.",
    unit("Att", "", blade("Lacerate")), unit("Def", "Regeneration", FIST),
    Check("Every defense 6 is re-rolled", A_DEFDICE + " AND roll_value = 6", "reroll_value IS NULL"),
    Check("Regeneration still applies (5+ per wound)", A_MELEE + " AND wounds > 0",
          "regen_target <> 5 OR wounds_allocated <> wounds - regen_saved"))

add("Shred", "For each unmodified result of 1 to block hits, this weapon deals 1 extra wound.",
    unit("Att", "", blade("Shred")), DUMMY,
    Check("Wounds taken = failed saves + defense rolls of 1", A_MELEE + " AND defender_wounds_remaining > 0",
          "wounds_allocated <> total_hits - saves + " + ONES))
add("Shred", "As above. The text does not say Shred ignores Regeneration.",
    unit("Att", "", blade("Shred")), unit("Def", "Regeneration", FIST),
    Check("Regeneration is still rolled, one die per wound", A_MELEE + " AND defender_wounds_remaining > 0 AND total_hits - saves + " + ONES + " > 0",
          "total_hits - saves + " + ONES + " <> " + REGEN_DICE),
    name="Shred_vs_Regeneration")

# ---------------------------------------------------------------- wounds
add("Deadly(3)", "Assign each wound to one model, and multiply it by X. These wounds don't carry over to other models if the original target is killed.",
    unit("Att", "", blade("Deadly(3)")), DUMMY,
    Check("Each wound does 3 to a single big model", A_MELEE + " AND defender_wounds_remaining > 0", "wounds_allocated <> wounds * 3"),
    name="Deadly_vs_tough")
add("Deadly(3)", "As above: no carry-over.",
    unit("Att", "", blade("Deadly(3)")), unit("Def", "", FIST, models=10, tough=0),
    Check("Against 1-wound models each wound kills exactly one model", A_MELEE + " AND defender_wounds_remaining > 0",
          "models_killed <> wounds"),
    name="Deadly_vs_small")

add("Regeneration", "When a unit where most models have this rule takes wounds, roll one die for each. On a 5+ it is ignored.",
    unit("Att", "", blade()), unit("Def", "Regeneration", FIST),
    Check("Rolled on 5+", A_MELEE + " AND wounds > 0", "regen_target <> 5"),
    Check("One die per wound", A_MELEE + " AND wounds > 0", "wounds <> " + REGEN_DICE),
    Check("Wounds taken = wounds minus successful rolls", A_MELEE + " AND wounds > 0", "wounds_allocated <> wounds - regen_saved"))

add("Plaguebound", "When a unit where most models have this rule takes wounds, roll one die for each. On a 6+ it is ignored.",
    unit("Att", "", blade()), unit("Def", "Plaguebound", FIST),
    Check("Rolled on 6+", A_MELEE + " AND wounds > 0", "regen_target <> 6"),
    Check("Wounds taken = wounds minus successful rolls", A_MELEE + " AND wounds > 0", "wounds_allocated <> wounds - regen_saved"))

# ---------------------------------------------------------------- movement
MOVES = "mv WHERE {s} AND who = 'A'"
add("(no rule)", "Baseline movement: Advance 6\", Rush/Charge 12\".",
    unit("Att", "", blade()), DUMMY,
    Check("Rush and Charge move at most 12\"", MOVES + " AND move_type IN ('rush', 'charge')", "ABS(distance_moved) > 12"),
    name="Baseline_move")
add("(no rule)", "Baseline movement for a shooting unit: Advance 6\".",
    unit("Att", "", gun(rng=18)), DUMMY,
    Check("Advance moves at most 6\"", MOVES + " AND move_type = 'advance'", "ABS(distance_moved) > 6"),
    name="Baseline_advance")
add("Fast", "Moves +2\" when using Advance, and +4\" when using Rush/Charge.",
    unit("Att", "Fast", blade()), DUMMY,
    Check("Rush and Charge move at most 16\"", MOVES + " AND move_type IN ('rush', 'charge')", "ABS(distance_moved) > 16"),
    Check("The extra 4\" is actually used at least once",
          "(SELECT {s} AS scenario_ok, MAX(ABS(distance_moved)) AS far FROM mv WHERE {s} AND who = 'A' AND move_type IN ('rush', 'charge')) WHERE 1",
          "far <= 12", min_rows=1))
add("Slow", "Moves -2\" when using Advance, and -4\" when using Rush/Charge.",
    unit("Att", "Slow", blade()), DUMMY,
    Check("Rush and Charge move at most 8\"", MOVES + " AND move_type IN ('rush', 'charge')", "ABS(distance_moved) > 8"))

# ---------------------------------------------------------------- morale
add("Fearless", "When a unit where most models have this rule fails a Morale Test, roll one die. On a 4+ it counts as passed instead.",
    unit("Att", "", blade(a=16, ap=2)), unit("Def", "Fearless", FIST, models=10, tough=0, q=5),
    Check("Every failed Morale Test gets the extra roll", "mor WHERE {s} AND who = 'B' AND morale_passed = 0", "had_fearless_reroll <> 1"),
    Check("The extra roll passes on 4+", "mor WHERE {s} AND who = 'B' AND had_fearless_reroll = 1",
          "fearless_passed <> (fearless_roll >= 4) OR final_passed <> fearless_passed"),
    Check("No extra roll after a passed test", "mor WHERE {s} AND who = 'B' AND morale_passed = 1", "had_fearless_reroll <> 0"))

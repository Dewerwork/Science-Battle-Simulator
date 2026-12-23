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
    known_issue: str = ""  # set when the simulator is known to get this wrong; reported, but does not fail the test run


@dataclass
class Scenario:
    rule: str
    name: str
    text: str          # official rule text
    a: str
    b: str
    checks: list = field(default_factory=list)
    iterations: int = 60
    faction_a: str = ""  # army book name; needed for spells and faction-dependent rules
    faction_b: str = ""


SCENARIOS = []


def unit(name, rules, *weapons, models=1, q=4, d=4, tough=24):
    r = ", ".join(x for x in ([f"Tough({tough})"] if tough else []) + ([rules] if rules else []))
    return f"{name} [{models}] Q{q}+ D{d}+ | 100pts | {r}\n" + "\n".join(weapons)


def add(rule, text, a, b, *checks, name=None, iterations=60, faction_a="", faction_b=""):
    SCENARIOS.append(Scenario(rule, name or rule.replace(" ", "_").replace("(", "").replace(")", ""),
                              text, a, b, list(checks), iterations, faction_a, faction_b))


def blade(rules="", a=10, ap=0):
    parts = [f"A{a}"] + ([f"AP({ap})"] if ap else []) + ([rules] if rules else [])
    return f"BladeA ({', '.join(parts)})"


def gun(rules="", a=10, ap=0, rng=24):
    parts = [f"A{a}"] + ([f"AP({ap})"] if ap else []) + ([rules] if rules else [])
    return f"GunA ({rng}\", {', '.join(parts)})"


FIST = "FistB (A2)"
DUMMY = unit("Def", "", FIST)
RUNNER = unit("Def", "Fast", FIST)     # charges 16", so it gets a charge in round 1
SITTER = unit("Def", "Immobile", FIST)  # cannot charge, so nobody keeps out of its reach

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
    unit("Att", "Fast", blade()), SITTER,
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
    Check("Every failed Morale Test gets the extra roll", "mor WHERE {s} AND who = 'B' AND morale_passed = 0 AND old_status <> 'shaken'", "had_fearless_reroll <> 1"),
    Check("The extra roll passes on 4+", "mor WHERE {s} AND who = 'B' AND had_fearless_reroll = 1",
          "fearless_passed <> (fearless_roll >= 4) OR final_passed <> fearless_passed"),
    Check("No extra roll after a passed test", "mor WHERE {s} AND who = 'B' AND morale_passed = 1", "had_fearless_reroll <> 0"))


# =====================================================================
# Batch 2: attack and defense rules
# =====================================================================
def hits_on(t, rows, when=""):
    return Check(f"{when}hits on {t}+", rows + " AND fresh = 1", f"hit_target <> {t}")


def saves_on(t, rows, when=""):
    return Check(f"{when}target saves on {t}+", rows + " AND total_hits > 0", f"defense_target <> {t}")


def extra_per_six(rows, when=""):
    return Check(f"{when}one extra hit per 6", rows, "total_hits <> hits + hit_sixes")


def no_extra(rows, when=""):
    return Check(f"{when}no extra hits", rows, "total_hits <> hits")


def sixes_rerolled(dice=A_DEFDICE, when=""):
    return [Check(f"{when}every defense 6 is re-rolled", dice + " AND roll_value = 6", "reroll_value IS NULL"),
            Check(f"{when}nothing else is re-rolled", dice + " AND roll_value < 6", "reroll_value IS NOT NULL")]


def no_rerolls(dice=A_DEFDICE, when=""):
    return Check(f"{when}no defense die is re-rolled", dice, "reroll_value IS NOT NULL")


def good_saves_rerolled(dice=A_DEFDICE, when=""):
    return [Check(f"{when}every successful 4-6 is re-rolled", dice + " AND roll_value >= 4 AND roll_value >= target", "reroll_value IS NULL"),
            Check(f"{when}failed dice are not re-rolled", dice + " AND (roll_value < 4 OR roll_value < target)", "reroll_value IS NOT NULL")]


def ignores_wounds(t, rows=A_MELEE):
    return [Check(f"One die per wound, ignored on {t}+", rows + " AND wounds > 0", f"regen_target <> {t} OR wounds <> " + REGEN_DICE),
            Check("Wounds taken = wounds minus successful rolls", rows + " AND wounds > 0 AND defender_wounds_remaining > 0",
                  "wounds_allocated <> wounds - regen_saved")]


def no_wound_rolls(rows=A_MELEE):
    return Check("No wound-ignoring roll is made", rows + " AND wounds > 0 AND defender_wounds_remaining > 0",
                 REGEN_DICE + " <> 0 OR wounds_allocated <> wounds")


def at_least_once(what, table_where, expr, at_least):
    """Passes when MAX/SUM style expr over the rows reaches at_least."""
    return Check(what, f"(SELECT {expr} AS v FROM {table_where}) WHERE 1", f"v IS NULL OR v < {at_least}", min_rows=1)


A_FAR = A_SHOOT + " AND distance > 9"
BIG = unit("Def", "", FIST)                       # one model, Tough(24)
SMALL = unit("Def", "", FIST, models=10, tough=0)  # ten 1-wound models
CLOSEST = "When this model shoots/charges the closest valid target (always the case in a 1v1), "

# ------------------------------------------------------------ hit modifiers
add("Good Shot", "This model gets +1 to hit rolls when shooting.",
    unit("Att", "Good Shot", gun()), DUMMY, hits_on(3, A_SHOOT, "Shooting: "))
add("Bad Shot", "This model gets -1 to hit rolls when shooting.",
    unit("Att", "Bad Shot", gun()), DUMMY, hits_on(5, A_SHOOT, "Shooting: "))
add("Imprecise", "Gets -1 to hit rolls when attacking.",
    unit("Att", "", blade("Imprecise")), DUMMY, hits_on(5, A_MELEE))
add("Precision Fighter", "This model gets +1 to hit rolls in melee.",
    unit("Att", "Precision Fighter", blade()), DUMMY, hits_on(3, A_MELEE, "Melee: "))
add("Precision Fighter", "As above: no bonus when shooting.",
    unit("Att", "Precision Fighter", gun()), DUMMY, hits_on(4, A_SHOOT, "Shooting: "), name="Precision_Fighter_shooting")
add("Precision Fighter Aura", "This model and its unit get +1 to hit rolls in melee.",
    unit("Att", "Precision Fighter Aura", blade()), DUMMY, hits_on(3, A_MELEE, "Melee: "))
add("Precision Shooter Aura", "This model and its unit get +1 to hit rolls when shooting.",
    unit("Att", "Precision Shooter Aura", gun()), DUMMY, hits_on(3, A_SHOOT, "Shooting: "))
for r in ("Precision Charge", "Precision Charge Aura"):
    add(r, "Gets +1 to hit rolls when charging.",
        unit("Att", r, blade()), DUMMY, hits_on(3, A_CHARGE, "Charging: "), hits_on(4, A_BACK, "Striking back: "))
add("Instinctive", "When this model is activated, if it is able to shoot/charge an enemy unit, then it must immediately attack the closest valid target and gets +1 to hit rolls for that attack.",
    unit("Att", "Instinctive", blade()), DUMMY, hits_on(3, A_CHARGE, "Charging: "), hits_on(4, A_BACK, "Striking back: "))
add("Evasive", "Enemies get -1 to hit rolls when attacking units where most models have this rule.",
    unit("Att", "", blade()), unit("Def", "Evasive", FIST), hits_on(5, A_MELEE))
add("Evasive Aura", "This model and its unit get Evasive.",
    unit("Att", "", gun()), unit("Def", "Evasive Aura", FIST), hits_on(5, A_SHOOT, "Shooting: "))
add("Dodge", "If most models in this unit have this rule, as long as they aren't Fatigued, enemy units get -1 to hit rolls in melee against them.",
    unit("Att", "", blade()), unit("Def", "Dodge", FIST),
    Check("Charging an unfatigued Dodge unit: hits on 5+", A_CHARGE + " AND fresh = 1 AND enemy_fresh = 1", "hit_target <> 5"),
    Check("Striking back after it charged (Fatigued only once the melee ends): hits on 5+", A_BACK + " AND fresh = 1 AND enemy_fresh = 1", "hit_target <> 5"))
add("Dodge", "As above: melee only.",
    unit("Att", "", gun()), unit("Def", "Dodge", FIST), hits_on(4, A_SHOOT, "Shooting: "), name="Dodge_vs_shooting")
STILL = "If most models in this unit have this rule, enemy units shooting/charging them get -1 to hit rolls, as long as during this round this unit hasn't activated yet or activated but didn't move during its activation."
for r in ("Changebound", "Machine-Fog", "Screened"):
    add(r, STILL, unit("Att", "", gun()), unit("Def", r, FIST),
        hits_on(5, A_SHOOT + " AND enemy_moved = 0", "Shot before it moved: "),
        hits_on(4, A_SHOOT + " AND enemy_moved = 1", "Shot after it moved: "), name=r + "_shot")
    add(r, STILL, unit("Att", "Fast", blade()), unit("Def", r, FIST),
        hits_on(5, A_CHARGE + " AND enemy_moved = 0", "Charged before it moved: "),
        hits_on(4, A_CHARGE + " AND enemy_moved = 1", "Charged after it moved: "),
        hits_on(4, A_BACK, "Attacker striking back: "), name=r + "_charged")
add("Stealth Aura", "This model and its unit get Stealth.",
    unit("Att", "", gun()), unit("Def", "Stealth Aura", FIST), hits_on(5, A_FAR, "Shot from over 9\": "))

EITHER = "(hit_target = 3) + (defense_target = 5) <> 1"
for r, t in (("Versatile Expert", "When this unit is activated, pick one effect: until the end of the activation all models with this rule in this unit either get AP(+1) on their weapons, or get +1 to hit rolls."),
             ("Watchborn", "When this unit is activated, pick one effect: until the end of the activation, when shooting/charging the closest valid target, all models with this rule in it either get AP(+1) on their weapons or get +1 to hit rolls."),
             ("Versatile Warrior", "Same text as Watchborn."),
             ("Unpredictable Fighter", "When in melee, roll one die and apply one effect to all models with this rule: on a 1-3 they get AP(+1) on their weapons, and on a 4-6 they get +1 to hit rolls instead."),
             ("Unpredictable", "When attacking, roll one die and apply one effect to all models with this rule: on a 1-3 they get AP(+1) on their weapons, and on a 4-6 they get +1 to hit rolls instead.")):
    add(r, t, unit("Att", r, blade()), DUMMY,
        Check("Charging: exactly one of +1 to hit or AP(+1)", A_CHARGE + " AND fresh = 1 AND total_hits > 0", EITHER))
add("Unpredictable Shooter", "When shooting, roll one die and apply one effect to all models with this rule: on a 1-3 they get AP(+1) on their weapons, and on a 4-6 they get +1 to hit rolls instead.",
    unit("Att", "Unpredictable Shooter", gun()), DUMMY,
    Check("Shooting: exactly one of +1 to hit or AP(+1)", A_SHOOT + " AND total_hits > 0", EITHER),
    at_least_once("Both outcomes happen", A_SHOOT + " AND total_hits > 0", "COUNT(DISTINCT hit_target)", 2))

# ------------------------------------------------------------ extra hits and attacks
for r in ("Ferocious", "Devout"):
    add(r, CLOSEST + "unmodified result of 6 to hit deal 1 extra hit (only the original hit counts as a 6 for special rules).",
        unit("Att", r, blade()), DUMMY, extra_per_six(A_CHARGE, "Charging: "), no_extra(A_BACK, "Striking back: "))
add("Targeting Visor", "When this model shoots the closest valid target, unmodified result of 6 to hit deal 1 extra hit.",
    unit("Att", "Targeting Visor", gun()), DUMMY, extra_per_six(A_SHOOT, "Shooting: "))
add("Targeting Visor", "As above: shooting only.",
    unit("Att", "Targeting Visor", blade()), DUMMY, no_extra(A_MELEE, "Melee: "), name="Targeting_Visor_melee")
add("Furious Aura", "This model and its unit get Furious.",
    unit("Att", "Furious Aura", blade()), DUMMY, extra_per_six(A_CHARGE, "Charging: "), no_extra(A_BACK, "Striking back: "))
add("Relentless Aura", "This model and its unit get Relentless.",
    unit("Att", "Relentless Aura", gun()), DUMMY, extra_per_six(A_FAR, "Over 9\": "))

XTRA = "trig WHERE {s} AND owner = 'A' AND rule_name = 'ExtraAttacks'"
for r in ("Bloodborn", "Clan Warrior", "Primal", "Predator"):
    add(r, "For each unmodified roll of 6 to hit when attacking, this model may roll +1 attack with that weapon. This rule doesn't apply to newly generated attacks.",
        unit("Att", r, blade()), DUMMY,
        Check("One extra attack rolled per 6", XTRA + " AND effect = 'attacks_rolled'", "value <> hit_sixes"),
        Check("Extra attacks are rolled every time there is a 6",
              A_MELEE + " AND hit_sixes > 0", "NOT EXISTS (SELECT 1 FROM trig t WHERE t.matchup_id = att.matchup_id AND t.iteration = att.iteration AND t.game = att.game "
              "AND t.round = att.round AND t.attacker = att.attacker AND t.attack_seq = att.attack_seq AND t.rule_name = 'ExtraAttacks')"),
        Check("Total hits = first hits + hits from the extra attacks", XTRA + " AND effect = 'hits'", "total_hits <> hits + value"),
        Check("No extra attacks without a 6", A_MELEE + " AND hit_sixes = 0", "total_hits <> hits"))
add("Predator Shooter", "For each unmodified roll of 6 to hit when shooting, this model may roll +1 attack with that weapon.",
    unit("Att", "Predator Shooter", gun()), DUMMY,
    Check("One extra attack rolled per 6", XTRA + " AND effect = 'attacks_rolled'", "value <> hit_sixes"),
    Check("Total hits = first hits + hits from the extra attacks", XTRA + " AND effect = 'hits'", "total_hits <> hits + value"))

IMPACT = "att WHERE {s} AND weapon = 'Impact' AND owner = 'A'"
add("Impact(3)", "When charging, before either unit attacks, roll X dice, unless this unit is Fatigued. For each 2+ the target takes 1 hit.",
    unit("Att", "Impact(3)", blade()), DUMMY,
    Check("Rolls 3 dice that hit on 2+", IMPACT, "total_attacks <> 3 OR hit_target <> 2"),
    Check("Impact hits have no AP", IMPACT + " AND total_hits > 0", "defense_target <> 4"),
    Check("Only rolled when charging", IMPACT, "role <> 'charge'"),
    Check("Rolled on every unfatigued charge", A_CHARGE + " AND fresh = 1",
          "NOT EXISTS (SELECT 1 FROM att i WHERE i.matchup_id = att.matchup_id AND i.iteration = att.iteration AND i.game = att.game "
          "AND i.round = att.round AND i.attacker = att.attacker AND i.weapon = 'Impact')"),
    Check("Not rolled when Fatigued", A_CHARGE + " AND fought_earlier = 1",
          "EXISTS (SELECT 1 FROM att i WHERE i.matchup_id = att.matchup_id AND i.iteration = att.iteration AND i.game = att.game "
          "AND i.round = att.round AND i.attacker = att.attacker AND i.weapon = 'Impact')", min_rows=5))
HIMPACT = "att WHERE {s} AND weapon = 'Heavy Impact' AND owner = 'A'"
add("Heavy Impact(3)", "Counts as having Impact(X) with hits that have AP(1).",
    unit("Att", "Heavy Impact(3)", blade()), DUMMY,
    Check("Rolls 3 dice that hit on 2+", HIMPACT, "total_attacks <> 3 OR hit_target <> 2"),
    Check("Hits have AP(1)", HIMPACT + " AND total_hits > 0", "defense_target <> 5"))

# ------------------------------------------------------------ AP
D2 = unit("Def", "", FIST, d=2)
SIXDICE = "roll WHERE {s} AND owner = 'A' AND phase = 'rending_defense'"
PLAINDICE = "roll WHERE {s} AND owner = 'A' AND phase = 'defense'"
for r, bonus in (("Rending", 4), ("Shatter", 3), ("Fracture", 2)):
    add(r, f"For each unmodified result of 6 to hit, those hits get AP(+{bonus}).",
        unit("Att", "", blade(r)), D2,
        Check(f"Against Defense 2+, hits from a 6 are saved on {2 + bonus}+", SIXDICE, f"success <> (roll_value >= {2 + bonus})"),
        Check("Other hits are saved on 2+", PLAINDICE, "success <> (roll_value >= 2)"),
        Check("One boosted hit per 6", A_MELEE, "rending_hits <> hit_sixes"), name=r + "_vs_D2")
for r in ("Havocbound", "Piercing Charge"):
    add(r, (CLOSEST + "its weapons get AP(+1).") if r == "Havocbound" else "This model gets AP(+1) on its weapons when charging.",
        unit("Att", r, blade()), DUMMY, saves_on(5, A_CHARGE, "Charging: "), saves_on(4, A_BACK, "Striking back: "))
add("Piercing Fighter Aura", "This model and its unit get AP(+1) on its weapons in melee.",
    unit("Att", "Piercing Fighter Aura", blade()), DUMMY, saves_on(5, A_MELEE, "Melee: "))
add("Piercing Shooter Aura", "This model and its unit get AP(+1) on its weapons when shooting.",
    unit("Att", "Piercing Shooter Aura", gun()), DUMMY, saves_on(5, A_SHOOT, "Shooting: "))
add("Melee Slayer", "When charging, this model's weapons get AP(+2) if most models in the target have Tough(3) or higher.",
    unit("Att", "Melee Slayer", blade()), BIG, saves_on(6, A_CHARGE, "Charging a Tough(3)+ target: "), saves_on(4, A_BACK, "Striking back: "))
add("Melee Slayer", "As above: no bonus against small models.",
    unit("Att", "Melee Slayer", blade()), SMALL, saves_on(4, A_CHARGE, "Charging 1-wound models: "), name="Melee_Slayer_vs_small")
add("Disintegrate", "Ignores Regeneration, and when attacking units where most models have Tough(3) or higher, this weapon gets AP(+2).",
    unit("Att", "", blade("Disintegrate")), unit("Def", "Regeneration", FIST),
    saves_on(6, A_MELEE, "Against Tough(3)+: "), no_wound_rolls())
add("Disintegrate", "As above: no AP bonus against small models.",
    unit("Att", "", blade("Disintegrate")), SMALL, saves_on(4, A_MELEE, "Against 1-wound models: "), name="Disintegrate_vs_small")
add("Puncture", "Ignores Regeneration, and when attacking units where most models have Defense 2+ to Defense 3+, this weapon gets AP(+2).",
    unit("Att", "", blade("Puncture")), unit("Def", "Regeneration", FIST, d=3),
    saves_on(5, A_MELEE, "Against Defense 3+: "), no_wound_rolls())
add("Puncture", "As above: no AP bonus against Defense 4+.",
    unit("Att", "", blade("Puncture")), DUMMY, saves_on(4, A_MELEE, "Against Defense 4+: "), name="Puncture_vs_D4")
add("Purge", "When attacking units that are Shaken or Fatigued, this weapon gets AP(+2).",
    unit("Att", "", blade("Purge")), DUMMY,
    saves_on(6, A_MELEE + " AND fought_earlier = 1", "Target already fought this round (Fatigued): "),
    Check("Fresh target: saves on 4+", A_MELEE + " AND enemy_fresh = 1 AND role = 'charge' AND total_hits > 0", "defense_target <> 4"))
HALF = "defender_wounds_remaining + wounds_allocated"
add("Destructive", "When attacking units with more than half of their total size or Tough value (for single-model units), those hits get AP(+1).",
    unit("Att", "", blade("Destructive")), DUMMY,
    saves_on(5, A_MELEE + f" AND {HALF} > 12", "Target above half its Tough(24): "),
    saves_on(4, A_MELEE + f" AND {HALF} <= 12", "Target at half or below: "))
add("Decimate", "When attacking units with more than half of their total size or Tough value (for single-model units), the target must re-roll unmodified Defense results of 6.",
    unit("Att", "", blade("Decimate")), DUMMY,
    *sixes_rerolled(A_DEFDICE + " AND defender_wounds_before > 12", "Target above half: "),
    no_rerolls(A_DEFDICE + " AND defender_wounds_before <= 12", "Target at half or below: "))
add("Hazardous", "Gets AP(4), but on unmodified results of 1 to hit this model takes one wound, or X wounds if this weapon has the Blast(X)/Deadly(X) rule.",
    unit("Att", "", blade("Hazardous")), D2,
    saves_on(6, A_MELEE, "AP(4) against Defense 2+: "),
    Check("The attacker takes one wound per 1 rolled to hit", "trig WHERE {s} AND rule_name = 'Hazardous' AND owner = 'A'",
          "value <> (SELECT COUNT(*) FROM roll r WHERE r.matchup_id = trig.matchup_id AND r.iteration = trig.iteration AND r.game = trig.game "
          "AND r.round = trig.round AND r.attacker = trig.attacker AND r.attack_seq = trig.attack_seq AND r.phase = 'hit' AND r.roll_value = 1)"),
    Check("Self-wounds are logged whenever a 1 is rolled", A_HITDICE + " AND roll_value = 1",
          "NOT EXISTS (SELECT 1 FROM trig t WHERE t.matchup_id = roll.matchup_id AND t.iteration = roll.iteration AND t.game = roll.game "
          "AND t.round = roll.round AND t.attacker = roll.attacker AND t.attack_seq = roll.attack_seq AND t.rule_name = 'Hazardous')"))

# ------------------------------------------------------------ defender rules
for r in ("Guardian", "Primeborn", "Fortified Aura"):
    add(r, "When units where most models have this rule take hits, those hits count as having AP(-1), to a min. of AP(0).",
        unit("Att", "", blade(ap=2)), unit("Def", r, FIST), saves_on(5, A_MELEE, "AP(2) counts as AP(1): "))
add("Enhanced Guardian", "If most models in this unit have Guardian, hits they take count as having AP(-2) from Guardian (instead of only AP(-1)).",
    unit("Att", "", blade(ap=2)), unit("Def", "Guardian, Enhanced Guardian", FIST), saves_on(4, A_MELEE, "AP(2) counts as AP(0): "))
add("Shielded", "Units where most models have this rule get +1 to Defense rolls against hits that are not from spells.",
    unit("Att", "", blade()), unit("Def", "Shielded", FIST), saves_on(3, A_MELEE))
add("Shielded Aura", "This model and its unit get Shielded.",
    unit("Att", "", blade()), unit("Def", "Shielded Aura", FIST), saves_on(3, A_MELEE))
add("Sturdy", "If most models in this unit have this rule, they get +1 to Defense rolls, as long as during this round this unit hasn't activated yet or activated but didn't move during its activation.",
    unit("Att", "", gun()), unit("Def", "Sturdy", FIST),
    saves_on(3, A_SHOOT + " AND enemy_moved = 0", "Before it moved: "), saves_on(4, A_SHOOT + " AND enemy_moved = 1", "After it moved: "))
add("Unstoppable", "This weapon ignores Regeneration, and ignores all negative modifiers which are not from this model's special rules.",
    unit("Att", "", blade("Unstoppable", ap=2)), unit("Def", "Regeneration, Fortified, Evasive", FIST),
    no_wound_rolls(), saves_on(6, A_MELEE, "Fortified does not reduce its AP(2): "), hits_on(4, A_MELEE, "Evasive is ignored: "))
add("Ignores Regeneration", "This weapon ignores Regeneration.",
    unit("Att", "", blade("Ignores Regeneration")), unit("Def", "Regeneration", FIST), no_wound_rolls())

# ------------------------------------------------------------ defense re-rolls
for r in ("Mischievous", "Scrapper"):
    add(r, "When attacking, targets must re-roll unmodified Defense results of 6 when blocking hits from this model's weapons.",
        unit("Att", r, blade()), DUMMY, *sixes_rerolled())
add("Smash", "When attacking units over half of this weapon's range away, the target must re-roll unmodified Defense results of 6.",
    unit("Att", "", gun("Smash")), DUMMY,
    *sixes_rerolled(A_DEFDICE + " AND distance > 12", "Over 12\" with a 24\" gun: "),
    no_rerolls(A_DEFDICE + " AND distance <= 12", "12\" or closer: "))
add("Fragment", "When attacking units where most models have Defense 4+ to Defense 6+, the target must re-roll successful unmodified Defense results of 4-6.",
    unit("Att", "", blade("Fragment")), DUMMY, *good_saves_rerolled(when="Against Defense 4+: "))
add("Fragment", "As above: nothing against Defense 3+.",
    unit("Att", "", blade("Fragment")), unit("Def", "", FIST, d=3), no_rerolls(when="Against Defense 3+: "), name="Fragment_vs_D3")
add("Reap", "When attacking units that are Shaken or Fatigued, the target must re-roll successful unmodified Defense results of 4-6.",
    unit("Att", "", blade("Reap")), DUMMY,
    *good_saves_rerolled(A_DEFDICE + " AND fought_earlier = 1", "Fatigued target: "),
    no_rerolls(A_DEFDICE + " AND enemy_fresh = 1 AND role = 'charge'", "Fresh target: "))
add("Obliterate", "Ignores Regeneration, and when attacking units where most models have Tough(3) or higher, the target must re-roll successful unmodified Defense results of 4-6.",
    unit("Att", "", blade("Obliterate")), unit("Def", "Regeneration", FIST),
    *good_saves_rerolled(when="Against Tough(3)+: "), no_wound_rolls())
add("Obliterate", "As above: no re-rolls against small models.",
    unit("Att", "", blade("Obliterate")), SMALL, no_rerolls(when="Against 1-wound models: "), name="Obliterate_vs_small")

# ------------------------------------------------------------ ignoring wounds
for r, t in (("Self-Repair", 6), ("Protected", 6), ("Protected Aura", 6), ("Regeneration Aura", 5)):
    add(r, f"When a unit where most models have this rule takes wounds, roll one die for each. On a {t}+ it is ignored.",
        unit("Att", "", blade()), unit("Def", r, FIST), *ignores_wounds(t))
add("Enhanced Plaguebound", "If most models in this unit have Plaguebound, they ignore wounds on rolls of 5-6 from Plaguebound (instead of only on 6+).",
    unit("Att", "", blade()), unit("Def", "Plaguebound, Enhanced Plaguebound", FIST), *ignores_wounds(5))

# ------------------------------------------------------------ movement
def speed(rule, text, rush, extra_used, charge=None, tag=""):
    charge = charge or rush
    add(rule, text, unit("Att", rule + tag, blade()), SITTER,
        Check(f"Rush moves at most {rush}\"", MOVES + " AND move_type = 'rush'", f"ABS(distance_moved) > {rush}"),
        Check(f"Charge moves at most {charge}\"", MOVES + " AND move_type = 'charge'", f"ABS(distance_moved) > {charge}"),
        at_least_once("The bonus is actually used", MOVES + " AND move_type IN ('rush', 'charge')", "MAX(ABS(distance_moved))", extra_used))


for r in ("Scurry", "Agile", "Lustbound"):
    speed(r, "Moves +1\" when using Advance, and +2\" when using Rush/Charge.", 14, 13)
speed("Fast Aura", "This model and its unit moves +2\" when using Advance actions and +4\" when using Rush/Charge actions.", 16, 13)


# =====================================================================
# Batch 3: movement, deployment, range, strike order, morale
# =====================================================================
def never(what, table_where):
    """Passes when no row matches at all."""
    return Check(what, f"(SELECT COUNT(*) AS v FROM {table_where}) WHERE 1", "v > 0", min_rows=1)


STATUE = unit("Def", "Immobile", "RockB (30\", A1)")   # never moves, sits 24" away
CRAWLER = unit("Def", "Slow", FIST)                    # rushes only 8", leaving a 16" gap
SAME_ACT = ("i.matchup_id = att.matchup_id AND i.iteration = att.iteration AND i.game = att.game "
            "AND i.round = att.round AND i.attacker = att.attacker")

# ------------------------------------------------------------ movement
add("Rapid Charge", "This model moves +4\" when using Charge actions.",
    unit("Att", "Rapid Charge", blade()), CRAWLER,
    Check("Charge moves at most 16\"", MOVES + " AND move_type = 'charge'", "ABS(distance_moved) > 16"),
    Check("Rush is unchanged, at most 12\"", MOVES + " AND move_type = 'rush'", "ABS(distance_moved) > 12"),
    at_least_once("A charge longer than 12\" happens", MOVES + " AND move_type = 'charge'", "MAX(ABS(distance_moved))", 13))
add("Rapid Charge Aura", "This model and its unit moves +4\" when using Charge actions.",
    unit("Att", "Rapid Charge Aura", blade()), CRAWLER,
    Check("Charge moves at most 16\"", MOVES + " AND move_type = 'charge'", "ABS(distance_moved) > 16"),
    at_least_once("A charge longer than 12\" happens", MOVES + " AND move_type = 'charge'", "MAX(ABS(distance_moved))", 13))
for r in ("Rapid Advance", "Rapid Advance Aura"):
    add(r, "This model moves +4\" when using Advance actions.",
        unit("Att", r, gun(rng=28)), STATUE,
        Check("Advance moves at most 10\"", MOVES + " AND move_type = 'advance'", "ABS(distance_moved) > 10"),
        at_least_once("An advance longer than 6\" happens", MOVES + " AND move_type = 'advance'", "MAX(ABS(distance_moved))", 7))
add("Musician", "This model and its unit moves +1\" when using move actions.",
    unit("Att", "Musician", blade()), STATUE,
    Check("Rush moves at most 13\"", MOVES + " AND move_type = 'rush'", "ABS(distance_moved) > 13"),
    at_least_once("A 13\" rush happens", MOVES + " AND move_type = 'rush'", "MAX(ABS(distance_moved))", 13))
add("Enhanced Lustbound", "If this model has Lustbound, it moves +2\" on Advance and +4\" on Rush/Charge from Lustbound (instead of only +1\" and +2\").",
    unit("Att", "Lustbound, Enhanced Lustbound", blade()), STATUE,
    Check("Rush moves at most 16\"", MOVES + " AND move_type = 'rush'", "ABS(distance_moved) > 16"),
    at_least_once("A rush longer than 14\" happens", MOVES + " AND move_type = 'rush'", "MAX(ABS(distance_moved))", 15))
add("Swift", "This model may ignore the Slow rule.",
    unit("Att", "Slow, Swift", blade()), STATUE,
    Check("Rush moves at most 12\"", MOVES + " AND move_type = 'rush'", "ABS(distance_moved) > 12"),
    at_least_once("A rush longer than Slow's 8\" happens", MOVES + " AND move_type = 'rush'", "MAX(ABS(distance_moved))", 9))
add("Swift Aura", "This model and its unit get Swift.",
    unit("Att", "Slow, Swift Aura", blade()), STATUE,
    at_least_once("A rush longer than Slow's 8\" happens", MOVES + " AND move_type = 'rush'", "MAX(ABS(distance_moved))", 9))
add("Immobile", "May not move or be moved, and may only use Hold actions.",
    unit("Att", "Immobile", gun(rng=30)), DUMMY,
    never("The unit never moves", "mv WHERE {s} AND who = 'A'"),
    Check("It still shoots", A_SHOOT, "0"))

# ------------------------------------------------------------ weapon range
RANGE_TEXT = "This model gets +{}\" range when shooting."
OUTPOST = unit("Def", "Immobile, Scout", "RockB (30\", A1)")   # deploys 9" forward: 15" from an Immobile shooter
for r, bonus, base in (("Highborn", 4, 11), ("Increased Shooting Range", 6, 9), ("Increased Shooting Range Aura", 6, 9)):
    add(r, RANGE_TEXT.format(bonus), unit("Att", "Immobile, " + r, gun(rng=base)), OUTPOST,
        at_least_once(f"A {base}\" gun reaches a target 15\" away", A_SHOOT + " AND distance = 15", "COUNT(*)", 20))
add("(no rule)", "Baseline range: a 11\" gun cannot shoot a target 15\" away.",
    unit("Att", "Immobile", gun(rng=11)), OUTPOST,
    never("No shots at all", A_SHOOT), name="Baseline_range")
DARK = "If most models in this unit have this rule, when they are targeted by an enemy unit for shooting/charging, that unit gets -4\"/-2\" range to a min. of 6\", as long as during this round this unit hasn't activated yet or activated but didn't move during its activation."
for r in ("Darkborn", "Shadowborn"):
    add(r, DARK, unit("Att", "Immobile", gun(rng=17)), unit("Def", "Immobile, Scout, " + r, "RockB (30\", A1)"),
        never("A 17\" gun cannot shoot it from 15\" (range counts as 13\")", A_SHOOT))
add("Pierce", "Ignores all positive Defense modifiers on the target, and when attacking units over half of this weapon's range away, this weapon gets AP(+1).",
    unit("Att", "", gun("Pierce")), unit("Def", "Shielded", FIST),
    saves_on(5, A_SHOOT + " AND distance > 12", "Over 12\" with a 24\" gun: Shielded ignored and AP(+1), "),
    saves_on(4, A_SHOOT + " AND distance <= 12", "12\" or closer: Shielded ignored, no AP, "))
add("Limited", "May only be used once per game.",
    unit("Att", "", gun("Limited")), DUMMY,
    Check("The weapon is used at most once per game",
          "(SELECT scenario, matchup_id, iteration, game, COUNT(*) AS uses FROM att WHERE {s} AND weapon = 'GunA' GROUP BY 1, 2, 3, 4) WHERE {s}",
          "uses > 1"))
add("Artillery", "When this model uses Hold actions and shoots at enemies over 12\" away, it gets +1 to hit rolls.",
    unit("Att", "Artillery, Immobile", gun(rng=30)), DUMMY,
    hits_on(3, A_SHOOT + " AND distance > 12 AND self_moved = 0", "Holding, target over 12\" away: "),
    hits_on(4, A_SHOOT + " AND distance <= 12", "Target 12\" or closer: "))

# ------------------------------------------------------------ deployment
ARRIVE = "rnd WHERE {s} AND who = 'A'"
AMB = "May be set aside before deployment. At the start of any round after the first, may be deployed anywhere over 9\" away from enemy units. Units that deploy via Ambush can't seize or contest objectives on the round they deploy."
for r, gap, t in (("Ambush", 9, AMB), ("Ambush Aura", 9, "This model and its unit get Ambush."),
                  ("Infiltrate", 3, "Counts as having Ambush, but may be deployed anywhere over 3\" away from enemy unit.")):
    add(r, t, unit("Att", r, blade()), DUMMY,
        never("Does not move in round 1 (in reserve)", "mv WHERE {s} AND who = 'A' AND round = 1"),
        never("Nobody attacks in round 1 (in reserve)", "att WHERE {s} AND round = 1"),
        at_least_once("Acts from round 2", "mv WHERE {s} AND who = 'A' AND round = 2", "COUNT(*)", 20),
        Check(f"First move starts over {gap}\" from the enemy",
              "mv WHERE {s} AND who = 'A' AND round = 2 AND move_seq = 0 AND "
              "NOT EXISTS (SELECT 1 FROM mv p WHERE p.matchup_id = mv.matchup_id AND p.iteration = mv.iteration AND p.game = mv.game AND p.who = 'A' AND p.round < 2)",
              f"ABS(from_pos - (SELECT enemy_start_pos FROM rnd r WHERE r.matchup_id = mv.matchup_id AND r.iteration = mv.iteration "
              f"AND r.game = mv.game AND r.round = 2 AND r.who = 'A')) <= {gap}"),
        Check("Does not hold the objective on the round it arrives", ARRIVE + " AND round = 2", "controls <> 0"))
add("Scout", "May be set aside before deployment. After all other units are deployed, may be deployed anywhere fully within 9\" of their deployment zone, over 9\" away from non-Scout enemy units.",
    unit("Att", "Scout", blade()), DUMMY,
    Check("Starts ahead of the normal line (12\" from centre) but within 9\" of it", ARRIVE + " AND round = 1",
          "ABS(start_pos) >= 12 OR ABS(start_pos) < 3"),
    Check("Starts over 9\" from the enemy", ARRIVE + " AND round = 1", "ABS(start_pos - enemy_start_pos) <= 9"))

# ------------------------------------------------------------ strike order
BEFORE = "EXISTS (SELECT 1 FROM att i WHERE " + SAME_ACT + " AND i.weapon = '{}' AND i.attack_order {} att.attack_order)"
COUNTER_T = "May strike first with this weapon when charged, unless this unit is Fatigued."
add("Counter", COUNTER_T, unit("Att", "", blade()), unit("Def", "", "FistB (A2, Counter)"),
    Check("Charged while fresh: the Counter weapon strikes before the charger", A_CHARGE + " AND enemy_fresh = 1",
          "NOT " + BEFORE.format("FistB", "<")),
    Check("Charged while Fatigued: the charger strikes first", A_CHARGE + " AND fought_earlier = 1",
          BEFORE.format("FistB", "<"), min_rows=5))
add("Counter-Attack", "Strikes first with all weapons when charged.",
    unit("Att", "", blade()), unit("Def", "Counter-Attack", FIST),
    Check("Charged: the defender strikes before the charger", A_CHARGE + " AND enemy_fresh = 1", "NOT " + BEFORE.format("FistB", "<")))
add("Unwieldy", "Strikes last when charging.",
    unit("Att", "", blade("Unwieldy")), DUMMY,
    Check("Charging: the defender strikes before the Unwieldy weapon", A_CHARGE, "NOT " + BEFORE.format("FistB", "<")),
    Check("Charged: normal order, the charger strikes first", A_BACK, "NOT " + BEFORE.format("FistB", "<")))
add("Brace(2)", "Enemies charging this unit get -X total Impact rolls, unless this unit is Fatigued.",
    unit("Att", "Impact(3)", blade()), unit("Def", "Brace(2)", FIST),
    Check("Impact(3) against a fresh Brace(2) unit rolls 1 die", IMPACT + " AND enemy_fresh = 1", "total_attacks <> 1"))
add("Parry(2)", "When this unit takes hits in melee, roll X dice per model with this rule in it, up to as many dice as hits taken. For each 6+ one hit is ignored.",
    unit("Att", "", blade()), unit("Def", "", "FistB (A2, Parry(2))"),
    Check("Never cancels more than 2 hits (2 dice)", "trig WHERE {s} AND rule_name = 'Parry' AND owner = 'A'", "value > 2"),
    Check("Hits that go on to Defense = hits minus cancelled", "trig WHERE {s} AND rule_name = 'Parry' AND owner = 'A'", "total_hits <> hits - value"),
    at_least_once("Parry cancels roughly 1 in 6 dice (between 10% and 24%)",
                  "att WHERE {s} AND weapon = 'BladeA' AND hits >= 2",
                  "CASE WHEN ABS(1.0 * SUM(hits - total_hits) / (2 * COUNT(*)) - 1.0 / 6) < 0.07 THEN 1 ELSE 0 END", 1))
add("Scourge", "For each unmodified result of 1 to block hits, enemies count as having taken 2 extra wounds when checking who won melee, or if shooting wounds would trigger Morale Tests.",
    unit("Att", "", blade("Scourge")), DUMMY,
    Check("2 phantom wounds per defense roll of 1", "trig WHERE {s} AND rule_name = 'Scourge' AND owner = 'A'",
          "value <> 2 * (SELECT COUNT(*) FROM roll r WHERE r.matchup_id = trig.matchup_id AND r.iteration = trig.iteration AND r.game = trig.game "
          "AND r.round = trig.round AND r.attacker = trig.attacker AND r.attack_seq = trig.attack_seq AND r.phase IN ('defense', 'rending_defense') AND r.roll_value = 1)"),
    Check("Phantom wounds do not remove Tough", A_MELEE + " AND defender_wounds_remaining > 0", "wounds_allocated <> wounds"))

# ------------------------------------------------------------ morale
LOST = "mor WHERE {s} AND trigger_reason = 'lost_melee'"
add("Fear(3)", "When in melee with this model, enemies count as having taken +X wounds when checking who won.",
    unit("Att", "Fear(3)", blade(a=4)), unit("Def", "", "FistB (A4)"),
    Check("The enemy only tests when its wounds taken + 3 beat the wounds it dealt", LOST + " AND who = 'B'", "wounds_taken + 3 <= wounds_dealt"),
    Check("The Fear unit only tests when it took more than the enemy's wounds + 3", LOST + " AND who = 'A'", "wounds_taken <= wounds_dealt + 3", min_rows=0),
    at_least_once("The enemy loses some melees it would otherwise have won or drawn", LOST + " AND who = 'B'",
                  "SUM(wounds_taken <= wounds_dealt)", 1))
HALFSTR = "mor WHERE {s} AND who = 'B' AND old_status = 'normal'"
HORDE = dict(models=10, tough=0)
BIGGUN = unit("Att", "", gun(a=14, ap=1, rng=30))
# The logged morale roll already includes modifiers, so a +1 shows as rolls of 2 to 7.
MOD_ROLL = Check("Passes exactly when the modified roll is 4+", HALFSTR, "morale_passed <> (morale_roll >= 4)")
for r, t in (("Hold the Line", "If most models in this unit have this rule, they get +1 to Morale Test rolls, as long as during this round this unit hasn't activated yet or activated but didn't move during its activation."),
             ("Hive Bond", "Same text as Hold the Line.")):
    add(r, t, BIGGUN, unit("Def", r, FIST, **HORDE), MOD_ROLL,
        Check("Has not moved: +1, so the roll is never 1", HALFSTR + " AND moved_before = 0", "morale_roll < 2"),
        at_least_once("Has not moved: a 7 is rolled at some point", HALFSTR + " AND moved_before = 0", "MAX(morale_roll)", 7),
        Check("Moved earlier this round: no bonus, roll is 6 at most", HALFSTR + " AND moved_before = 1", "morale_roll > 6", min_rows=5))
for r, t in (("Bravery Aura", "This model and its unit get +1 to Morale Test rolls."),
             ("Banner", "This model and its unit get +1 to Morale Test rolls triggered by shooting/melee.")):
    add(r, t, BIGGUN, unit("Def", r, FIST, **HORDE), MOD_ROLL,
        Check("+1, so the roll is never 1", HALFSTR, "morale_roll < 2"),
        at_least_once("A 7 is rolled at some point", HALFSTR, "MAX(morale_roll)", 7))
add("(no rule)", "Baseline morale: a Quality 4+ unit passes on 4+.",
    BIGGUN, unit("Def", "", FIST, **HORDE),
    Check("Passes on a roll of 4+", HALFSTR, "morale_passed <> (morale_roll >= 4)"),
    Check("No modifier: rolls are 1 to 6", HALFSTR, "morale_roll < 1 OR morale_roll > 6"),
    Check("A failed test leaves the unit Shaken or Routed", HALFSTR + " AND final_passed = 0", "new_status = 'normal'"),
    Check("A passed test changes nothing", HALFSTR + " AND final_passed = 1", "new_status <> 'normal'"),
    name="Baseline_morale")
add("No Retreat", "When a unit where most models have this rule fails a Morale Test that causes it to be Shaken or Routed, the test counts as passed instead. Then, roll as many dice as the number of wounds it would take to fully destroy it, and for each result of 1-3 the unit takes one wound, which can't be ignored.",
    BIGGUN, unit("Def", "No Retreat", FIST, **HORDE),
    Check("A failed roll still counts as passed", "mor WHERE {s} AND who = 'B' AND morale_passed = 0", "final_passed <> 1 OR new_status <> 'normal'"),
    never("The unit is never Shaken or Routed", "rnd WHERE {s} AND who = 'B' AND status IN ('shaken', 'routed')"))
for r in ("Battleborn", "Steadfast", "Honor Code", "Steadfast Aura"):
    add(r, "If a unit where most models have this rule is Shaken at the beginning of the round, roll one die. On a 4+, it stops being Shaken.",
        BIGGUN, unit("Def", r, FIST, **HORDE),
        Check("Rallies exactly when the die is 4+", "trig WHERE {s} AND effect IN ('rallied', 'failed')", "(effect = 'rallied') <> (value >= 4)"),
        Check("The die is rolled each time it starts a round Shaken",
              "rnd WHERE {s} AND who = 'B' AND status = 'shaken' AND round < 4 AND wounds_left > 0",
              "NOT EXISTS (SELECT 1 FROM trig t WHERE t.matchup_id = rnd.matchup_id AND t.iteration = rnd.iteration AND t.game = rnd.game "
              "AND t.round = rnd.round + 1 AND t.effect IN ('rallied', 'failed'))"))


# =====================================================================
# Batch 4: aura, buff, mark and "in melee / when shooting" versions
# Buffs and marks say "once (next time the effect would apply)": the bearer switches
# them on in its activation and the next use switches them off. "A friendly unit" is
# the bearer's own unit. The block at the end of this file limits their checks to
# attacks with the effect on, and adds checks for attacks with it off.
# =====================================================================
ONCE = " [sim: to its own unit]"
REGEN_B = unit("Def", "Regeneration", FIST)
WOUNDS_WITH_ONES = "wounds_allocated <> total_hits - saves + " + ONES


def variants(names, text, a, b, *checks):
    for n in names:
        add(n, text + (ONCE if n.endswith((" Buff", " Mark", " Debuff")) else ""),
            a(n) if callable(a) else a, b(n) if callable(b) else b, *checks)


def melee_unit(n):
    return unit("Att", n, blade())


def shoot_unit(n):
    return unit("Att", n, gun())


# Bane
variants(("Bane in Melee Aura", "Bane in Melee Buff", "Bane Mark"),
         "Gets Bane on its weapons (in melee): ignores Regeneration, target re-rolls unmodified Defense 6s.",
         melee_unit, REGEN_B, *sixes_rerolled(), no_wound_rolls())
variants(("Bane when Shooting Aura",), "This model and its unit get Bane on its weapons when shooting.",
         shoot_unit, REGEN_B, *sixes_rerolled(), no_wound_rolls(A_SHOOT))
add("Bane in Melee Aura", "As above: melee only.", unit("Att", "Bane in Melee Aura", gun()), DUMMY,
    no_rerolls(when="Shooting: "), name="Bane_in_Melee_Aura_shooting")
add("Bane when Shooting Aura", "As above: shooting only.", unit("Att", "Bane when Shooting Aura", blade()), DUMMY,
    no_rerolls(when="Melee: "), name="Bane_when_Shooting_Aura_melee")

# Rending
REND_M = (Check("Against Defense 2+, hits from a 6 are saved only on 6", SIXDICE, "success <> (roll_value >= 6)"),
          Check("One rending hit per 6", A_MELEE, "rending_hits <> hit_sixes"))
variants(("Rending in Melee Aura", "Rending in Melee", "Rending Mark"),
         "Gets Rending on its weapons (in melee).", melee_unit, D2, *REND_M)
variants(("Rending when Shooting Aura",), "This model and its unit get Rending on its weapons when shooting.",
         shoot_unit, D2, Check("Against Defense 2+, hits from a 6 are saved only on 6", SIXDICE, "success <> (roll_value >= 6)"),
         Check("One rending hit per 6", A_SHOOT, "rending_hits <> hit_sixes"))
add("Rending in Melee Aura", "As above: melee only.", unit("Att", "Rending in Melee Aura", gun()), D2,
    Check("Shooting: no rending hits", A_SHOOT, "rending_hits <> 0"), name="Rending_in_Melee_Aura_shooting")

# Shred
variants(("Shred in Melee Aura", "Shred in Melee", "Shred Mark"), "Gets Shred on its weapons (in melee).",
         melee_unit, DUMMY, Check("Wounds taken = failed saves + defense rolls of 1", A_MELEE + " AND defender_wounds_remaining > 0", WOUNDS_WITH_ONES))
variants(("Shred when Shooting Aura", "Shred when Shooting"), "Gets Shred on its weapons when shooting.",
         shoot_unit, DUMMY, Check("Wounds taken = failed saves + defense rolls of 1", A_SHOOT + " AND defender_wounds_remaining > 0", WOUNDS_WITH_ONES))
add("Shred in Melee Aura", "As above: melee only.", unit("Att", "Shred in Melee Aura", gun()), DUMMY,
    Check("Shooting: no extra wounds", A_SHOOT + " AND defender_wounds_remaining > 0", "wounds_allocated <> total_hits - saves"),
    name="Shred_in_Melee_Aura_shooting")

# Unstoppable
variants(("Unstoppable in Melee Aura", "Unstoppable in Melee", "Unstoppable Mark"), "Gets Unstoppable on its weapons (in melee).",
         lambda n: unit("Att", n, blade(ap=2)), unit("Def", "Regeneration, Fortified", FIST),
         no_wound_rolls(), saves_on(6, A_MELEE, "Fortified does not reduce AP(2): "))
variants(("Unstoppable when Shooting Aura", "Unstoppable when Shooting"), "Gets Unstoppable on its weapons when shooting.",
         lambda n: unit("Att", n, gun(ap=2)), unit("Def", "Regeneration, Fortified", FIST),
         no_wound_rolls(A_SHOOT), saves_on(6, A_SHOOT, "Fortified does not reduce AP(2): "))

# Thrust, Furious, Relentless
variants(("Thrust in Melee Aura", "Thrust in Melee Buff"), "Gets Thrust on its weapons in melee.", melee_unit, DUMMY,
         hits_on(3, A_CHARGE, "Charging: "), saves_on(5, A_CHARGE, "Charging: "), hits_on(4, A_BACK, "Striking back: "))
variants(("Furious Mark", "Furious Buff"), "Gets Furious.", melee_unit, DUMMY,
         extra_per_six(A_CHARGE, "Charging: "), no_extra(A_BACK, "Striking back: "))
variants(("Relentless Mark",), "Friendly units get Relentless against the marked unit.", shoot_unit, DUMMY,
         extra_per_six(A_FAR, "Over 9\": "))

# Counter
variants(("Counter in Melee Aura", "Counter in Melee", "Counter in Melee Buff"), "Gets Counter on its weapons in melee.",
         unit("Att", "", blade()), lambda n: unit("Def", n, FIST),
         Check("Charged while fresh: it strikes before the charger", A_CHARGE + " AND enemy_fresh = 1", "NOT " + BEFORE.format("FistB", "<")))

# Hit bonuses
variants(("Precision Shooter Buff", "Precision Shooting Mark"), "+1 to hit rolls when shooting.", shoot_unit, DUMMY, hits_on(3, A_SHOOT, "Shooting: "))
variants(("Precision Fighter Buff", "Precision Fighting Mark"), "+1 to hit rolls in melee.", melee_unit, DUMMY, hits_on(3, A_MELEE, "Melee: "))
variants(("Precision Attacks Buff",), "+1 to hit rolls when attacking.", melee_unit, DUMMY, hits_on(3, A_MELEE))
add("Precision Debuff", "Pick one enemy unit, which gets -1 to hit rolls when attacking." + ONCE,
    unit("Att", "Precision Debuff", blade()), DUMMY,
    Check("The enemy's unfatigued attacks hit on 5+", "att WHERE {s} AND weapon = 'FistB' AND fresh = 1", "hit_target <> 5"))

# AP bonuses
variants(("Piercing Shooting Mark",), "Friendly units get AP(+1) on their weapons when shooting against the marked unit.",
         shoot_unit, DUMMY, saves_on(5, A_SHOOT, "Shooting: "))
variants(("Piercing Charge Aura",), "This model and its unit get Piercing Charge.", melee_unit, DUMMY,
         saves_on(5, A_CHARGE, "Charging: "), saves_on(4, A_BACK, "Striking back: "))
variants(("Melee Slayer Aura",), "This model and its unit get Melee Slayer.", melee_unit, BIG,
         saves_on(6, A_CHARGE, "Charging a Tough(3)+ target: "), saves_on(4, A_BACK, "Striking back: "))
add("Defense Debuff", "Pick one enemy unit, which gets -1 to Defense rolls." + ONCE,
    unit("Att", "Defense Debuff", blade()), DUMMY, saves_on(5, A_MELEE, "The enemy saves on 5+: "))
add("Piercing Debuff", "Pick one enemy unit, which loses AP(1) on its weapons when attacking." + ONCE,
    unit("Att", "Piercing Debuff", blade()), unit("Def", "", "FistB (A6, AP(2))"),
    Check("The enemy's AP(2) weapon counts as AP(1): saves on 5+", "att WHERE {s} AND weapon = 'FistB' AND total_hits > 0", "defense_target <> 5"))

# Defensive buffs
variants(("Regeneration Buff",), "Pick one friendly unit, which gets Regeneration.", unit("Att", "", blade()),
         lambda n: unit("Def", n, FIST), *ignores_wounds(5))
variants(("Stealth Buff",), "Pick one friendly unit, which gets Stealth.", unit("Att", "", gun()),
         lambda n: unit("Def", n, FIST), hits_on(5, A_FAR, "Shot from over 9\": "))
variants(("Fearless Aura",), "This model and its unit get Fearless.",
         unit("Att", "", blade(a=16, ap=2)), lambda n: unit("Def", n, FIST, models=10, tough=0, q=5),
         Check("Every failed Morale Test gets the extra roll", "mor WHERE {s} AND who = 'B' AND morale_passed = 0 AND old_status <> 'shaken'", "had_fearless_reroll <> 1"),
         Check("The extra roll passes on 4+", "mor WHERE {s} AND who = 'B' AND had_fearless_reroll = 1",
               "fearless_passed <> (fearless_roll >= 4) OR final_passed <> fearless_passed"))
variants(("No Retreat Aura", "No Retreat Buff"), "Gets No Retreat.", BIGGUN, lambda n: unit("Def", n, FIST, **HORDE),
         Check("A failed roll still counts as passed", "mor WHERE {s} AND who = 'B' AND morale_passed = 0", "final_passed <> 1 OR new_status <> 'normal'"),
         never("The unit is never Shaken or Routed", "rnd WHERE {s} AND who = 'B' AND status IN ('shaken', 'routed')"))
variants(("Bravery Buff",), "Pick one friendly unit, which gets +1 to Morale Test rolls.", BIGGUN,
         lambda n: unit("Def", n, FIST, **HORDE), MOD_ROLL,
         Check("+1, so the roll is never 1", HALFSTR, "morale_roll < 2"),
         at_least_once("A 7 is rolled at some point", HALFSTR, "MAX(morale_roll)", 7))
add("Morale Debuff", "Pick one enemy unit, which gets -1 to Morale Test rolls." + ONCE,
    unit("Att", "Morale Debuff", gun(a=14, ap=1, rng=30)), unit("Def", "", FIST, **HORDE), MOD_ROLL,
    # The simulator applies this one once per activation of the bearer, as the text says,
    # so a second test before the bearer acts again has no penalty.
    at_least_once("Most tests carry the -1: a modified roll of 6 is rare (under 8% instead of 1 in 6)", HALFSTR,
                  "CASE WHEN AVG(morale_roll = 6) < 0.08 THEN 1 ELSE 0 END", 1),
    at_least_once("A modified roll of 0 happens", HALFSTR, "SUM(morale_roll = 0)", 1))

# Movement and deployment variants
add("Speed Buff", "Pick one friendly unit, which moves +2\" when using Advance actions and +4\" when using Rush/Charge actions." + ONCE,
    unit("Att", "Speed Buff", blade()), SITTER,
    Check("Rush moves at most 16\"", MOVES + " AND move_type = 'rush'", "ABS(distance_moved) > 16"),
    at_least_once("The bonus is actually used", MOVES + " AND move_type IN ('rush', 'charge')", "MAX(ABS(distance_moved))", 13))
add("Speed Debuff", "Pick one enemy model, which moves -2\" when using Advance actions and -4\" when using Rush/Charge actions." + ONCE,
    unit("Att", "Speed Debuff", gun()), DUMMY,
    Check("After the bearer has acted, the enemy's Rush and Charge move at most 8\"",
          "mv WHERE {s} AND who = 'B' AND round = 2 AND move_type IN ('rush', 'charge')", "ABS(distance_moved) > 8"),
    at_least_once("Before the bearer is within 18\" the enemy still rushes 12\"", "mv WHERE {s} AND who = 'B' AND round = 1 AND move_type = 'rush'", "MAX(ABS(distance_moved))", 12))
add("Rapid Advance Buff", "Pick one friendly unit, which gets Rapid Advance." + ONCE,
    unit("Att", "Rapid Advance Buff", gun(rng=28)), STATUE,
    Check("Advance moves at most 10\"", MOVES + " AND move_type = 'advance'", "ABS(distance_moved) > 10"),
    at_least_once("An advance longer than 6\" happens", MOVES + " AND move_type = 'advance'", "MAX(ABS(distance_moved))", 7))
add("Swift Buff", "Pick one friendly unit, which gets Swift." + ONCE,
    unit("Att", "Slow, Swift Buff", blade()), STATUE,
    at_least_once("A rush longer than Slow's 8\" happens", MOVES + " AND move_type = 'rush'", "MAX(ABS(distance_moved))", 9))
for r in ("Increased Shooting Range Buff", "Increased Shooting Range Mark"):
    add(r, "Gets +6\" range on its weapons when shooting." + ONCE, unit("Att", "Immobile, " + r, gun(rng=9)), OUTPOST,
        at_least_once("A 9\" gun reaches a target 15\" away", A_SHOOT + " AND distance = 15", "COUNT(*)", 20))
add("Scout Aura", "This model and its unit get Scout.", unit("Att", "Scout Aura", blade()), DUMMY,
    Check("Starts ahead of the normal line but within 9\" of it", ARRIVE + " AND round = 1", "ABS(start_pos) >= 12 OR ABS(start_pos) < 3"))
add("Infiltrate Aura", "This model and its unit get Infiltrate.", unit("Att", "Infiltrate Aura", blade()), DUMMY,
    never("Does not move in round 1 (in reserve)", "mv WHERE {s} AND who = 'A' AND round = 1"),
    never("Nobody attacks in round 1 (in reserve)", "att WHERE {s} AND round = 1"),
    at_least_once("Acts from round 2", "mv WHERE {s} AND who = 'A' AND round = 2", "COUNT(*)", 20))

# Faction "closest target" rules and their Enhanced versions
WAR_T = CLOSEST + "unmodified results of 1 to block hits from weapons deal 1 extra wound."
for r in ("Warbound", "Infected"):
    add(r, WAR_T, unit("Att", r, blade()), DUMMY,
        Check("Charging: wounds taken = failed saves + defense rolls of 1", A_CHARGE + " AND defender_wounds_remaining > 0", WOUNDS_WITH_ONES),
        Check("Striking back: no extra wounds", A_BACK + " AND defender_wounds_remaining > 0", "wounds_allocated <> total_hits - saves"))
add("Enhanced Warbound", "If this model has Warbound, enemies always take wounds on unmodified results of 1 to block from Warbound (instead of only when shooting/charging the closest valid target).",
    unit("Att", "Warbound, Enhanced Warbound", blade()), DUMMY,
    Check("Striking back: wounds taken = failed saves + defense rolls of 1", A_BACK + " AND defender_wounds_remaining > 0", WOUNDS_WITH_ONES))
add("Enhanced Devout", "If this model has Ferocious, the target always takes hits on unmodified hit results of 6 from Ferocious (instead of only when shooting/charging the closest valid target).",
    # The official text says "Ferocious"; Devout and Ferocious are the same rule in different books.
    unit("Att", "Devout, Enhanced Devout", blade()), DUMMY, extra_per_six(A_BACK, "Striking back: "))
add("Enhanced Changebound", "If most models in this unit have Machine-Fog, enemies attacking them always get -1 to hit rolls from Machine-Fog (instead of only as long as this unit hasn't activated yet or activated but didn't move during its activation).",
    unit("Att", "", gun()), unit("Def", "Machine-Fog, Enhanced Changebound", FIST),
    hits_on(5, A_SHOOT + " AND enemy_moved = 1", "Shot after it moved: "))
add("Enhanced Shadowborn", "If most models in this unit have Darkborn, enemy units shooting/charging it always get -4\"/-2\" range when targeting it from Darkborn.",
    unit("Att", "Immobile", gun(rng=18)), unit("Def", "Slow, Shadowborn, Enhanced Shadowborn", FIST),
    Check("An 18\" gun cannot shoot it from beyond 14\", even after it moved", A_SHOOT, "distance > 14"))


# =====================================================================
# Batch 5: Enhanced auras and remaining simple auras
# "Enhanced X Aura" gives the unit Enhanced X. Where the army book text for
# Enhanced X was not in the review file, the usual pattern is assumed: the
# base rule's condition is dropped ("always" instead of "when ...").
# =====================================================================
ALWAYS = " [text assumed from the usual Enhanced pattern: the condition is dropped]"
for base, enh in (("Devout", "Enhanced Devout Aura"), ("Ferocious", "Enhanced Ferocious Aura")):
    add(enh, f"This model and its unit get Enhanced {base}: extra hits on 6s always, not only when shooting/charging." + ALWAYS,
        unit("Att", f"{base}, {enh}", blade()), DUMMY, extra_per_six(A_BACK, "Striking back: "))
add("Enhanced Targeting Visor Aura", "This model and its unit get Enhanced Targeting Visor: extra hits on 6s in melee too." + ALWAYS,
    unit("Att", "Targeting Visor, Enhanced Targeting Visor Aura", blade()), DUMMY, extra_per_six(A_MELEE, "Melee: "))
for base, enh in (("Warbound", "Enhanced Warbound Aura"), ("Infected", "Enhanced Infected Aura")):
    add(enh, f"This model and its unit get Enhanced {base}: extra wound on defense 1s always.",
        unit("Att", f"{base}, {enh}", blade()), DUMMY,
        Check("Striking back: wounds taken = failed saves + defense rolls of 1", A_BACK + " AND defender_wounds_remaining > 0", WOUNDS_WITH_ONES))
add("Enhanced Havocbound Aura", "This model and its unit get Enhanced Havocbound: AP(+1) always." + ALWAYS,
    unit("Att", "Havocbound, Enhanced Havocbound Aura", blade()), DUMMY, saves_on(5, A_BACK, "Striking back: "))
add("Enhanced Watchborn Aura", "This model and its unit get Enhanced Watchborn: the AP(+1) or +1 to hit choice applies always." + ALWAYS,
    unit("Att", "Watchborn, Enhanced Watchborn Aura", blade()), DUMMY,
    Check("Striking back: exactly one of +1 to hit or AP(+1)", A_BACK + " AND fresh = 1 AND total_hits > 0", EITHER))
add("Watchborn", "As above: without the Enhanced version there is no bonus when striking back.",
    unit("Att", "Watchborn", blade()), DUMMY,
    Check("Striking back: no bonus", A_BACK + " AND fresh = 1 AND total_hits > 0", "hit_target <> 4 OR defense_target <> 4"),
    name="Watchborn_strike_back")
for base, enh in (("Changebound", "Enhanced Changebound Aura"), ("Machine-Fog", "Enhanced Machine-Fog Aura")):
    add(enh, f"This model and its unit get Enhanced {base}: -1 to hit always.",
        unit("Att", "", gun()), unit("Def", f"{base}, {enh}", FIST), hits_on(5, A_SHOOT + " AND enemy_moved = 1", "Shot after it moved: "))
add("Enhanced Sturdy Aura", "This model and its unit get Enhanced Sturdy: +1 to Defense rolls always." + ALWAYS,
    unit("Att", "", gun()), unit("Def", "Sturdy, Enhanced Sturdy Aura", FIST), saves_on(3, A_SHOOT + " AND enemy_moved = 1", "After it moved: "))
add("Enhanced Guardian Aura", "This model and its unit get Enhanced Guardian: hits count as AP(-2).",
    unit("Att", "", blade(ap=2)), unit("Def", "Guardian, Enhanced Guardian Aura", FIST), saves_on(4, A_MELEE, "AP(2) counts as AP(0): "))
add("Enhanced Plaguebound Aura", "This model and its unit get Enhanced Plaguebound: wounds ignored on 5+.",
    unit("Att", "", blade()), unit("Def", "Plaguebound, Enhanced Plaguebound Aura", FIST), *ignores_wounds(5))
add("Enhanced Lustbound Aura", "This model and its unit get Enhanced Lustbound: +2\"/+4\" instead of +1\"/+2\".",
    unit("Att", "Lustbound, Enhanced Lustbound Aura", blade()), STATUE,
    Check("Rush moves at most 16\"", MOVES + " AND move_type = 'rush'", "ABS(distance_moved) > 16"),
    at_least_once("A rush longer than 14\" happens", MOVES + " AND move_type = 'rush'", "MAX(ABS(distance_moved))", 15))
for base, enh in (("Darkborn", "Enhanced Darkborn Aura"), ("Shadowborn", "Enhanced Shadowborn Aura"), ("Shadowborn", "Enhanced Shadowborn Buff")):
    add(enh, f"Gets Enhanced {base}: enemies always get -4\" range when shooting at it.",
        unit("Att", "Immobile", gun(rng=18)), unit("Def", f"Slow, {base}, {enh}", FIST),
        Check("An 18\" gun cannot shoot it from beyond 14\", even after it moved", A_SHOOT, "distance > 14"))
for base, enh in (("Hold the Line", "Enhanced Hold the Line Aura"), ("Hive Bond", "Enhanced Hive Bond Aura")):
    add(enh, f"This model and its unit get Enhanced {base}: +1 to Morale Test rolls always." + ALWAYS,
        BIGGUN, unit("Def", f"{base}, {enh}", FIST, **HORDE), MOD_ROLL,
        Check("Even after moving the roll is never 1", HALFSTR + " AND moved_before = 1", "morale_roll < 2", min_rows=5),
        at_least_once("After moving, a 7 is rolled at some point", HALFSTR + " AND moved_before = 1", "MAX(morale_roll)", 7))

# Simple auras of rules already covered
add("Predator Aura", "This model and its unit get Predator.", unit("Att", "Predator Aura", blade()), DUMMY,
    Check("One extra attack rolled per 6", XTRA + " AND effect = 'attacks_rolled'", "value <> hit_sixes"),
    Check("Total hits = first hits + hits from the extra attacks", XTRA + " AND effect = 'hits'", "total_hits <> hits + value"))
add("Predator Shooter Aura", "This model and its unit get Predator Shooter.", unit("Att", "Predator Shooter Aura", gun()), DUMMY,
    Check("One extra attack rolled per 6", XTRA + " AND effect = 'attacks_rolled'", "value <> hit_sixes"),
    Check("Total hits = first hits + hits from the extra attacks", XTRA + " AND effect = 'hits'", "total_hits <> hits + value"))
add("Screened Aura", "This model and its unit get Screened.", unit("Att", "", gun()), unit("Def", "Screened Aura", FIST),
    hits_on(5, A_SHOOT + " AND enemy_moved = 0", "Shot before it moved: "), hits_on(4, A_SHOOT + " AND enemy_moved = 1", "Shot after it moved: "))
add("Unpredictable Fighter Aura", "This model and its unit get Unpredictable Fighter.", unit("Att", "Unpredictable Fighter Aura", blade()), DUMMY,
    Check("Melee: exactly one of +1 to hit or AP(+1)", A_MELEE + " AND fresh = 1 AND total_hits > 0", EITHER))
add("Unpredictable Fighter Mark", "Friendly units get Unpredictable Fighter against the marked unit." + ONCE,
    unit("Att", "Unpredictable Fighter Mark", blade()), DUMMY,
    Check("Melee: exactly one of +1 to hit or AP(+1)", A_MELEE + " AND fresh = 1 AND total_hits > 0", EITHER))
for r in ("Unpredictable Shooter Aura", "Unpredictable Shooter Mark"):
    add(r, "Gets Unpredictable Shooter." + (ONCE if r.endswith("Mark") else ""), unit("Att", r, gun()), DUMMY,
        Check("Shooting: exactly one of +1 to hit or AP(+1)", A_SHOOT + " AND total_hits > 0", EITHER))
add("Spell Resistance", "When a unit where most models have this rule takes wounds, roll one die for each. If the wound was from a spell, then it is ignored on a 2+. If the wound was not from a spell, then it is ignored on a 6+ instead.",
    unit("Att", "", blade(a=20)), unit("Def", "Spell Resistance", FIST, tough=60),
    Check("Never ignores more wounds than it took", A_MELEE + " AND wounds > 0 AND defender_wounds_remaining > 0", "wounds_allocated > wounds"),
    at_least_once("Ignores roughly 1 wound in 6 from weapons (between 12% and 22%)", A_MELEE + " AND wounds > 0 AND defender_wounds_remaining > 0",
                  "CASE WHEN ABS(1.0 * SUM(wounds - wounds_allocated) / SUM(wounds) - 1.0 / 6) < 0.05 THEN 1 ELSE 0 END", 1))
add("Spell Resistance Aura", "This model and its unit get Spell Resistance.",
    unit("Att", "", blade(a=20)), unit("Def", "Spell Resistance Aura", FIST, tough=60),
    at_least_once("Ignores roughly 1 wound in 6 from weapons (between 12% and 22%)", A_MELEE + " AND wounds > 0 AND defender_wounds_remaining > 0",
                  "CASE WHEN ABS(1.0 * SUM(wounds - wounds_allocated) / SUM(wounds) - 1.0 / 6) < 0.05 THEN 1 ELSE 0 END", 1))
add("Knightborn", "When a unit where most models have this rule takes wounds, roll one die for each. If the wound was from a spell, then it is ignored on a 2+. If the wound was not from a spell, then it is ignored on a 6+ instead, as long as during this round this unit hasn't activated yet or activated but didn't move during its activation.",
    unit("Att", "", gun(a=20)), unit("Def", "Knightborn", FIST, tough=60),
    at_least_once("Has not moved: ignores roughly 1 wound in 6 (between 12% and 22%)", A_SHOOT + " AND enemy_moved = 0 AND wounds > 0 AND defender_wounds_remaining > 0",
                  "CASE WHEN ABS(1.0 * SUM(wounds - wounds_allocated) / SUM(wounds) - 1.0 / 6) < 0.05 THEN 1 ELSE 0 END", 1),
    Check("After it moved: no wounds ignored", A_SHOOT + " AND enemy_moved = 1 AND wounds > 0 AND defender_wounds_remaining > 0", "wounds_allocated <> wounds"))

# Core rules
add("Tough(3)", "This model must take X wounds before being killed.",
    unit("Att", "", blade()), unit("Def", "", FIST, models=10, tough=3),
    Check("Never kills more models than wounds / 3, plus one already-wounded model", A_MELEE, "models_killed > (wounds + 2) / 3"),
    Check("Every wound is applied", A_MELEE + " AND defender_wounds_remaining > 0", "wounds_allocated <> wounds"),
    Check("The unit starts with 30 wounds", "att WHERE {s} AND owner = 'A'", "defender_wounds_remaining + wounds_allocated > 30"))
add("Assault", "Counts as both a ranged weapon and a melee weapon.",
    unit("Att", "Immobile", gun("Assault", rng=30)), DUMMY,
    at_least_once("The weapon is used for shooting", "att WHERE {s} AND weapon LIKE 'GunA%' AND is_melee = 0", "COUNT(*)", 20),
    at_least_once("The same weapon is used in melee", "att WHERE {s} AND weapon LIKE 'GunA%' AND is_melee = 1", "COUNT(*)", 20))


# =====================================================================
# Batch 6: extra moves, hits on death, special strikes
# Extra moves are logged as movement rows with move_type 'rule_move' and the
# rule's name as the reason; the distance the rule allowed is a trigger row.
# =====================================================================
def rule_moves(reason):
    return f"mv WHERE {{s}} AND who = 'A' AND move_type = 'rule_move' AND reason = '{reason}'"


def allowed(reason):
    return f"trig WHERE {{s}} AND rule_name = '{reason}' AND effect = 'extra_move_allowed'"


def once_per(what, table_where, per="round"):
    cols = "matchup_id, iteration, game" + (", round" if per == "round" else "")
    return Check(f"At most once per {per}",
                 f"(SELECT scenario, COUNT(*) AS n FROM {table_where} GROUP BY scenario, {cols}) WHERE {{s}}", "n > 1")


def die_move(rule, text, lo, hi, reason=None, grant=None):
    reason = reason or rule
    add(rule, text, unit("Att", grant or rule, blade()), DUMMY,
        Check(f"The extra move is {lo}\" to {hi}\"", allowed(reason), f"value < {lo} OR value > {hi}"),
        at_least_once(f"Every result from {lo} to {hi} comes up", allowed(reason), "COUNT(DISTINCT value)", hi - lo + 1),
        Check("The unit never moves further than the die allows", rule_moves(reason), f"ABS(distance_moved) > {hi}"),
        once_per("round", rule_moves(reason)))


D3_TEXT = "When this unit is activated, you may move all models with this rule in it by up to {}."
die_move("Wolfborn", D3_TEXT.format("D3\""), 1, 3)
die_move("Rapid Blink", D3_TEXT.format("D3\""), 1, 3)
die_move("Bounding", D3_TEXT.format("D3+1\""), 2, 4)
die_move("Bounding Aura", "This model and its unit get Bounding.", 2, 4, reason="Bounding")
die_move("Dash", "Once per round, at the end of this unit's activation, you may move all models with this rule in it by up to D3+1\".", 2, 4)
die_move("Dash Aura", "This model and its unit get Dash.", 2, 4, reason="Dash")
for r in ("Teleport", "Teleport Aura"):
    add(r, "Once per activation, before attacking, you may place this model anywhere fully within 3\" of its position when using Advance/Charge actions, or fully within 6\" of its position when using Rush actions.",
        unit("Att", r, blade()), DUMMY,
        Check("Allowed distance is 3\" or 6\"", allowed("Teleport"), "value NOT IN (3, 6)"),
        at_least_once("Both the 3\" and the 6\" case happen", allowed("Teleport"), "COUNT(DISTINCT value)", 2),
        Check("Never placed further than 6\"", rule_moves("Teleport"), "ABS(distance_moved) > 6"),
        once_per("round", rule_moves("Teleport")))

HR_MELEE, HR_SHOOT = "Hit & Run (after melee)", "Hit & Run (after shooting)"
HR_ANY = "mv WHERE {s} AND who = 'A' AND move_type = 'rule_move' AND reason LIKE 'Hit & Run%'"
HR_TEXT = "Once per round, this model may move by up to 3\" after shooting or being in melee."
for r in ("Hit & Run", "Harassing", "Guerrilla"):
    add(r, HR_TEXT, unit("Att", r, blade()), STATUE,   # away from the objective, so moving helps
        Check("Moves 3\" at most", HR_ANY, "ABS(distance_moved) > 3"),
        once_per("round", HR_ANY),
        at_least_once("It is used after melee", rule_moves(HR_MELEE), "COUNT(*)", 20))
    add(r, HR_TEXT, unit("Att", r, gun()), DUMMY,
        Check("Moves 3\" at most", HR_ANY, "ABS(distance_moved) > 3"),
        once_per("round", HR_ANY),
        at_least_once("It is used after shooting", rule_moves(HR_SHOOT), "COUNT(*)", 20), name=r.replace(" ", "_") + "_shooting")
for r in ("Hit & Run Fighter", "Hit & Run Fighter Aura"):
    add(r, "Once per round, this model may move by up to 3\" after being in melee.", unit("Att", r, blade()), STATUE,
        Check("Moves 3\" at most", HR_ANY, "ABS(distance_moved) > 3"), once_per("round", HR_ANY),
        at_least_once("It is used after melee", rule_moves(HR_MELEE), "COUNT(*)", 20))
    add(r, "As above: not after shooting.", unit("Att", r, gun()), DUMMY,
        never("No extra move after shooting", rule_moves(HR_SHOOT)), Check("It still shoots", A_SHOOT, "0"),
        name=r.replace(" ", "_").replace("&", "and") + "_shooting")
for r in ("Hit & Run Shooter", "Hit & Run Shooter Aura"):
    add(r, "Once per round, this model may move by up to 3\" after shooting.", unit("Att", r, gun()), DUMMY,
        Check("Moves 3\" at most", HR_ANY, "ABS(distance_moved) > 3"), once_per("round", HR_ANY),
        at_least_once("It is used after shooting", rule_moves(HR_SHOOT), "COUNT(*)", 20))
    add(r, "As above: not after melee.", unit("Att", r, blade()), DUMMY,
        never("No extra move after melee", rule_moves(HR_MELEE)), Check("It still fights", A_MELEE, "0"),
        name=r.replace(" ", "_").replace("&", "and") + "_melee")

# ------------------------------------------------------------ hits back at the attacker
SAME_TRIG = ("p.matchup_id = trig.matchup_id AND p.iteration = trig.iteration AND p.game = trig.game "
             "AND p.round = trig.round AND p.attacker = trig.attacker")
BLADE_SUM = ("(SELECT COALESCE(SUM(p.{}), 0) FROM att p WHERE " + SAME_TRIG + " AND p.weapon = 'BladeA')")
PAIR = "(SELECT p.value FROM trig p WHERE " + SAME_TRIG + " AND p.rule_name = trig.rule_name AND p.effect = '{}')"
AUTO = Check("Those hits never cause more wounds than hits", "trig WHERE {s} AND rule_name = 'AutomaticHits' AND effect = 'wounds'",
             "value > " + PAIR.format("hits"))
add("Retaliate(2)", "When this model takes wounds in melee, the attacker takes X hits per wound taken.",
    unit("Att", "", blade()), unit("Def", "Retaliate(2)", FIST),
    Check("Wounds counted = wounds the attacker's weapon dealt in that melee", "trig WHERE {s} AND rule_name = 'Retaliate' AND effect = 'wounds_taken_in_melee'",
          "value <> " + BLADE_SUM.format("wounds_allocated")),
    Check("The attacker takes 2 hits per wound", "trig WHERE {s} AND rule_name = 'Retaliate' AND effect = 'hits_on_enemy'",
          "value <> 2 * " + PAIR.format("wounds_taken_in_melee")), AUTO)
add("Deathstrike(3)", "If this model is killed in melee, the attacking unit takes X hits.",
    unit("Att", "", blade()), unit("Def", "Deathstrike(3)", FIST, models=10, tough=0),
    Check("Models counted = models the attacker's weapon killed in that melee", "trig WHERE {s} AND rule_name = 'Deathstrike' AND effect = 'models_killed_in_melee'",
          "value <> " + BLADE_SUM.format("models_killed")),
    Check("The attacker takes 3 hits per model killed", "trig WHERE {s} AND rule_name = 'Deathstrike' AND effect = 'hits_on_enemy'",
          "value <> 3 * " + PAIR.format("models_killed_in_melee")), AUTO)
add("Self-Destruct(3)", "If this model is killed in melee, the attacking unit takes X hits. If this model survives melee, after both sides have finished attacking, it is immediately killed, and the enemy unit takes X hits.",
    unit("Att", "", blade(a=3)), unit("Def", "Self-Destruct(3)", FIST, models=3, tough=0),
    Check("The enemy takes 3 hits for every model that started the melee", "trig WHERE {s} AND rule_name = 'Self-Destruct' AND effect = 'hits_on_enemy'",
          "value <> 3 * " + PAIR.format("models_at_start_of_melee")),
    never("No Self-Destruct model survives a round in which it fought",
          "rnd WHERE {s} AND who = 'B' AND wounds_left > 0 AND EXISTS (SELECT 1 FROM att a WHERE a.matchup_id = rnd.matchup_id "
          "AND a.iteration = rnd.iteration AND a.game = rnd.game AND a.round = rnd.round AND a.is_melee = 1)"), AUTO)

# ------------------------------------------------------------ special strikes
def strike(rule_name):
    return f"trig WHERE {{s}} AND rule_name = '{rule_name}'"


add("Ravage(6)", "Once per round, when it's this model's turn to strike in melee, roll X dice before attacking, unless this unit is Fatigued. For each 6+ the target takes one wound.",
    unit("Att", "Ravage(6)", blade()), unit("Def", "", FIST, tough=60),
    Check("Rolls 6 dice", strike("Ravage") + " AND effect = 'dice'", "value <> 6"),
    once_per("round", strike("Ravage") + " AND effect = 'dice'"),
    at_least_once("About 1 die in 6 wounds (between 12% and 22%)", strike("Ravage") + " AND effect = 'wounds_on_6'",
                  "CASE WHEN ABS(AVG(value) / 6.0 - 1.0 / 6) < 0.05 THEN 1 ELSE 0 END", 1))
add("Ravage Aura", "This model and its unit get Ravage(+1).",
    unit("Att", "Ravage(2), Ravage Aura", blade()), unit("Def", "", FIST, tough=60),
    Check("Ravage(2) with the aura rolls 3 dice", strike("Ravage") + " AND effect = 'dice'", "value <> 3"))
add("Regenerative Strength", "Place one token on this model when it ignores a wound. Once per round, when it's this model's turn to strike in melee, roll as many dice as tokens on it before attacking, unless this unit is Fatigued. For each 4+ the target takes one wound.",
    unit("Att", "Regenerative Strength, Regeneration", blade(), tough=60), unit("Def", "", "FistB (A12)", tough=60),
    once_per("round", strike("Regenerative Strength") + " AND effect = 'dice'"),
    Check("Never more wounds than dice", strike("Regenerative Strength") + " AND effect = 'wounds_on_4'", "value > " + PAIR.format("dice")),
    at_least_once("About half the dice wound (between 42% and 58%)", "trig WHERE {s} AND rule_name = 'Regenerative Strength'",
                  "CASE WHEN ABS(1.0 * SUM(CASE WHEN effect = 'wounds_on_4' THEN value END) / SUM(CASE WHEN effect = 'dice' THEN value END) - 0.5) < 0.08 THEN 1 ELSE 0 END", 1),
    Check("Never more dice than wounds it has ignored so far in the game (Regeneration rolls passed)",
          strike("Regenerative Strength") + " AND effect = 'dice'",
          "value > (SELECT COALESCE(SUM(a.regen_saved), 0) FROM att a WHERE a.matchup_id = trig.matchup_id AND a.iteration = trig.iteration "
          "AND a.game = trig.game AND a.weapon = 'FistB' AND a.round <= trig.round)"))
for r, tname, a_unit in (("Takedown Strike(3)", "Takedown Strike", unit("Att", "Takedown Strike(3)", blade())),
                         ("Takedown Shot(3)", "Takedown Shot", unit("Att", "Takedown Shot(3)", gun()))):
    add(r, "Once per game, it may make X attacks at Quality 2+ with AP(2), Deadly(3), and Takedown.",
        a_unit, unit("Def", "", FIST, tough=60),
        Check("Makes 3 attacks", strike(tname) + " AND effect = 'attacks'", "value <> 3"),
        once_per("game", strike(tname) + " AND effect = 'attacks'", per="game"),
        Check("Each unsaved hit does 3 wounds (Deadly 3)", strike(tname) + " AND effect = 'wounds_dealt'", "value <> 3 * " + PAIR.format("unsaved_vs_ap2")),
        at_least_once("About 5 in 6 attacks hit (Quality 2+)", strike(tname) + " AND effect = 'hits_on_2'",
                      "CASE WHEN ABS(AVG(value) / 3.0 - 5.0 / 6) < 0.08 THEN 1 ELSE 0 END", 1),
        at_least_once("About 5 in 6 hits get through Defense 4+ at AP(2)", "trig WHERE {s} AND rule_name = '" + tname + "'",
                      "CASE WHEN ABS(1.0 * SUM(CASE WHEN effect = 'unsaved_vs_ap2' THEN value END) / SUM(CASE WHEN effect = 'hits_on_2' THEN value END) - 5.0 / 6) < 0.08 THEN 1 ELSE 0 END", 1))


# =====================================================================
# Batch 7: Enhanced auras with army-book text, feats, tokens, debuffs,
# ambush variants and the remaining simple auras.
# Base rule texts that no unit carries directly (Rapid Rush, Quick Shot,
# Enhanced X, ...) come from the army books' own rule lists.
# =====================================================================
def rate(what, table_where, num, den, expect, tol):
    return at_least_once(what, table_where, f"CASE WHEN ABS(1.0 * {num} / {den} - {expect}) < {tol} THEN 1 ELSE 0 END", 1)


def per_game_max(what, table_where, n):
    return Check(what, f"(SELECT scenario, COUNT(*) AS n FROM {table_where} GROUP BY scenario, matchup_id, iteration, game) WHERE {{s}}",
                 f"n > {n}")


def trg(rule_name, effect):
    return f"trig WHERE {{s}} AND rule_name = '{rule_name}' AND effect = '{effect}'"


SAME_GAME = "p.matchup_id = {0}.matchup_id AND p.iteration = {0}.iteration AND p.game = {0}.game"
SAME_ROUND = SAME_GAME + " AND p.round = {0}.round"

# ---- Enhanced auras
for base, enh in (("Wolfborn", "Enhanced Wolfborn Aura"), ("Rapid Blink", "Enhanced Rapid Blink Aura")):
    add(enh, f"This model and its unit get Enhanced {base}: it may move by up to 2D3\" from {base} (instead of only D3\").",
        unit("Att", f"{base}, {enh}", blade()), DUMMY,
        Check("The extra move is 2\" to 6\"", allowed(base), "value < 2 OR value > 6"),
        at_least_once("Every result from 2 to 6 comes up", allowed(base), "COUNT(DISTINCT value)", 5),
        Check("The unit never moves further than 6\"", rule_moves(base), "ABS(distance_moved) > 6"),
        once_per("round", rule_moves(base)))
add("Enhanced Scurry Aura", "This model and its unit get Enhanced Scurry: it moves +2\" on Advance and +4\" on Rush/Charge from Scurry (instead of only +1\" and +2\").",
    unit("Att", "Scurry, Enhanced Scurry Aura", blade()), STATUE,
    Check("Rush moves at most 16\"", MOVES + " AND move_type = 'rush'", "ABS(distance_moved) > 16"),
    at_least_once("A rush longer than 14\" happens", MOVES + " AND move_type = 'rush'", "MAX(ABS(distance_moved))", 15))
for base, enh in (("Harassing", "Enhanced Harassing Aura"), ("Guerrilla", "Enhanced Guerrilla Aura")):
    add(enh, f"This model and its unit get Enhanced {base}: they may move by up to 6\" from {base} (instead of only 3\").",
        unit("Att", f"{base}, {enh}", blade()), STATUE,
        Check("Moves 6\" at most", HR_ANY, "ABS(distance_moved) > 6"),
        once_per("round", HR_ANY),
        Check("A move longer than 3\" happens", f"(SELECT MAX(ABS(distance_moved)) AS v FROM {HR_ANY}) WHERE 1", "v IS NULL OR v < 4", min_rows=1))
for base, enh in (("Bloodborn", "Enhanced Bloodborn Aura"), ("Clan Warrior", "Enhanced Clan Warrior Aura"), ("Primal", "Enhanced Primal Buff")):
    add(enh, f"Gets Enhanced {base}: extra attacks on successful unmodified hit results of 5-6 from {base} (instead of only on 6)."
        + (ONCE if enh.endswith("Buff") else ""),
        unit("Att", f"{base}, {enh}", blade()), DUMMY,
        Check("Unfatigued: one extra attack per 5 or 6 rolled", XTRA + " AND effect = 'attacks_rolled' AND fresh = 1",
              "value <> (SELECT p.hit_sixes + p.hit_fives FROM att p WHERE " + SAME_TRIG + " AND p.attack_seq = trig.attack_seq)"),
        Check("Fatigued: its 6s hit but give nothing extra", A_MELEE + " AND fought_earlier = 1 AND total_hits > 0",
              "EXISTS (SELECT 1 FROM trig p WHERE p.rule_name = 'ExtraAttacks' AND p.owner = 'A' AND " + SAME_TRIG.replace("trig.", "att.")
              + " AND p.attack_seq = att.attack_seq)", min_rows=5),
        Check("Total hits = first hits + hits from the extra attacks", XTRA + " AND effect = 'hits'", "total_hits <> hits + value"))
for base, enh in (("Mischievous", "Enhanced Mischievous Aura"), ("Scrapper", "Enhanced Scrapper Aura")):
    add(enh, f"This model and its unit get Enhanced {base}: enemies must re-roll successful unmodified Defense results of 5-6 from {base} (instead of only results of 6).",
        unit("Att", f"{base}, {enh}", blade()), DUMMY,
        Check("Every defense 5 or 6 is re-rolled", A_DEFDICE + " AND roll_value >= 5", "reroll_value IS NULL"),
        Check("Nothing else is re-rolled", A_DEFDICE + " AND roll_value < 5", "reroll_value IS NOT NULL"))
add("Enhanced Highborn Aura", "This model and its unit get Enhanced Highborn: +8\"/+4\" range when shooting/charging from Highborn (instead of only +4\"/+2\").",
    unit("Att", "Immobile, Highborn, Enhanced Highborn Aura", gun(rng=7)), OUTPOST,
    at_least_once("A 7\" gun reaches a target 15\" away", A_SHOOT + " AND distance = 15", "COUNT(*)", 20))
add("Enhanced Knightborn Aura", "This model and its unit get Enhanced Knightborn: they always ignore shooting/charging wounds on rolls of 6+ from Knightborn (instead of only as long as this unit hasn't moved).",
    unit("Att", "", gun(a=20)), unit("Def", "Knightborn, Enhanced Knightborn Aura", FIST, tough=60),
    rate("After it moved: still ignores roughly 1 wound in 6 (between 12% and 22%)",
         A_SHOOT + " AND enemy_moved = 1 AND wounds > 0 AND defender_wounds_remaining > 0", "SUM(wounds - wounds_allocated)", "SUM(wounds)", 1.0 / 6, 0.05))
add("Enhanced Self-Repair Buff", "Pick one friendly unit, which gets Enhanced Self-Repair: wounds are ignored on rolls of 5-6 from Self-Repair (instead of only on 6+)." + ONCE,
    unit("Att", "", blade()), unit("Def", "Self-Repair, Enhanced Self-Repair Buff", FIST), *ignores_wounds(5))

# ---- simple auras, buffs and marks whose base rule is only defined in the army books
for r in ("Rapid Rush Aura", "Rapid Rush Buff"):
    add(r, "Gets Rapid Rush: this model moves +6\" when using Rush actions." + (ONCE if r.endswith("Buff") else ""),
        unit("Att", r, blade()), STATUE,
        Check("Rush moves at most 18\"", MOVES + " AND move_type = 'rush'", "ABS(distance_moved) > 18"),
        at_least_once("A rush longer than 12\" happens", MOVES + " AND move_type = 'rush'", "MAX(ABS(distance_moved))", 13),
        Check("Charges get no bonus (12\" at most)", MOVES + " AND move_type = 'charge'", "ABS(distance_moved) > 12", min_rows=5))
QS_RUSH = (A_SHOOT + " AND EXISTS (SELECT 1 FROM mv p WHERE " + SAME_ROUND.format("att") + " AND p.who = 'A' AND p.move_type = 'rush')")
for r in ("Quick Shot Aura", "Quick Shot Mark"):
    add(r, "Gets Quick Shot: this model may shoot after using Rush actions." + (ONCE if r.endswith("Mark") else ""),
        unit("Att", r, gun(rng=12)), STATUE,
        at_least_once("It shoots in an activation where it rushed", QS_RUSH, "COUNT(*)", 20))
add("(no rule)", "Baseline: a unit that rushes cannot shoot.", unit("Att", "", gun(rng=12)), STATUE,
    never("No shots in a round where it rushed", QS_RUSH), Check("It still shoots in other rounds", A_SHOOT, "0"), name="Baseline_no_shot_after_rush")
add("Melee Evasion Aura", "This model and its unit get Melee Evasion: enemies get -1 to hit rolls in melee when attacking them.",
    unit("Att", "", blade()), unit("Def", "Melee Evasion Aura", FIST), hits_on(5, A_MELEE + " AND fresh = 1", "Melee: "))
add("Melee Evasion Aura", "As above: melee only.", unit("Att", "", gun()), unit("Def", "Melee Evasion Aura", FIST),
    hits_on(4, A_SHOOT, "Shooting: "), name="Melee_Evasion_Aura_shooting")
add("Ranged Shrouding Aura", "This model and its unit get Ranged Shrouding: enemies shooting at them get -4\" range to a min. of 6\", as long as the unit hasn't activated yet or didn't move during its activation.",
    unit("Att", "Immobile", gun(rng=17)), unit("Def", "Immobile, Scout, Ranged Shrouding Aura", "RockB (30\", A1)"),
    never("A 17\" gun cannot shoot it from 15\" (range counts as 13\")", A_SHOOT))
add("Piercing Marksman Aura", "This model and its unit get Piercing Marksman: when shooting at enemies over 9\" away, weapons get AP(+1).",
    unit("Att", "Piercing Marksman Aura", gun()), DUMMY,
    saves_on(5, A_SHOOT + " AND distance > 9", "Over 9\": "), saves_on(4, A_SHOOT + " AND distance <= 9", "9\" or closer: "))
add("Ranged Slayer Aura", "This model and its unit get Ranged Slayer: when using Hold actions and shooting, weapons get AP(+2) if most models in the target have Tough(3) or higher.",
    unit("Att", "Immobile, Ranged Slayer Aura", gun(rng=30)), BIG,
    saves_on(6, A_SHOOT, "Holding, Tough(3)+ target: "))
add("Ranged Slayer Aura", "As above: no bonus after moving.", unit("Att", "Ranged Slayer Aura", gun()), BIG,
    saves_on(4, A_SHOOT + " AND self_moved = 1", "After moving: "), name="Ranged_Slayer_Aura_moving")
add("Ranged Slayer Aura", "As above: no bonus against small models.", unit("Att", "Immobile, Ranged Slayer Aura", gun(rng=30)), SMALL,
    saves_on(4, A_SHOOT, "1-wound models: "), name="Ranged_Slayer_Aura_vs_small")
add("Slayer Mark", "Pick one enemy unit, which friendly units get Slayer against: when using Hold actions and shooting, or when charging, weapons get AP(+2) if most models in the target have Tough(3) or higher." + ONCE,
    unit("Att", "Slayer Mark", blade()), BIG,
    saves_on(6, A_CHARGE, "Charging a Tough(3)+ target: "), saves_on(4, A_BACK, "Striking back: "))
add("Entrenched Buff", "Pick one friendly unit, which gets Entrenched: as long as they haven't moved during this round, enemy units shooting at them from over 12\" away get -1 to hit rolls." + ONCE,
    unit("Att", "Immobile", gun(rng=30)), unit("Def", "Immobile, Entrenched Buff", FIST),
    hits_on(5, A_SHOOT + " AND distance > 12 AND enemy_moved = 0", "Over 12\", target has not moved: "))
add("Entrenched Buff", "As above: not after moving.", unit("Att", "Immobile", gun(rng=30)), unit("Def", "Entrenched Buff", FIST),
    hits_on(4, A_SHOOT + " AND (distance <= 12 OR enemy_moved = 1)", "12\" or closer, or target moved: "), name="Entrenched_Buff_moving")
add("Guarded Buff", "Pick one friendly unit, which gets Guarded: +1 to Defense rolls, as long as during this round this unit hasn't activated yet or activated but didn't move during its activation." + ONCE,
    unit("Att", "Immobile", gun(rng=30)), unit("Def", "Immobile, Guarded Buff", FIST),
    saves_on(3, A_SHOOT + " AND enemy_moved = 0", "Target has not moved: "))
add("Guarded Buff", "As above: not after moving.", unit("Att", "Immobile", gun(rng=30)), unit("Def", "Guarded Buff", FIST),
    saves_on(4, A_SHOOT + " AND enemy_moved = 1", "Target moved: "), name="Guarded_Buff_moving")
add("Versatile Defense Aura", "This model and its unit get Versatile Defense: when attacked, pick one effect: +1 to Defense rolls, or enemies get -1 to hit rolls, as long as the unit hasn't activated yet or didn't move during its activation.",
    unit("Att", "Immobile", gun(rng=30)), unit("Def", "Versatile Defense Aura", FIST),
    Check("Target has not moved: exactly one of -1 to hit or +1 Defense", A_SHOOT + " AND enemy_moved = 0", "(hit_target = 5) + (defense_target = 3) <> 1"),
    Check("Target moved: no bonus", A_SHOOT + " AND enemy_moved = 1", "hit_target <> 4 OR defense_target <> 4"))
add("Versatile Reach Aura", "This model and its unit get Versatile Reach: when activated, pick one effect: +4\" range when shooting or +2\" move when charging.",
    unit("Att", "Immobile, Versatile Reach Aura", gun(rng=11)), OUTPOST,
    at_least_once("A 11\" gun reaches a target 15\" away", A_SHOOT + " AND distance = 15", "COUNT(*)", 20))
add("Defense(2)", "Counts as having Defense X+.", unit("Att", "", blade()), unit("Def", "Defense(2)", FIST),
    saves_on(2, A_MELEE, "Defense(2) on a Defense 4+ unit: "))
add("Sergeant", "This model gets AP(+1) when attacking.",
    unit("Att", "Sergeant", "5x BladeA (A3)", models=5, tough=0), DUMMY,
    Check("Only one model's attacks (3) get the AP bonus", A_MELEE + " AND defense_target = 5", "total_attacks <> 3"),
    Check("Every time the unit strikes, one share of the attacks has AP(+1)", A_MELEE + " AND defense_target = 4",
          "NOT EXISTS (SELECT 1 FROM att p WHERE " + SAME_ROUND.format("att") + " AND p.attacker = att.attacker AND p.weapon = 'BladeA' AND p.defense_target = 5)"),
    Check("No other save target appears", A_MELEE, "defense_target NOT IN (4, 5)"))
add("Takedown", "This model may pick any model in the target unit as its individual target for this weapon's attacks, which is resolved as if it was a unit of [1].",
    unit("Att", "", blade("Takedown")), unit("Def", "", FIST, models=5, tough=3),
    Check("Never kills more than the one model picked", A_MELEE, "models_killed > 1"),
    Check("Wounds do not carry over: at most 3 are applied to a Tough(3) model", A_MELEE, "wounds_allocated > 3"),
    at_least_once("Extra wounds are lost at some point", A_MELEE, "MAX(wounds - wounds_allocated)", 1))
add("Cumbersome", "May only use Hold or Advance actions, but can't shoot when moving.",
    unit("Att", "Cumbersome", gun()), DUMMY,
    never("Never rushes or charges", MOVES + " AND move_type IN ('rush', 'charge')"),
    Check("Only shoots when it has not moved", A_SHOOT, "self_moved <> 0"))

# ---- once-per-game feats
for r in ("Protection Feat", "Protection Feat Aura"):
    add(r, "Once per game, when this unit takes wounds and most of its models have this rule, you may use this rule and roll one die per wound, and on a 5+ it is ignored.",
        unit("Att", "", blade()), unit("Def", r, FIST),
        once_per("game", trg("Protection Feat", "wounds"), per="game"),
        Check("Never ignores more wounds than it took", trg("Protection Feat", "ignored_on_5"), "value > " + PAIR.format("wounds")),
        rate("About 1 wound in 3 is ignored (between 23% and 43%)", "trig WHERE {s} AND rule_name = 'Protection Feat'",
             "SUM(CASE WHEN effect = 'ignored_on_5' THEN value END)", "SUM(CASE WHEN effect = 'wounds' THEN value END)", 1.0 / 3, 0.10),
        Check("It is used on the first wounds of the game", "att WHERE {s} AND weapon = 'BladeA' AND wounds > 0 AND NOT EXISTS (SELECT 1 FROM att p WHERE "
              + SAME_GAME.format("att") + " AND p.weapon = 'BladeA' AND p.wounds > 0 AND (p.round < att.round OR (p.round = att.round AND p.attack_seq < att.attack_seq AND p.attacker = att.attacker)))"
              " AND (SELECT COUNT(*) FROM att p WHERE " + SAME_ROUND.format("att") + " AND p.weapon = 'BladeA' AND p.wounds > 0) = 1",
              "NOT EXISTS (SELECT 1 FROM trig p WHERE " + SAME_ROUND.format("att") + " AND p.rule_name = 'Protection Feat')"))
add("Speed Feat Aura", "This model and its unit get Speed Feat: once per game, when this unit moves, all models with this rule move +2\" when using Advance actions and +4\" when using Rush/Charge actions.",
    unit("Att", "Speed Feat Aura", blade()), STATUE,
    once_per("game", trg("Speed Feat", "used"), per="game"),
    Check("Rush moves at most 16\"", MOVES + " AND move_type = 'rush'", "ABS(distance_moved) > 16"),
    at_least_once("A rush longer than 12\" happens", MOVES + " AND move_type = 'rush'", "MAX(ABS(distance_moved))", 13),
    per_game_max("Only one move per game is longer than normal", MOVES + " AND move_type IN ('rush', 'charge') AND ABS(distance_moved) > 12", 1))
for r in ("Martial Prowess", "Inquisitorial Agent"):
    add(r, "Once per game, if all models in this unit have this rule, it may be activated even if it had already activated this round (stops being Fatigued when activated again).",
        unit("Att", r, blade()), DUMMY,
        once_per("game", trg(r, "extra_activation"), per="game"),
        at_least_once("The second activation is used", trg(r, "extra_activation"), "COUNT(*)", 20),
        at_least_once("In that round the unit moves or charges twice", trg(r, "extra_activation") +
                      " AND (SELECT COUNT(*) FROM mv p WHERE " + SAME_ROUND.format("trig") + " AND p.who = 'A' AND p.move_type IN ('charge', 'rush', 'advance')) >= 2",
                      "COUNT(*)", 20),
        Check("Its attacks after the extra activation are not Fatigued (hit on 4+)", trg(r, "extra_activation"),
              "(SELECT MIN(p.hit_target) FROM att p WHERE " + SAME_ROUND.format("trig") + " AND p.weapon = 'BladeA' AND p.role = 'charge' AND p.fresh = 1 "
              "AND p.attack_seq = (SELECT MAX(q.attack_seq) FROM att q WHERE q.matchup_id = p.matchup_id AND q.iteration = p.iteration AND q.game = p.game "
              "AND q.round = p.round AND q.attacker = p.attacker AND q.weapon = 'BladeA' AND q.role = 'charge')) > 4"))

# ---- token rules
NO_GROWTH = "Defensive Growth Aura is recognised but has no effect: the unit never gets its Defense bonus."
GROWTH = "at the beginning of each round if it's on the table and isn't Shaken, up to a max. of four tokens. For every two tokens, "
add("Precision Growth", "Place one token on this unit " + GROWTH + "models with this rule in this unit get +1 to hit rolls.",
    unit("Att", "Precision Growth", blade()), RUNNER,
    hits_on(4, A_MELEE + " AND fresh = 1 AND round = 1", "Round 1 (1 token): "),
    hits_on(3, A_MELEE + " AND fresh = 1 AND round IN (2, 3)", "Rounds 2-3 (2-3 tokens): "),
    hits_on(2, A_MELEE + " AND fresh = 1 AND round = 4", "Round 4 (4 tokens): ", ))
add("Piercing Growth", "Place one token on this unit " + GROWTH + "models with this rule in this unit get AP(+1) on their weapons.",
    unit("Att", "Piercing Growth", blade()), RUNNER,
    saves_on(4, A_MELEE + " AND fresh = 1 AND round = 1", "Round 1 (1 token): "),
    saves_on(5, A_MELEE + " AND fresh = 1 AND round IN (2, 3)", "Rounds 2-3 (2-3 tokens): "),
    saves_on(6, A_MELEE + " AND fresh = 1 AND round = 4", "Round 4 (4 tokens): "))
add("Fortified Growth", "If most models in this unit have this rule, place one token on it " + GROWTH + "enemies attacking this unit get AP(-1) to a min. of AP(0).",
    unit("Att", "Fast", blade(a=4, ap=2)), unit("Def", "Fortified Growth, Fearless", "FistB (A10)", tough=60),
    saves_on(6, A_MELEE + " AND enemy_fresh = 1 AND round = 1", "AP(2), round 1 (1 token): "),
    saves_on(5, A_MELEE + " AND enemy_fresh = 1 AND round IN (2, 3)", "AP(2), rounds 2-3 (2-3 tokens): "),
    saves_on(4, A_MELEE + " AND enemy_fresh = 1 AND round = 4", "AP(2), round 4 (4 tokens): "))
add("Defensive Growth Aura", "This model and its unit get Defensive Growth: place one token on it " + GROWTH + "this unit gets +1 to Defense rolls.",
    unit("Att", "Fast", blade(a=4)), unit("Def", "Defensive Growth Aura, Fearless", "FistB (A10)", tough=60),
    saves_on(4, A_MELEE + " AND enemy_fresh = 1 AND round = 1", "Round 1 (1 token): "),
    Check("Rounds 2-3 (2-3 tokens): target saves on 3+", A_MELEE + " AND enemy_fresh = 1 AND round IN (2, 3)", "defense_target <> 3"),
    Check("Round 4 (4 tokens): target saves on 2+", A_MELEE + " AND enemy_fresh = 1 AND round = 4", "defense_target <> 2"))
EARLY_REACH = ("The 18\" reach is measured when the bearer's activation starts, not after it moves. A unit that starts 24\" away and rushes to 12\" "
               "places no token in round 1, so its strike-back early in round 2 has no bonus. Same cause as the Speed Debuff finding.")
TARGET = "Once per game, during this model's activation, before attacking, pick X enemy units within 18\" and in line of sight of it, and place one token on them. "
add("Precision Target(1)", TARGET + "Friendly units get +1 to hit rolls when attacking them.",
    unit("Att", "Precision Target(1)", blade()), DUMMY,
    hits_on(3, A_CHARGE + " AND fresh = 1", "From its first activation on: "),
    Check("Striking back in later rounds: hits on 3+", A_BACK + " AND fresh = 1 AND round > 1", "hit_target <> 3"))
add("Piercing Target(1)", TARGET + "Friendly units get AP(+1) on their weapons when attacking them.",
    unit("Att", "Piercing Target(1)", blade()), DUMMY,
    saves_on(5, A_CHARGE, "From its first activation on: "),
    Check("Striking back in later rounds: target saves on 5+", A_BACK + " AND round > 1", "defense_target <> 5"))
TAG = "Once per game, during this model's activation, before attacking, place X tokens on one enemy unit within 24\" and in line of sight. When attacking, friendly units may remove one token from their target "
add("Precision Tag(2)", TAG + "before rolling to hit to get +1 to hit rolls.",
    unit("Att", "Precision Tag(2)", blade()), DUMMY,
    per_game_max("At most 2 attacks per game get the bonus", A_MELEE + " AND hit_modifier > 0", 2),
    Check("The bonus is +1", A_MELEE + " AND hit_modifier > 0", "hit_modifier <> 1"),
    at_least_once("Both tokens get used in a game", "(SELECT COUNT(*) AS n FROM " + A_MELEE + " AND hit_modifier > 0 GROUP BY matchup_id, iteration, game)", "MAX(n)", 2))
add("Piercing Tag(2)", TAG + "before rolling to block to get AP(+1) on their weapons.",
    unit("Att", "Piercing Tag(2)", blade()), DUMMY,
    per_game_max("At most 2 attacks per game get the bonus", A_MELEE + " AND defense_target > 4", 2),
    Check("The bonus is AP(+1)", A_MELEE + " AND defense_target > 4", "defense_target <> 5"),
    at_least_once("Both tokens get used in a game", "(SELECT COUNT(*) AS n FROM " + A_MELEE + " AND defense_target > 4 GROUP BY matchup_id, iteration, game)", "MAX(n)", 2))
SPOT = "Once per activation, before attacking, pick one enemy unit within 30\" and in line of sight of this model and roll one die, on a 4+ place a token on it. "
SPOT_ROUND = "EXISTS (SELECT 1 FROM att p WHERE " + SAME_ROUND.format("trig") + " AND p.weapon = 'GunA' AND p.active = p.owner AND {})"
add("Precision Spotter", SPOT + "Friendly units may remove tokens from their target before rolling to hit to get +X to hit rolls when attacking, where X is the number of removed tokens.",
    unit("Att", "Immobile, Precision Spotter", gun(rng=30)), DUMMY,
    once_per("round", trg("Precision Spotter", "token_roll_passed")),
    rate("The token roll passes about half the time (4+)", trg("Precision Spotter", "token_roll_passed"), "SUM(value)", "COUNT(*)", 0.5, 0.1),
    Check("Token placed: the shot in that activation gets +1 to hit", trg("Precision Spotter", "token_roll_passed") + " AND value = 1",
          SPOT_ROUND.format("p.hit_modifier < 1")),
    Check("No token: the shot in that activation gets no bonus", trg("Precision Spotter", "token_roll_passed") + " AND value = 0",
          SPOT_ROUND.format("p.hit_modifier > 0")))
add("Piercing Spotter", SPOT + "When attacking, friendly units may remove tokens from their target before rolling to block to get +AP(X) on their weapons, where X is the number of removed tokens.",
    unit("Att", "Immobile, Piercing Spotter", gun(rng=30)), DUMMY,
    once_per("round", trg("Piercing Spotter", "token_roll_passed")),
    rate("The token roll passes about half the time (4+)", trg("Piercing Spotter", "token_roll_passed"), "SUM(value)", "COUNT(*)", 0.5, 0.1),
    Check("Token placed: the shot in that activation gets AP(+1) if it hits", trg("Piercing Spotter", "token_roll_passed") + " AND value = 1",
          SPOT_ROUND.format("p.total_hits > 0 AND p.defense_target < 5")),
    Check("No token: the shot in that activation gets no bonus", trg("Piercing Spotter", "token_roll_passed") + " AND value = 0",
          SPOT_ROUND.format("p.defense_target > 4")))

# ---- once-per-activation effects on the enemy
add("Mind Control", "Once per activation, before attacking, pick one enemy unit within 18\" in line of sight, which must take a Morale Test. If failed you may move it by up to 6\" in a straight line in any direction. Each unit may only be moved once per round in this way.",
    unit("Att", "Mind Control", blade()), DUMMY,
    once_per("round", trg("Mind Control", "enemy_test_passed")),
    rate("A Quality 4+ enemy passes about half the tests", trg("Mind Control", "enemy_test_passed"), "SUM(value)", "COUNT(*)", 0.5, 0.1),
    Check("Failed test: the enemy is moved", trg("Mind Control", "enemy_test_passed") + " AND value = 0",
          "NOT EXISTS (SELECT 1 FROM mv p WHERE " + SAME_ROUND.format("trig") + " AND p.who = 'B' AND p.reason = 'Mind Control')"),
    Check("Passed test: the enemy is not moved", trg("Mind Control", "enemy_test_passed") + " AND value = 1",
          "EXISTS (SELECT 1 FROM mv p WHERE " + SAME_ROUND.format("trig") + " AND p.who = 'B' AND p.reason = 'Mind Control')"),
    Check("The enemy is moved 6\" at most", "mv WHERE {s} AND who = 'B' AND reason = 'Mind Control'", "ABS(distance_moved) > 6"))
add("Fatigue Debuff", "Once per activation, before attacking, pick one enemy unit within 18\" in line of sight, which must take a Morale Test. If failed, it becomes Fatigued.",
    unit("Att", "Fatigue Debuff", blade()), DUMMY,
    once_per("round", trg("Fatigue Debuff", "enemy_test_passed")),
    rate("A Quality 4+ enemy passes about half the tests", trg("Fatigue Debuff", "enemy_test_passed"), "SUM(value)", "COUNT(*)", 0.5, 0.1),
    Check("Failed test: the enemy's strikes in that activation only hit on 6", trg("Fatigue Debuff", "enemy_test_passed") + " AND value = 0",
          "EXISTS (SELECT 1 FROM att p WHERE " + SAME_ROUND.format("trig") + " AND p.weapon = 'FistB' AND p.active = 'A' AND p.hit_target <> 6)"))
add("Mend", "Once per activation, before attacking, pick one friendly model within 3\" with Tough, and remove D3 wounds from it.",
    unit("Att", "Mend", blade()), unit("Def", "", "FistB (A10)"),
    once_per("round", trg("Mend", "d3_roll")),
    Check("The roll is 1 to 3", trg("Mend", "d3_roll"), "value < 1 OR value > 3"),
    at_least_once("Every result from 1 to 3 comes up", trg("Mend", "d3_roll"), "COUNT(DISTINCT value)", 3),
    Check("Wounds removed = the roll, or all wounds if fewer", trg("Mend", "wounds_removed"),
          "value <> MIN(" + PAIR.format("d3_roll") + ", " + PAIR.format("wounds_before") + ")"))
SCOUT_CASTER = "Scout, Immobile, {}"
add("Difficult Terrain Debuff", "Once per activation, before attacking, pick one enemy unit within 18\" in line of sight, which counts as being in Difficult terrain once (next time the effect would apply)." + " [Difficult terrain: may not move more than 6\"]",
    unit("Att", "Scout, Immobile, Difficult Terrain Debuff", gun(rng=30)), DUMMY,
    Check("The enemy's move right after the bearer's activation is 6\" at most",
          "mv WHERE {s} AND who = 'B' AND move_type IN ('advance', 'rush', 'charge') AND first_act = 0", "ABS(distance_moved) > 6"),
    at_least_once("Without the debuff in place it still rushes 12\"", "mv WHERE {s} AND who = 'B' AND move_type = 'rush' AND first_act = 1", "MAX(ABS(distance_moved))", 12),
    at_least_once("The enemy does move", "mv WHERE {s} AND who = 'B' AND move_type IN ('advance', 'rush', 'charge')", "COUNT(*)", 20))
add("Dangerous Terrain Debuff", "Once per activation, before attacking, pick one enemy unit within 18\" in line of sight, which counts as being in Dangerous terrain once (next time the effect would apply)." + " [Dangerous terrain: roll one die per model (or per Tough value), each 1 is a wound]",
    unit("Att", "Scout, Immobile, Dangerous Terrain Debuff", gun(rng=30)), unit("Def", "", FIST, models=10, tough=0),
    Check("The enemy takes the test when it moves", "(SELECT COUNT(*) AS v FROM " + trg("Dangerous Terrain Debuff", "dice") + ") WHERE 1", "v < 20", min_rows=1),
    once_per("round", trg("Dangerous Terrain Debuff", "dice")),
    Check("Never more dice than the unit has models", trg("Dangerous Terrain Debuff", "dice"), "value > 10"),
    Check("Never more wounds than dice", trg("Dangerous Terrain Debuff", "wounds_on_1"), "value > " + PAIR.format("dice")),
    rate("About 1 die in 6 wounds", "trig WHERE {s} AND rule_name = 'Dangerous Terrain Debuff'",
         "SUM(CASE WHEN effect = 'wounds_on_1' THEN value END)", "SUM(CASE WHEN effect = 'dice' THEN value END)", 1.0 / 6, 0.05))
add("Unwieldy Debuff", "Once per activation, before attacking, pick one enemy unit within 18\" in line of sight, which gets Unwieldy on its weapons in melee once (next time the effect would apply)." + " [Unwieldy: strikes last when charging]",
    unit("Att", "Unwieldy Debuff", blade()), RUNNER,
    Check("An enemy that charges right after the bearer's activation strikes after the bearer",
          "att WHERE {s} AND weapon = 'FistB' AND role = 'charge' AND first_act = 0 AND enemy_fresh = 1",
          "NOT EXISTS (SELECT 1 FROM att i WHERE " + SAME_ACT + " AND i.weapon = 'BladeA' AND i.attack_order < att.attack_order)"))
add("Crossing Attack(6)", "Once per activation, when this model moves through enemy units, pick one of them and roll X dice. For each 6+ the target takes one wound.",
    unit("Att", "Flying, Crossing Attack(6)", gun(rng=12)), DUMMY,
    once_per("round", trg("Crossing Attack", "dice")),
    Check("Rolls 6 dice", trg("Crossing Attack", "dice"), "value <> 6"),
    rate("About 1 die in 6 wounds", trg("Crossing Attack", "wounds_on_6"), "AVG(value)", "6.0", 1.0 / 6, 0.06))
add("Reanimation Aura", "This model and its unit get Reanimation: when the unit is activated, roll as many dice as the max. number of models/wounds it could restore. For each 5+ you may restore one model/wound.",
    unit("Att", "", blade()), unit("Def", "Reanimation Aura", FIST),
    once_per("round", trg("Reanimation", "dice")),
    Check("Never restores more than it rolled 5+", trg("Reanimation", "restored"), "value > " + PAIR.format("passed_on_5")),
    Check("Never more dice than wounds the unit can have lost (24)", trg("Reanimation", "dice"), "value > 24"),
    rate("About 1 die in 3 restores a wound", "trig WHERE {s} AND rule_name = 'Reanimation'",
         "SUM(CASE WHEN effect = 'passed_on_5' THEN value END)", "SUM(CASE WHEN effect = 'dice' THEN value END)", 1.0 / 3, 0.06))

# ---- deployment variants
FIRST_MOVE = ("mv WHERE {{s}} AND who = 'A' AND round = {0} AND move_seq = 0 AND NOT EXISTS (SELECT 1 FROM mv p WHERE "
              + SAME_GAME.format("mv") + " AND p.who = 'A' AND p.round < {0})")
GAP = ("ABS(from_pos - (SELECT enemy_start_pos FROM rnd r WHERE r.matchup_id = mv.matchup_id AND r.iteration = mv.iteration "
       "AND r.game = mv.game AND r.round = {0} AND r.who = 'A')) <= {1}")
add("Rapid Ambush", "Counts as having Ambush, but may be deployed at the start of any round, including the first.",
    unit("Att", "Rapid Ambush", blade()), DUMMY,
    at_least_once("Acts in round 1", "mv WHERE {s} AND who = 'A' AND round = 1", "COUNT(*)", 20),
    Check("Arrives over 9\" from the enemy", FIRST_MOVE.format(1), GAP.format(1, 9)),
    Check("Arrives away from its normal starting line", FIRST_MOVE.format(1), "ABS(from_pos) = 12"),
    Check("Does not hold the objective on the round it arrives", ARRIVE + " AND round = 1", "controls <> 0"))
add("Repel Ambushers", "Enemy units using Ambush must be set up over 12\" away from this model's unit.",
    unit("Att", "Ambush", blade()), unit("Def", "Repel Ambushers", FIST),
    Check("The ambusher arrives over 12\" away", FIRST_MOVE.format(2), GAP.format(2, 12)))
add("Ambushing Piercing Shot", "Counts as having Ambush, and its weapons get AP(+1) when shooting on the round in which it deploys via this rule.",
    unit("Att", "Ambushing Piercing Shot, Slow", gun() + ", SwordA (A20)"), DUMMY,
    never("Does not act in round 1 (in reserve)", "mv WHERE {s} AND who = 'A' AND round = 1"),
    saves_on(5, A_SHOOT + " AND round = 2", "Shooting on the round it arrives: "))
add("Ambushing Piercing Shot", "As above: no bonus for a shooter that starts on the table.",
    unit("Att", "Ambushing Piercing Shot", gun()), DUMMY,
    saves_on(4, A_SHOOT, "Any round: "), name="Ambushing_Piercing_Shot_on_the_table")
add("Infiltrating Precision Strike", "Counts as having Infiltrate, and gets +1 to hit rolls in melee on the round in which it deploys via this rule.",
    unit("Att", "Infiltrating Precision Strike", blade()), DUMMY,
    never("Does not act in round 1 (in reserve)", "mv WHERE {s} AND who = 'A' AND round = 1"),
    Check("Arrives over 3\" from the enemy", FIRST_MOVE.format(2), GAP.format(2, 3)),
    hits_on(3, A_MELEE + " AND round = 2 AND fresh = 1", "Melee on the round it arrives: "),
    hits_on(4, A_MELEE + " AND round > 2 AND fresh = 1", "Later rounds: "))
add("Surprise Attack(6)", "Counts as having Infiltrate. The first time this unit is activated, pick one enemy unit within 6\" in line of sight, and roll X dice. For each 2+ it takes one hit with AP(1).",
    unit("Att", "Surprise Attack(6)", blade()), unit("Def", "", FIST, tough=60),
    once_per("game", trg("Surprise Attack", "dice"), per="game"),
    Check("Rolls 6 dice", trg("Surprise Attack", "dice"), "value <> 6"),
    Check("The enemy is within 6\"", trg("Surprise Attack", "distance"), "value > 6"),
    Check("Arrives over 3\" from the enemy", FIRST_MOVE.format(2), GAP.format(2, 3)),
    rate("About 5 in 6 dice hit (2+)", trg("Surprise Attack", "hits_on_2"), "AVG(value)", "6.0", 5.0 / 6, 0.06),
    rate("About 2 in 3 hits get through Defense 4+ at AP(1)", "trig WHERE {s} AND rule_name = 'Surprise Attack'",
         "SUM(CASE WHEN effect = 'unsaved_vs_ap1' THEN value END)", "SUM(CASE WHEN effect = 'hits_on_2' THEN value END)", 2.0 / 3, 0.07))
for r in ("Vanguard", "Fanatic"):
    add(r, "After this model is deployed, it may be placed anywhere fully within 9\" of its position, over 9\" away from non-Vanguard enemy units.",
        unit("Att", r, blade()), DUMMY,
        Check("Starts ahead of the normal line (12\" from centre) but within 9\" of it", ARRIVE + " AND round = 1",
              "ABS(start_pos) >= 12 OR ABS(start_pos) < 3"),
        Check("Starts over 9\" from the enemy", ARRIVE + " AND round = 1", "ABS(start_pos - enemy_start_pos) <= 9"))
add("Ambush Re-Deployment", "Once per game, when a unit where all models have this rule ends its activation, you may immediately remove it from the table, and deploy it as if it had Ambush at the beginning of the next round.",
    unit("Att", "Ambush Re-Deployment", gun(rng=30)), STATUE,
    once_per("game", trg("Ambush Re-Deployment", "removed_from_table"), per="game"),
    at_least_once("It is used", trg("Ambush Re-Deployment", "removed_from_table"), "COUNT(*)", 20),
    Check("It does not hold the objective on the round it left", trg("Ambush Re-Deployment", "removed_from_table"),
          "(SELECT r.controls FROM rnd r WHERE r.matchup_id = trig.matchup_id AND r.iteration = trig.iteration AND r.game = trig.game AND r.round = trig.round AND r.who = 'A') <> 0"),
    Check("It is back and acting in the next round", trg("Ambush Re-Deployment", "removed_from_table") + " AND round < 4",
          "NOT EXISTS (SELECT 1 FROM att p WHERE " + SAME_GAME.format("trig") + " AND p.round = trig.round + 1 AND p.weapon = 'GunA')"),
    Check("It comes back over 9\" from the enemy", trg("Ambush Re-Deployment", "removed_from_table") + " AND round < 4",
          "(SELECT ABS(r.start_pos - r.enemy_start_pos) FROM rnd r WHERE r.matchup_id = trig.matchup_id AND r.iteration = trig.iteration AND r.game = trig.game AND r.round = trig.round + 1 AND r.who = 'A') <= 9"))
BACK = ("rnd WHERE {s} AND who = 'B' AND wounds_left > 0 AND EXISTS (SELECT 1 FROM rnd p WHERE " + SAME_GAME.format("rnd")
        + " AND p.who = 'B' AND p.round < rnd.round AND p.wounds_left = 0)")
add("Reinforcement", "At the beginning of the next round after a unit where all models have this rule is destroyed, you may place a new copy of it fully within 9\" of any table edge, over 9\" away from enemy units. Units that deploy via Reinforcement can't seize or contest objectives on the round they deploy, and this rule doesn't apply to the new copy of the unit.",
    unit("Att", "", blade(a=6, ap=2)), unit("Def", "Reinforcement", FIST, models=3, tough=0),
    at_least_once("A destroyed unit is back on the table in a later round", BACK, "COUNT(*)", 10),
    Check("The copy does not hold the objective on the round it arrives", "rnd WHERE {s} AND who = 'B' AND EXISTS (SELECT 1 FROM rnd p WHERE "
          + SAME_GAME.format("rnd") + " AND p.who = 'B' AND p.round = rnd.round - 1 AND p.wounds_left = 0) AND NOT EXISTS (SELECT 1 FROM rnd p WHERE "
          + SAME_GAME.format("rnd") + " AND p.who = 'B' AND p.round < rnd.round - 1 AND p.wounds_left = 0)", "controls <> 0", min_rows=10),
    Check("The copy arrives at a table edge", "mv WHERE {s} AND who = 'B' AND move_seq = 0 AND move_type IN ('advance', 'rush', 'charge') AND EXISTS (SELECT 1 FROM rnd p WHERE "
          + SAME_GAME.format("mv") + " AND p.who = 'B' AND p.round = mv.round - 1 AND p.wounds_left = 0) AND NOT EXISTS (SELECT 1 FROM rnd p WHERE "
          + SAME_GAME.format("mv") + " AND p.who = 'B' AND p.round < mv.round - 1 AND p.wounds_left = 0)", "ABS(from_pos) <> 12", min_rows=10))


# =====================================================================
# Batch 8: casters and faction-dependent rules. These scenarios name an army
# book (faction_a / faction_b), which gives the caster that book's spells.
# Table spl has one row per casting attempt.
# =====================================================================
BOOK = "Battle Brothers"   # spells: Psychic Terror (1), Lightning Fog (2, 4 hits), Cerebral Trauma (3, 6 hits AP1) ...
CASTS = "spl WHERE {s} AND who = 'A'"
SPONGE = unit("Def", "", FIST, tough=60)
CASTER_T = "Gets X spell tokens at the start of each round, but can't have more than 6 at once. Once per activation, before attacking, spend as many tokens as the spell's value to try casting one or more spells (only one try per spell). Pick a target and roll one die, and on 4+ resolve the spell's effect."
add("Caster(2)", CASTER_T, unit("Att", "Caster(2)", blade()), SPONGE,
    Check("A spell works exactly when the roll is 4+", CASTS, "success <> (roll >= 4)"),
    Check("No modifier to the roll", CASTS, "total_modifier <> 0"),
    Check("Each try costs the spell's value in tokens", CASTS, "tokens_before - tokens_after <> spell_cost OR tokens_after < 0"),
    Check("Never holds more than 6 tokens", CASTS, "tokens_before > 6"),
    Check("Never has more tokens than 2 per round played", CASTS, "tokens_before > 2 * round"),
    Check("First try of the game in round 1 starts from 2 tokens", CASTS + " AND round = 1 AND spell_seq = 0", "tokens_before <> 2"),
    Check("Only one try per spell per activation",
          "(SELECT scenario, COUNT(*) AS n FROM " + CASTS + " GROUP BY scenario, matchup_id, iteration, game, round, spell_name) WHERE {s}", "n > 1"),
    Check("Lightning Fog deals its 4 hits when cast, none when it fails", CASTS + " AND spell_name = 'Lightning Fog'", "hits_dealt <> 4 * success"),
    faction_a=BOOK)
add("Spell Amplifier", "Gets +1 to casting rolls.", unit("Att", "Caster(2), Spell Amplifier", blade()), SPONGE,
    Check("Every casting roll has +1", CASTS, "total_modifier <> 1"),
    Check("A spell works exactly when the roll is 3+", CASTS, "success <> (roll >= 3)"), faction_a=BOOK)
add("Casting Buff", "Once per activation, before attacking, pick one friendly model within 12\" with Caster, which gets +1 to casting rolls once (next time the effect would apply)." + " [sim: the bearer buffs itself]",
    unit("Att", "Caster(2), Casting Buff", blade()), SPONGE,
    Check("The first casting roll of an activation has +1", CASTS + " AND spell_seq = 0", "total_modifier <> 1"),
    Check("Later rolls in the same activation have no bonus", CASTS + " AND spell_seq > 0", "total_modifier <> 0", min_rows=3),
    Check("A spell works exactly when roll + bonus is 4+", CASTS, "success <> (roll + total_modifier >= 4)"), faction_a=BOOK)
add("Caster Group", "Pick one model with this rule in this unit to have Caster(X), where X is the total number of models with this rule in this unit. The caster loses all unspent spell tokens at the end of the round.",
    unit("Att", "Caster Group", blade(), models=3, tough=3), SPONGE,
    Check("Three models: never more than 3 tokens (unspent ones are lost each round)", CASTS, "tokens_before > 3"),
    Check("Round 1 starts with 3 tokens", CASTS + " AND round = 1 AND spell_seq = 0", "tokens_before <> 3"),
    at_least_once("It casts", CASTS, "COUNT(*)", 20), faction_a=BOOK)
add("Spell Drain", "Once per activation, before attacking, pick one enemy model within 18\" in line of sight, which must take a Morale Test. If failed, it loses 2 spell tokens.",
    unit("Att", "Spell Drain", blade()), unit("Def", "Caster(1)", FIST, tough=60),
    once_per("round", trg("Spell Drain", "enemy_test_passed")),
    rate("A Quality 4+ enemy passes about half the tests", trg("Spell Drain", "enemy_test_passed"), "SUM(value)", "COUNT(*)", 0.5, 0.12),
    Check("Failed test: loses 2 tokens (or all it has); passed: none", trg("Spell Drain", "tokens_lost"),
          "value <> (1 - " + PAIR.format("enemy_test_passed") + ") * MIN(2, " + PAIR.format("enemy_tokens_before") + ")"),
    faction_b=BOOK)
SPELL_WOUNDS = "trig WHERE {s} AND rule_name = 'Knightborn' AND effect = 'blocked_spell_wounds'"
for r in ("Spell Resistance", "Spell Resistance Aura", "Knightborn"):
    add(r, "When a unit where most models have this rule takes wounds, roll one die for each. If the wound was from a spell, then it is ignored on a 2+.",
        unit("Att", "Caster(3)", blade()), unit("Def", r, FIST, tough=60),
        rate("About 5 in 6 wounds from spells are ignored",
             "(SELECT (SELECT SUM(value) FROM " + SPELL_WOUNDS + ") AS blocked, (SELECT SUM(wounds_dealt) FROM spl WHERE {s} AND who = 'A') AS through) WHERE 1",
             "blocked", "(blocked + through)", 5.0 / 6, 0.06),
        name=r.replace(" ", "_") + "_vs_spells", faction_a=BOOK)
SHROUD = "If most models in this unit have this rule, when they are targeted by an enemy unit for charging, that unit gets -2\" range to a min. of 6\", as long as during this round this unit hasn't activated yet or activated but didn't move during its activation."
for r in ("Melee Shrouding", "Melee Shrouding Aura"):
    add(r, SHROUD, unit("Att", "", blade()), unit("Def", "Immobile, " + r, "RockB (A2)"),
        never("A unit with a 12\" charge cannot charge it from over 10\" away", MOVES + " AND move_type = 'charge' AND ABS(distance_moved) > 10"),
        at_least_once("It still gets charged from closer", MOVES + " AND move_type = 'charge'", "COUNT(*)", 20),
        hits_on(4, A_MELEE + " AND fresh = 1", "No effect on hit rolls: "), faction_b="DAO Union")
    add(r, SHROUD, unit("Att", "", blade()), unit("Def", "Immobile, " + r, "RockB (A2)"),
        never("Other army books too: no charge from over 10\" away", MOVES + " AND move_type = 'charge' AND ABS(distance_moved) > 10"),
        at_least_once("It still gets charged from closer", MOVES + " AND move_type = 'charge'", "COUNT(*)", 20),
        hits_on(4, A_MELEE + " AND fresh = 1", "Other army books too: no effect on hit rolls: "),
        name=r.replace(" ", "_") + "_other_book", faction_b="Battle Brothers")
ZAP = "att WHERE {s} AND weapon = 'ZapA'"
add("Crossing Strike", "Once per activation, when this model moves through enemy units, pick one of them and attack it with this weapon as if it was shooting. This weapon may only be used in this way.",
    unit("Att", "Flying", "GunA (12\", A10), ZapA (12\", A6, Crossing Strike)"), DUMMY,
    at_least_once("The weapon gets used", ZAP, "COUNT(*)", 20),
    Check("Only while passing through the enemy (logged at 1\"), as a shooting attack", ZAP, "distance <> 1 OR is_melee <> 0"),
    once_per("round", ZAP),
    Check("Only in its own activation, after moving", ZAP, "active <> 'A' OR self_moved <> 1"))

# =====================================================================
# Single-use Buffs, Marks and Debuffs: "gets X once (next time the effect would apply)"
# =====================================================================
FIST_FRESH = "att WHERE {s} AND weapon = 'FistB' AND fresh = 1"
OFF = {  # what an attack looks like while the effect is off
    ("Precision Fighter Buff", "Precision Fighting Mark", "Precision Attacks Buff"): hits_on(4, A_MELEE),
    ("Precision Shooting Mark",): hits_on(4, A_SHOOT),
    ("Piercing Shooting Mark",): saves_on(4, A_SHOOT),
    ("Defense Debuff",): saves_on(4, A_MELEE),
    ("Precision Debuff",): Check("the enemy hits on 4+", FIST_FRESH, "hit_target <> 4"),
    ("Piercing Debuff",): Check("the enemy keeps AP(2)", "att WHERE {s} AND weapon = 'FistB' AND total_hits > 0", "defense_target <> 6"),
    ("Bane in Melee Buff", "Bane Mark"): no_rerolls(),
    ("Rending Mark",): Check("no rending hits", A_MELEE, "rending_hits <> 0"),
    ("Shred Mark",): Check("no extra wounds", A_MELEE + " AND defender_wounds_remaining > 0", "wounds_allocated <> total_hits - saves"),
    ("Relentless Mark",): no_extra(A_FAR),
    ("Unstoppable Mark",): saves_on(5, A_MELEE),
    ("Regeneration Buff",): no_wound_rolls(),
    ("Enhanced Self-Repair Buff",): Check("Self-Repair works on 6+", A_MELEE + " AND wounds > 0", "regen_target <> 6"),
    ("Stealth Buff",): hits_on(4, A_FAR),
    ("Entrenched Buff",): hits_on(4, A_SHOOT),
    ("Guarded Buff",): saves_on(4, A_SHOOT),
}
SINGLE_USE = [r for names in OFF for r in names] + [
    "Furious Buff", "Furious Mark", "Thrust in Melee Buff", "Enhanced Primal Buff", "Precision Shooter Buff",
    "Unpredictable Fighter Mark", "Unpredictable Shooter Mark", "Slayer Mark", "Increased Shooting Range Buff",
    "Increased Shooting Range Mark", "Quick Shot Mark"]


def only_when(check, boosted):
    """The same check on attacks with the single-use effect on (1) or off (0)."""
    rows = check.rows
    for table in ("att", "roll", "trig"):
        rows = rows.replace(f"{table} WHERE {{s}}", f"{table} WHERE {{s}} AND boosted = {boosted}")
    return Check(check.what if boosted else "While it is off: " + check.what, rows, check.bad, check.min_rows)


for scen in SCENARIOS:
    # A test in a round where the buff was used up had it on (one test in the round).
    if scen.rule in ("Bravery Buff", "No Retreat Buff"):
        test_with_buff = (" AND EXISTS (SELECT 1 FROM rule_triggers t WHERE t.effect = 'used_up' AND t.matchup_id = mor.matchup_id "
                          "AND t.iteration = mor.iteration AND t.game = mor.game AND t.round = mor.round) AND NOT EXISTS (SELECT 1 FROM mor p "
                          "WHERE " + SAME_ROUND.format("mor") + " AND p.who = 'B' AND p.morale_seq <> mor.morale_seq)")
        scen.checks = [Check(c.what, c.rows + test_with_buff, c.bad, 10) if c.rows.startswith("mor WHERE") else c for c in scen.checks
                       if "never Shaken" not in c.what]
        scen.checks.append(Check("Used up by a test", trg(scen.rule, "used_up"), "0", 10))
    if scen.rule not in SINGLE_USE or scen.name != scen.rule.replace(" ", "_"):
        continue
    scen.checks = [c if "strike_back" in c.rows else only_when(c, 1) for c in scen.checks]
    scen.checks += [only_when(c, 0) for names, c in OFF.items() if scen.rule in names]
    scen.checks.append(Check("Used up by the next use", trg(scen.rule, "used_up"), "0"))
    scen.checks.append(Check("Never used more often than it was switched on",
                             trg(scen.rule, "used_up"), "(SELECT COUNT(*) FROM trig p WHERE " + SAME_GAME.format("trig") +
                             " AND p.effect = 'used_up') > (SELECT COUNT(*) FROM trig p WHERE " + SAME_GAME.format("trig") +
                             " AND p.effect = 'switched_on')"))
MARK_FAR = A_SHOOT + " AND distance > 18"
for mark, plain in (("Precision Shooting Mark", hits_on(4, MARK_FAR, "Over 18\": ")), ("Piercing Shooting Mark", saves_on(4, MARK_FAR, "Over 18\": "))):
    add(mark, "As above: the enemy must be within 18\".", unit("Att", "Immobile, " + mark, gun(rng=30)), STATUE,
        plain, never("Never switched on out of reach", trg(mark, "switched_on")), name=mark.replace(" ", "_") + "_out_of_reach")

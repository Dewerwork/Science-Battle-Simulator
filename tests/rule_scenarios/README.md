# Rule scenario checks

`run_rule_scenarios.py` plays a small 1v1 scenario for each special rule with
the detailed logger on, loads the logs into SQLite and checks every logged die
and result against the official rule text. It runs as the `rule_scenarios`
ctest and from the GUI (Rules, "Check special rules").

    python tests/rule_scenarios/run_rule_scenarios.py --out rule_check

- `scenarios.py` holds the scenarios and checks. A check names a set of logged
  rows and a condition that must never be true for them.
- `PASS`: rows were found and none broke the rule.
  `FAIL`: some did; one example row is printed.
  `NOT EXERCISED`: the situation never came up, so nothing was proven.
  `KNOWN ISSUE`: fails, but the check carries a `known_issue` note, so the
  test run stays green until someone decides what to do about it.
- `--self-test` removes each rule from its own scenario and confirms its
  checks stop passing. A rule listed as `BLIND` has checks that prove nothing.
- With `--out`, `report.csv` lists every check and `rule_scenarios.sqlite` holds all the logs for a closer look.
- The rule texts belong to One Page Rules, so they are not in this repository.
  `--texts FILE` (JSON, `{"rule name": "text"}`) adds them to the report.
  `python scripts/import_army_forge.py --rule-texts FILE` downloads them.

Unit A's weapons must end in `A` and unit B's in `B`; that is how an attack is
tied to its owner. The raw CSV files label board sides, which swap in game 2 of
a match, so use the `att`, `roll`, `trig`, `mv`, `mor`, `rnd` and `spl` (casting attempts) tables instead.

## Army books (spells and faction-dependent rules)

A scenario can name an army book with `faction_a=` / `faction_b=` in `add(...)`.
The runner writes it as a `faction_a:` / `faction_b:` line in the matchup file
(`faction:` sets both sides), which `batch_test` passes to the unit parser. A
caster only has spells when its unit has an army book.

## Rules without a scenario

33 of the 340 rule names have no scenario because a 1v1 on an empty table
cannot show them: cover, terrain, line of sight and transports (17), rules that
need a second friendly unit (9), rules that only matter after the enemy unit
is destroyed (4), and Spawn / Split (2).

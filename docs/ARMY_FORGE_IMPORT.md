# Importing units from Army Forge

`scripts/import_army_forge.py` replaces the PDF scraper (`scripts/parse_pdf_loadouts.py`).
Army Forge serves every army book as structured JSON, so unit stats, weapon profiles,
per-unit upgrade costs and upgrade semantics come straight from the source.

```bash
python scripts/import_army_forge.py --list                      # official Grimdark Future books
python scripts/import_army_forge.py "Human Defense Force" -o army_data
python scripts/import_army_forge.py --all -o army_data           # every official book
build/opr_pipeline army_data -o pipeline_output                   # expand loadouts as before
```

Only the Python standard library is needed. `--save-raw DIR` keeps the raw Army Forge
JSON, and `--from-file` converts a saved book without network access.

`opr_pipeline` saves its progress to `pipeline_output/pipeline_progress.tsv` after each
faction. If you stop it, run the same command again and it skips the factions that already
finished (a faction that was cut off part-way is expanded again from its start). It starts
over by itself if you change the mode or `-l` limit, or edit a `*_units.json`; pass `--fresh`
to redo everything anyway.

## Default loadouts only

To simulate each unit once, as Army Forge lists it with no upgrades, skip `opr_pipeline`:

```bash
python scripts/import_army_forge.py --all -o army_data
python scripts/extract_base_units.py --input-dir army_data -o default_loadouts.json
build/batch_sim default_loadouts.json -o defaults.bin
build/analyze_results csv-stats defaults.bin default_loadouts.json defaults.csv
```

One match per pairing leaves visible dice luck in the results. Add `-n <count>` to
`batch_sim` to play every pairing that many times (each a best of 3); `-n 100` takes
100 times as long and writes a 100 times larger results file, and the analysis tools
then report win rates over all of those matches.

Writing `.json` keeps each unit's faction name in the results (`.txt` works too, but every
unit is then labelled with the file name). With the 48 v3.6.1 books this is 1,087 units;
units with rules the parser doesn't know yet are listed in `defaults.bin.excluded.tsv`
and left out of the run (see Known limits).

## Output

The same `*_units.json` schema `opr_pipeline` already reads, plus structured fields on
each upgrade group taken from Army Forge:

| field     | meaning |
|-----------|---------|
| `variant` | `replace`, `upgrade` or `attachment` |
| `targets` | equipment names being replaced |
| `affects` | which models/items: `all`, `any`, `exactly N`, `up to N` |
| `select`  | how many options may be picked: `any`, `exactly N`, `up to N` |

Units and options also carry `gear`: each weapon and item whole, so an item that is
replaced takes its rules and weapons with it.

`opr_pipeline` takes upgrades one at a time, like a player in Army Forge, and checks each
against what the unit carries at that moment. A weapon can only be replaced while the unit
has it, "replace all" changes the models that still have the weapon, and Tough from
equipment adds up. All 48 books give 2.36 million loadouts; combining the groups freely
gave 10.56 million, most of them impossible.

When `variant` is present `opr_pipeline` uses these fields instead of guessing from the
header text. PDF-parser output has no `variant` and expands exactly as before.

What the structured path handles that the header heuristics did not:

- Replacing several items at once ("Replace Pistol and Hand Weapon") removes all of them.
- "Replace all X" gives every model the new gear (e.g. 5x Heavy Lance on Combat Bikers).
- Upgrades and attachments that grant weapons (Combat Bike, Demo Charge) add the weapon.
- Costs are the unit total, as Army Forge prices them, so "all models" costs aren't multiplied.
- Replacements can target gear granted by another option (e.g. "Replace Sgt. Pistol").

`Tough(X)` and `Defense(X)` from equipment belong to the models that carry it. When that isn't
the whole unit, the loadout says how many: `1x Tough(3)` is one Weapon Team, `2x Defense(3)`
two models with shields. The same goes for other rules that count model by model: Impact, Heavy
Impact, Vengeance, Melee Slayer, Fortified, Precision Spotter and Piercing Spotter. Ratings from
several sources add up: Caster(1) and Caster(2) make Caster(3), and so do Tough, Fear and
Transport. The simulator uses the better Defense while most of the models that
are left have it.

## Known limits

- A `*_units.json` made before December 22, 2026 has no `gear`, so its upgrade groups are
  combined freely and most of the loadouts can't really be built. Import again.
- Any other rule from equipment that one model carries counts for its whole unit. Caster, Sergeant,
  Spell Accumulator, Spell Drain, Stealth Buff and the Tags and Targets are the exception: a squad
  has them on one model, and lists with combined squads say `2x Caster(1)` (`ONE_MODEL` in
  `scripts/build_armies.py`).
- Loadouts expanded before the Dec 22 2026 review gave one model's shield to the whole unit and
  left out Weapon Teams' Tough, and did not add up ratings. Import, run `opr_pipeline --fresh`
  and reduce again.
- Aircraft are not simulated, and Spawn and Split only in full games. Loadouts with them parse but
  the duels flag them as unrankable via `Unit::input_issue`.

## Tests

`ctest -R army_forge` runs the importer unit tests and an end-to-end check that converts
pinned samples in `tests/data/army_forge/`, expands them with the pipeline, checks specific
loadouts and points, and parses every generated loadout.

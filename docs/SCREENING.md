# Screening round and finals

All 48 books expand to 2.27 million different loadouts. All-vs-all would be about
5 x 10^12 matches (over a month), so big sets are ranked in two runs:

1. **Screening** (`screen_sim`): every loadout plays the same panel of opponents.
   The best 5 loadouts of each unit go through.
2. **Finals** (`batch_sim`): the finalists play each other, all-vs-all, with fresh
   matches. Publish rankings from this run, not from the screening.

```
cd pipeline_output
reduce_loadouts . -o all_factions_merged.reduced.json
screen_sim all_factions_merged.reduced.json
batch_sim all_factions_merged.reduced.finalists.json -n 10 -o finals.bin
python ../scripts/analysis_suite.py finals.bin all_factions_merged.reduced.finalists.json \
    -o finals_out --members all_factions_merged.reduced.json.members.tsv
```

`--members` only matters if identical loadouts were merged across units; it gives
the merged units their results back.

For a report on the screening itself (best build of every unit, how much the
loadout matters, factions, traits and rules of the best builds), run
`python ../scripts/screening_report.py all_factions_merged.reduced.json -o screening_out`
(GUI: "Screening report" under 4. Analyze results). It reads the files screen_sim
wrote next to the input, not the input itself.

The analysis suite reads the finals results, not the screening's `.screen.bin`:
the screening results of the finalists are in `<prefix>.finalists.tsv`. In the
finals tables, faction and rule averages describe each unit's best builds, not
all of its builds.

## How it works

- **Panel.** Each unit's cheapest, middle (median by loadout count) and most
  expensive loadout. If several loadouts share that price, a hash picks one:
  arbitrary, but the same one every run. Look at `<prefix>.panel.json`, or use
  `--panel-only` to see the size of the run before starting it.
- **Matches.** One best-of-3 match against each panel opponent (`-n` for more),
  alternating seats.
- **Choosing finalists.** A curve fitted over all units (each unit counting once)
  gives the win rate expected for a points cost. Loadouts are ranked within their
  unit by how far their odds of winning beat that curve. Raw win rate would nearly
  always pick the most expensive build.
- **Stopping and continuing.** Results are saved every few seconds. Run the same
  command again to continue. It refuses to continue with other loadouts or options;
  use `--fresh` to start over.
- **After the Buffs change.** Buffs, Marks and Debuffs became single use in December
  2026. A screening made before that is updated when you run the same command: only
  the loadouts that have such a rule (0.3% of the full set) are played again. The
  others also met a few panel opponents that have one, which moved their win rate by
  0.03 points on average, against 0.5 of dice noise. `--fresh` plays everything again.
- **Memory.** `batch_sim` holds every unit in memory (about 9 KB each, 20 GB for
  the full set). `screen_sim` reads the file in pieces and needs well under 1 GB.

## Limits

- Results are relative to the panel. A build that beats most of the panel but
  loses to the field's best builds is only found out in the finals.
- Describe the finals as "best of the loadouts that made the finals".
- `-n 10` is enough for finals rankings: each loadout plays about 100,000 matches.
  The results file is 8 bytes per match (about 2 GB for 5,000 finalists at `-n 10`).

# Army list builder

`web/army-builder/` is a static web page: pick a faction, 2,000 or 4,000 points, a slider
from surviving over winning to damaging, and units to keep or leave out. It gives one legal list with a
reason for every unit. The search runs in the visitor's browser, so any static host works.

To try it: `python -m http.server -d web/army-builder`, then open http://localhost:8000.

## Where the numbers come from

`scripts/build_army_data.py` makes `web/army-builder/data`:

1. **Duels.** Every legal loadout plays 48 opponents of six kinds (hordes, infantry,
   elites, light vehicles, monsters, tanks). Each unit's best few builds per job go on.
   Squads are also added as combined units (two squads as one).
2. **Full games** (`army_battles`). Random legal armies play each other. A regression per
   faction gives what each build adds to its army: games won, enemy points destroyed, and
   how many of its own points are still on the table at the end.
3. **Better opponents.** Armies that are good by those numbers play each other, and the
   regression is redone on both rounds.

What a build adds is measured inside armies, so it already contains things a duel misses,
such as more units holding more objectives. On top of it the page adds:

- a small bonus or penalty for a Hero's aura on a melee, shooting or mixed squad, measured
  in the same games;
- a penalty when the list destroys less of an enemy type than an average list.

The middle of the slider is winning. Towards surviving it uses the army's points left at
the end of the game, towards damaging the enemy points destroyed.

Every unit on the page shows winning (win rate added, from the full games), damaging (enemy
points destroyed per duel) and surviving (share of itself left after a duel). Value for
points is only a side note.

## Rebuilding

Do this after new army books or rule changes. It needs numpy and Node.js.

```
cmake --build build -j
python scripts/build_army_data.py pipeline_output/all_factions_merged.reduced.json
```

The input is what `reduce_loadouts` writes. All 48 books take about 25 minutes on 4 cores.
`--resume` reuses the duels and games already in the work folder, for the same input.
In the app this is the form "Rebuild army builder data".

## Full games

`scripts/army_games.py lists.txt -o games` (in the app: "Full games between army lists")
plays every list in the file against every other and writes two tables:

- `games_lists.csv`: per list its win rate, objectives held, share of the enemy army
  destroyed and share of its own army left;
- `games_matchups.csv`: the same per pair of lists.

A lists file is what the page's "Copy list" button gives, one list after another:

```
== Battle Brothers, 1990 points
Pathfinders [10] Q4+ D4+ | 210pts | Battleborn, Fearless, Strider
10x hand weapon (A1), 10x 18" heavy rifle (A1, AP(1))
+ Master Brother [1] Q3+ D3+ | 100pts | Battleborn, Fearless, Hero, Tough(3)
hand weapon (A1), 18" burst heavy rifle (A3, AP(1))
```

Two lines per unit, and "+" joins a Hero to the unit above. The lists are not checked
against the army building rules.

Underneath runs `army_battles <units.txt> <armies.txt> <pairs.txt> <out.tsv> [seed]`. The table is
72" x 48" with D3+2 objectives and 4 rounds. Every activation goes through the duel engine,
so combat, morale and special rules are the ones the duels use. Joined Heroes share auras
with their unit. Left out: terrain, transports, and rules that affect other friendly units.

## Checks (December 22, 2026)

| | 2,000 points | 4,000 points |
|---|---|---|
| Win rate of the page's lists against new random legal lists | 92% | 96% |
| Weakest faction | 76% | 77% |

- Random lists are an easy opponent. No list has been tested on a real table.
- The slider trades wins for the other two. At 2,000 points the surviving end loses about
  5% fewer of its own points and wins 83% of games; the damaging end destroys about 1% more
  enemy points and wins 89%.
- The sum of what the builds add explains most of the differences between random armies
  (correlation 0.70 with results it had not seen, where about 0.75 is the most the dice allow).

`ctest -R army_builder` rebuilds the data for the pinned sample books and checks every list
against OPR's army building limits.

## Putting it online

The `Army builder page` workflow publishes the folder with GitHub Pages, which is free for
a public repository. In the repository's Settings, under Pages, set Source to
"GitHub Actions". Then run the workflow from the Actions tab. It never runs by itself.

The page names units and rules from One Page Rules' army books. Read their current terms for
fan-made tools before sharing it widely.

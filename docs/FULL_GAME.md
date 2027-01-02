# Full games between armies

A duel says how one unit does against one other unit. This plays whole armies by the
Grimdark Future core rules (v3.6.1): it turns the finalists and the screening panel into
army lists, plays them, and reports which lists win, how much they destroy and how much
of them survives.

## From results to armies

In the app: "Build and test armies". On the command line:

```
python scripts/build_armies.py finalists.tsv panel.tsv -o armies
```

The inputs are `.finalists.tsv` tables from `screen_sim`. For the panel's own results run
`screen_sim` on the `.panel.json` it wrote. One of the two tables is enough.

1. **Lists.** Every faction gets legal lists of four kinds: *winning* prefers builds that win
   their duels, *damaging* those that deal most per 100 points, *surviving* those that have
   most of themselves left, *balanced* all three. Some lists have few big units, some many
   small ones. Limits: one Hero per 500 points, 1 + points/1000 copies of a unit, one unit
   per 200 points, no unit over 35% of the points, models or Tough up to points/20.
2. **Improving.** Every list plays a random share of the others. The best third of each kind
   stays, changed copies of them replace the rest, and it starts again (`--rounds`, default 4).
3. **Final.** The best list of each kind and faction plays every other one in new games.

The final lists hold only about half of all units, because a unit that is no strong pick
drops out of the search. `--every-unit` ("A list for every unit" in the app) also searches the
best list that must hold each unit of a faction, one search per unit that fits the points.
Those lists play in the final too, and `_coverage.csv` then says for every unit how far its best
list is behind the faction's best. With `--rounds 12 --foes 100` this takes hours for all
factions. A stopped run goes on after its last finished round when started again with the same
settings (`--fresh` starts over); the final itself starts again from its beginning.

| File | Contents |
|---|---|
| `armies.txt` | the final lists, best first; `army_games.py` can play them again |
| `armies_lists.csv` | per list: win rate, objectives, enemy destroyed, own army left |
| `armies_units.csv` | per unit of each list: enemy points destroyed, share left, rounds on an objective |
| `armies_matchups.csv` | every pairing |
| `armies_coverage.csv` | every unit of every faction: how many final lists hold it, its best list, how far that is behind the faction's best |
| `armies_replay.txt` | one game told move by move |

`scripts/army_games.py lists.txt -o games` plays lists you already have, for example from
the army builder page (format: [ARMY_BUILDER.md](ARMY_BUILDER.md)).

## Searching for the strongest list

`search_armies.py` ("Search the strongest army list" in the app) searches deeper than
`build_armies.py`, and for as long as you like:

```
python scripts/search_armies.py finalists.tsv panel.tsv -o search --rounds 10
python scripts/search_armies.py finalists.tsv panel.tsv -o search --rounds 5      (5 more rounds)
```

The tables hold the loadouts that did best in duels, and a loadout can be poor in a duel but good in
an army. `--all-builds all_factions_merged.reduced.json` ("All legal loadouts" in the app) lets units
use any legal loadout; the tables are then only where the search starts. It can also be added to
a search that is already going. Every round, each unit gets a few loadouts that were never played,
and a quarter of the new lists are strong lists with other loadouts. The model learns what each
weapon and upgrade of a unit is worth, from all its loadouts that have it, so it can judge millions
of loadouts after playing thousands. Aircraft and units with Spawn or Split, which no table has because
the duels leave them out, take part too.

`--rounds` is how many rounds to play now. With the same output name they are added to those
already played, with the same result as playing all of them at once. A stopped run keeps its
finished rounds. `--fresh` starts over. Needs numpy (`python -m pip install numpy`).

### What "strongest" means

You choose it with two options ("Opponents" and "Aim for" in the app):

| `--against` | The lists play |
|---|---|
| `top` (default) | the other top lists, as the mix that is hardest to beat (see below) |
| `factions` | the best list found so far of every faction, each equally often |
| `random` | random legal lists, one of every faction. With `--all-builds` their loadouts are random too, otherwise they come from the tables |

| `--aim` | What counts |
|---|---|
| `wins` (default) | the win rate |
| `minimum` | the win rate, but a list below `--minimum` % (default 50) in any match-up ranks behind all lists without such a match-up |
| `margin` | the lead in objectives held. In a game where both sides hold as many, the lead in points destroyed decides; destroying a whole army counts as one objective |

```
python scripts/search_armies.py finalists.tsv panel.tsv -o search --against random
python scripts/search_armies.py finalists.tsv panel.tsv -o search --against factions --aim minimum --minimum 45
```

Results of different choices can't be compared, so every choice but the default is a search of its
own, with files such as `search_factions_minimum_lists.csv`. `--rivals search_top_lists.txt` lets it
start from lists that another search already found.

**Without `top`** there is no archive. The opponents are renewed every fourth round, so that no list
can be made for one set of them, and the best lists play them with new dice to see if there is a
better one than four rounds before. After two such checks without a better list, more is explored.
The final knock-out against random lists uses lists that nobody has met.

**The minimum.** A match-up is the faction of the opponent, or with `top` one of the top lists. Dice
can put a good match-up below the minimum, so it counts as missed only where dice can't explain it (95%): in the
last step of the knock-out, with 320 games a match-up, that is about 4 points below. If no list
reaches the minimum everywhere, the ones that miss it by least come first, and the search says so.
Against factions or random lists, the opponents of the match-ups below it play up to half again as
many games, so that the search looks for lists that do better there. `_lists.csv` counts the
match-ups clearly under the minimum. With `top` the minimum only ranks the final lists: the mix
already looks for the weak spots.

Whatever the choice, `_lists.csv` also gives the win rate against an average field: two good lists
of every faction that were never on the panel.

### Against the top lists

A list can win 85% against an average field and still lose to the one list made to beat it. So the search keeps an **archive**
of top lists, which nobody ever leaves, and works out the **mix** of them that is hardest to beat:
if both players kept picking the best answer to each other, they would end up playing this mix. All
new lists are made to beat it. 

Every round, a model of the games so far estimates what each unit, loadout and trait of a list is
worth (number of units, Heroes in squads, range of the guns...). It picks `--lists` (default 1,200)
of many thousands of new legal lists, with more tries for the eight most promising factions. They
play the mix, and the best lists of all play extra games. Every fourth round is a **hunt**: the best
new lists play the mix again, then the six best of those with new dice. Up to four that beat it join
the archive, and the mix is worked out anew. In the first four rounds there is no archive yet, and
the best list of every faction by the duels stands in. A search from an older version gets its
archive when it goes on.

When two hunts in a row find nothing that beats the mix, the search is probably done, and says so.
"win % of the ten best" in `_rounds.csv` starts lower after every hunt with a find, because the mix
got harder; compare it only between rounds with the same mix.

A search can get stuck on the first good kind of list. Against that:

- About a fifth of the new lists are **expeditions**: they must do without one or two of the units
  that the faction's best list spends most on, and build on their own best lists for three rounds.
- The other lists are not only copies of the leaders, but also of the best list around every other
  main unit of the faction.
- Several models, each made from a random share of the evidence, do the picking. Where they
  disagree, more is tried.
- Some are random. After two hunts without a find, expeditions and random lists get more of the
  round ("explored more" in `_rounds.csv`).
- **`--rivals`** ("Lists to beat" in the app) adds the top lists of other searches to the archive.

No search can prove that it found the best list. The best protection is several searches with other
seeds and output names, and then one that has to beat all their top lists:

```
python scripts/search_armies.py finalists.tsv panel.tsv -o second --seed 2 --rounds 12
python scripts/search_armies.py finalists.tsv panel.tsv -o search --rivals second_top_lists.txt --rounds 8
```

At the end there is a knock-out: the best lists play the mix with new dice, the better ones go on
with four times as many games, and the last four again. Lists that end within each other's margin
are equally good as far as this can tell; `validate_list.py` (below) can compare two of them with
many more games. The search doesn't build combined squads whose two halves have different loadouts.

| File | Contents |
|---|---|
| `search_lists.txt` | the ten best lists, best first, then the best of every other faction; `army_games.py` can play them |
| `search_lists.csv` | their win rate against the mix and against an average field that was never on the panel, with 95% margins, their worst match-up, and their traits |
| `search_top_lists.txt` | only against the top lists: the archive, the largest share of the mix first; for `--rivals` |
| `search_matchups.csv` | the ten best against the top of the archive, or against every faction |
| `search_shape.csv` | per trait: random lists, the best lists, and what one step of it is worth in the model |
| `search_rounds.csv` | the progress, round by round, and what every hunt found |

Strong factions get several times as many new lists as weak ones, so the best list of a weak faction
is less well searched. `--even` ("Same effort for every faction" in the app) gives every faction the
same number of new lists and test games. It may differ between runs of the same search.

`-f` makes new lists only for one faction, with all others as opponents. It may differ between runs
of the same search: ten rounds for all factions, then five for one of them.

## Validating a list

`validate_list.py` ("Validate an army list" in the app) checks with up to millions of games
whether one list is as good as it looks:

```
python scripts/validate_list.py search_lists.txt -n 1000000
python scripts/validate_list.py my_list.txt --against search_lists.txt -o mine -n 1000000
```

It tests the first list of the file, or the one called `--name`. Its rival is the best list so far:
the first one of `--against`, or without `--against` the first list of another faction in the same
file. A quarter of the games are between these two. In the rest both play all other lists, and the
report compares how they do against the same opponents, every faction counting the same.

`-n` is how many games to play now, in all. With the same output name they are added to those
already played. `validation_matchups.csv` has a row per opponent.

Two margins are shown. The one of a match-up is the luck of the dice, and more games shrink it. The
one of the lead says how much the result would move if other factions had been the opponents, and
more games do not shrink it: only more opponents do. Neither covers what the simulator
itself gets wrong, or how people play.

## Surveying lists instead of searching

`build_armies.py` looks for strong lists: weak ones are dropped and copies of good ones are
changed, so it says little about units and lists that lost early. `survey_armies.py` ("Survey
army lists" in the app) drops nothing:

```
python scripts/survey_armies.py finalists.tsv panel.tsv -o survey -p 2000,4000
```

- Every loadout that fits gets `--lists` (default 9) legal lists that hold it. The rest of the
  list is random, every unit of the faction equally likely whatever its duels say. That makes
  about 55,500 lists at 2,000 points and 61,000 at 4,000.
- Every list meets `--opponents` (default 30) random lists, every faction equally likely, and
  plays each four times with the same dice: once per play style of the AI. The opponent always
  plays to win. So the styles are compared on the same lists and the same opponents.
- A stopped run goes on after the last opponent it finished. A finished run goes on with a
  higher `--opponents`.
- It uses every core. `-t 12` ("Threads" in the app) uses 12, with the same results; a stopped
  run can go on with another number. `build_armies.py` and `army_games.py` have it too.

| Play style | The AI |
|---|---|
| winning | the normal AI: it goes for kills and objectives and does not weigh its own losses |
| damaging | cares less about objectives and not about its own losses |
| surviving | weighs its own losses as much as what it destroys |
| balanced | between winning and surviving |

| File | Contents |
|---|---|
| `survey_factions.csv` | per faction and style: average win rate, enemy destroyed, army left |
| `survey_units.csv` | per unit and style: how much better lists with it do than the faction's average list |
| `survey_loadouts.csv` | the same per loadout, and what it did itself |
| `survey_lists.csv`, `survey_lists.txt` | every list in every style, and the lists themselves |

"+-" is the 95% margin. A single list has only `--opponents` games per style, so its win rate
is rough (about +-18 points at 30). Units and loadouts average over all lists that hold them.

`-p 2000,4000` does both sizes in both scripts, each with its own files. At 2,000 points 51
units are too big for a legal list and are left out; at 4,000 every unit fits.

## The game

- **Table.** 72" x 48", 15 pieces of terrain that block sight, give Cover, are Difficult or
  Dangerous. D3+2 objectives over 9" apart, outside the deployment zones; after a roll-off the
  sides place one each in turn.
- **Deployment.** The winner of another roll-off picks an edge, deploys first and starts round
  1. One unit at a time within 12" of the own edge. Transports with passengers, Scout, Ambush,
  Vanguard and Reinforcement. Re-Deployment takes turns, up to two units each. Ambush units may
  deploy like the others, and may arrive in any later round; one that left the table with Ambush
  Re-Deployment comes back in the next.
  Units inside a transport that is still in reserve can't act, and count as arriving with it.
- **Rounds.** Four, one activation at a time. Who finishes first starts the next round. Units with
  Inquisitorial Agent or Martial Prowess can use their second activation at any time in the round.
- **Transports.** A unit gets in by moving into contact when there is room (only living models take
  room), and out again within 6" in a later activation.
- **Moving.** Hold, Advance, Rush and Charge with the unit's own speed. Units never move
  through others, friend or enemy, and end over 1" from them. When the straight way is
  blocked they go around with one bend. Charges ignore the 1" rule and also bend around
  Difficult ground. Difficult terrain limits a move to 6", or to
  its edge if that is further. Dangerous terrain rolls dice for
  units that cross it or are activated in it (a unit that moves a few inches for free, with
  Bounding, Wolfborn or Rapid Blink, can do so before a Hold and still counts as holding); one model in it is enough, though a squad
  bunches up a little to pass a corner. Teleport places the unit, whatever is on the way.
- **Shooting.** Every model has its own spot in the unit and needs an enemy model in range and
  line of sight; the best weapons are carried by those that have one. No unit can be seen
  through, whatever its size. A target has Cover when most of its models are in Cover with their whole base, or
  hidden from the middle of the shooting unit. A unit shoots at up to two targets
  with different weapon types; a squad's guns and the same gun of its Hero have one target.
  Every model uses all its weapons. A model picked by Takedown or by a spell counts as a unit
  of one: only its own rules and shared auras protect it, with the unit's Defense. Takedown
  picks the Hero first, then the model with the best special weapon, among the models it can see in range.
  Range, sight and Cover of both targets are measured before the first shot.
- **Who strikes.** Models that can get within 3" of an enemy: as many as fit around that side
  of the other unit, and not those at the back of a charge that was nearly too long.
- **Instinctive** units that can shoot from where they stand, or charge, have to attack the closest
  enemy they can do that to. Otherwise they are free to move.
- **Spells**, Buffs, Marks and the like come before the attacks, before or after the move. Casters within 18" spend
  tokens to help or hinder: also the other casters of the same unit, and with the tokens of Spell
  Accumulators within 12" of them.
- **Melee, morale, fatigue, Shaken.** As in the rules; half strength counts models.
  A melee is lost by the unit that took more wounds in the whole activation, spells and
  dangerous terrain included. Nobody tests after a tie, nor against a unit that was
  destroyed. A joined Hero strikes at the same time as the squad. The defender may choose
  not to strike back, to stay fresh for a better charge of its own; the AI does so rarely.
  Of several Fear(X) or Brace(X) the highest counts, and Shaken units fail every test, even
  with Fearless.
  Retaliate, Deathstrike and the Self-Destruct of dead models hit back right after the strikes
  that set them off; those who live go off at the end.
- **Rules that add up.** The same rule from two places counts once. Rules with different names
  add up even when they do the same, such as Good Shot and Precision Shooter Aura. A rule for
  units "where most models have it" stops when the Hero without it is half of what is left.
- **Heroes** join a unit and share its auras, Musician and Banner. Everything else is each
  part's own: a rule that decides how a unit deploys or moves (Ambush, Scout, Teleport, Hit &
  Run...) needs the squad and its Hero to have it, and only models with Quick Shot shoot after a
  Rush. A Caster Group and the Hero leading it are two casters. Marks, Buffs, Debuffs and spells can pick any
  legal friend or enemy.
- **Spawn and Split** put a new unit on the table, with the profile from the army book
  (`include/army/spawned_units.hpp`). Spawn does so when its model is activated, once per game, also
  when it is Shaken, but not from inside a transport. Split does so when the unit is destroyed or
  routs; the new unit may have Split itself. The new unit stands fully within 6" of the model that
  has the rule (for Split: of the last model), over 1" from every unit. It can't seize or contest
  on that round, but it may act. A Hero stands in the middle of its squad here, so what it spawns may
  always stand next to the squad. In a unit with a joined Hero the rule works as long as a model that
  has it was alive before the last blow. New units cost nothing, so losing them counts as no points
  lost; what they destroy and hold counts for the unit that brought them.
- **Aircraft** only Advance: in a straight line, with 30" added to their usual distance, over all units
  and terrain, and they may stop anywhere on the table. They may move less, also 0", but never count as
  holding. While Shaken they still make this move, do nothing else, and recover. They don't hold or contest
  objectives and can't be charged. Weapons aimed at them have 12" less range and -1 to hit; weapons with
  Unstoppable ignore both, and spells and rules that "pick" a unit are not affected. To the other
  units an Aircraft is a unit like any other: it blocks sight, and they stay 1" away. It can't have a joined Hero.
  It carries passengers as any transport does.
- **Combined units** have both squads' special models. Two models with Caster(1) are two casters,
  each with its own tokens and its own try at every spell. Two Sergeants, Spell Accumulators, Spell
  Drains, Stealth Buffs, Tags or Targets each do their own part too. Those models are removed last.
- **Objectives.** Taken within 3" at the end of a round by a unit that isn't Shaken, kept
  after leaving, neutral while both sides are there. Most objectives after round 4 wins.

Attacks, morale and spell effects use the duel engine, so a rule fix there counts here too.
What only a full game knows (terrain, single models, picking targets) is switched on by
`GameState::table` and leaves the duels as they were.

Lists with a rule the simulator doesn't know are refused.

## The AI

For every unit it could activate, the AI compares places to go and enemies to charge. Each
gets a score in army points: enemy points it expects to destroy, what the spot does for
holding objectives at the end, and for the surviving and balanced styles the points it expects to
lose there. The normal AI leaves those out: it wins more games that way against itself. How much a unit does
to another comes from 16 trial attacks with the real combat rules before the game.

Besides that it places objectives far apart when it has more units than the enemy and close
together when it has fewer, picks the edge with more objectives and cover close by, casts before it
moves when the spells are worth clearly less afterwards, hands out Buffs for moving before it moves, keeps Ambush units back while there is
nothing to gain, and spends second activations where they do most.

It looks one activation ahead. It does not plan a whole round, and a strong player will do
better. Both sides use the same AI, so lists that need clever play are underrated.

`army_battles ... --simple a` plays side A with a simple AI (nearest objective, nearest
enemy). Over 3,840 games with
the same list on both sides the real AI won 86% against it and lost 5%.

## Simplified

- A unit moves as one circle, and its models have fixed spots in it. Players would spread a
  squad out or string it along a wall.
- Line of sight goes from the middle of a model to the middle of another, and to both flanks
  of targets with one or two models. Spells and rules that pick a unit in line of sight use the middle of
  the caster's unit and three spots of the target.
- Protection Feat waits for wounds that would take at least a fifth of what the unit has left.
- Distances to an objective are measured from the edge of the unit's circle: a squad can turn a model
  towards it.
- Special rules about distance ("over 9" away") measure between the two circles.
- While comparing places to go, the AI estimates how much of a squad is in range and sight;
  the shot itself is worked out model by model.
- The duels leave out Aircraft, Spawn and Split.
- The AI never parks an Aircraft on top of another unit, and only guesses what Crossing Strike will do on the way.
- The AI uses Spawn at the first chance, and doesn't save it for a better moment.

## army_battles

`army_battles <units.txt> <armies.txt> <pairs.txt> <out.tsv> [seed]` with `--units <file>`
(results per unit), `--trace <file>` (one game move by move), `--simple a|b`, `--styles` (side a in every play style) and `--no-terrain`.
`ctest -R army_battle_rules` checks the rules one by one, `ctest -R army_lists` the lists.

# The referee: one game against a person

`army_referee` plays one full game ([FULL_GAME.md](FULL_GAME.md)) in which a person plays
one side, or both, and the dice can be rolled somewhere else. It is the part of the
Tabletop Simulator opponent that knows the rules: a script on the table shows what it says
and sends back what the player clicked and what the dice showed.

```
army_referee <units.txt> <armies.txt> [--human a|b|both] [--dice outside]
             [--table <file>] [--seed <n>] [--resume <file>]
```

`units.txt` and `armies.txt` are the files `army_battles` takes; the armies file has two
lines, army A and army B. Army A deploys along the edge y = 0.

## What it says and what it is told

It writes one JSON object per line and reads one line for each question.

| It writes | Meaning | Answer |
|---|---|---|
| `{"t":"setup",...}` | the table and every unit with its number, once | |
| `{"t":"state",...}` | where every unit is and how it is doing, before each question | |
| `{"t":"say","text":...}` | what happened, in words | |
| `{"t":"act","what":"shoot","unit":3,"foe":9}` | a unit starts something, before its dice are rolled: `activate`, `shoot`, `fight`, `strike_back`, `morale`, `cast` or `dangerous`; `foe` is -1 when it is aimed at nobody | |
| `{"t":"roll","n":3,"why":"hit","need":4,"unit":3}` | unit 3 rolls three dice; each one that reaches 4 hits. What else it says is below. A roll to hit with a weapon, or to block its hits, also has `"weapon":"plas-blob rifle","profile":"24\", A2, AP(2)","carried":4`: the weapon, what it does, and how many models attack with it | `dice 2 4 6` |
| `{"t":"ask","what":"deploy_unit","side":0,"units":[..]}` | which unit to deploy | `unit 3` |
| `{"t":"ask","what":"deploy_spot","unit":3,"depth":12}` | where its middle goes | `at 30.5 6` |
| `{"t":"ask","what":"activate_unit","side":0,"units":[..],"delay":[..]}` | which unit goes next, or which one of `delay` passes with its Delayed Action | `unit 3`, `delay 3` |
| `{"t":"ask","what":"order","unit":3,"reach":[6,12,12],"free":0,"carried":false,"cast":false,"board":[]}` | what it does; see below | `hold`, `advance 30 14`, `rush 30 20`, `charge 9`, `stay`, `cast`, `board 4`, `hold 30 14` |
| `{"t":"ask","what":"targets","unit":3,"units":[9,11]}` | what it shoots at | `shoot 9`, `shoot 9 11`, `shoot none` |
| `{"t":"ask","what":"ambush","unit":3}`, `"scout"` | set this unit aside to Ambush, or to deploy last with Scout? | `yes`, `no` |
| `{"t":"ask","what":"load","unit":4,"units":[..]}` | who starts inside transport 4; asked again until `none` | `unit 3`, `none` |
| `{"t":"ask","what":"redeploy","side":0,"units":[..]}` | Re-Deployment: which unit deploys again | `unit 3`, `none` |
| `{"t":"ask","what":"vanguard","unit":3}` | where it is placed with Vanguard, within 9" | `at 30.5 6`, `none` |
| `{"t":"ask","what":"arrive","unit":3}` | where it comes in from Ambush; `none` waits for a later round, but not after `leave` | `at 30.5 6`, `none` |
| `{"t":"ask","what":"return","unit":3}` | where the Reinforcement copy comes in, within 9" of an edge | `at 30.5 6`, `none` |
| `{"t":"ask","what":"spawn","unit":12,"at":[30,20],"reach":[2.9,5.1]}`, `"split"` | where the new unit 12 goes: its middle is put that far from `at`, in the direction of the answer. `none`: Spawn asks again next time, Split is lost | `at 33 24`, `none` |
| `{"t":"ask","what":"activate_again","side":0,"units":[..]}` | only second activations are left: who takes one | `unit 3`, `none` |
| `{"t":"ask","what":"strike_back","unit":3,"foe":9}` | strike back at 9, and be Fatigued? | `yes`, `no` |
| `{"t":"ask","what":"coordinate","unit":4,"units":[..]}` | Coordinate of unit 4: who activates right after it | `unit 3`, `none` |
| `{"t":"ask","what":"leave","unit":3}` | Ambush Re-Deployment: leave the table and come back next round? | `yes`, `no` |
| `{"t":"ask","what":"withdraw","unit":3}` | Reinforcement: take it off now that it is Shaken? | `yes`, `no` |
| `{"t":"refused","why":...}` | the answer can't be done; the question comes again | |
| `{"t":"end",...}` | objectives held, the winner, points lost | |

`why` on a roll is `hit`, `block`, `test` (any other roll where each die that reaches `need`
counts) or `roll` (a die read some other way, such as who goes first). `unit` is who rolls:
the target for a `block`. Every roll that isn't a plain attack with a weapon also names its
`rule` and what the dice do: `"rule":"Regeneration","does":"ignores the wound"` with `"need":5`
is "5+ ignores the wound", and for a `roll` `does` says how to read the die ("1-3: army A,
4-6: army B"). Dice that are rolled one at a time say which one it is: `"die":2,"of":9`.
Only the roll for who goes first has no `unit`.

In an order, `reach` is how far the unit can Advance, Rush and Charge. `cast` does everything
"before attacking" from where the unit stands (spells, Buffs, Marks, Breath Attack), possible
when `"cast"` is true, and the same question comes again. Otherwise it happens after the move. `board 4` moves
into transport 4, one of those in `board`. When `free` is over 0, `hold 30 14` first moves up to that
many inches (Bounding, Wolfborn, Rapid Blink) and still counts as a Hold. While other units wait,
`activate_unit` also lists units that can activate a second time.

Aircraft have `"aircraft":true` in the setup and in their orders. They take `advance` (up to `reach[0]`
inches, over everything) and `hold`, which is an Advance of 0". They are asked while Shaken too.

Units that Spawn and Split can bring are in the setup from the start, after both armies, with
`"from":3` for the unit that brings them. Until then the state has them as `"where":"unborn"`.

A move names the spot the player clicked. When another unit is in the way it goes around with one bend. The unit goes as far towards it as its move and
the terrain allow, and stops short when the spot itself is taken. `stay` keeps a unit inside
its transport.

In place of any answer:

- `undo` takes the game back to the start of the last activation, or to the last choice of
  a unit. The referee writes `{"t":"rewound"}`, the state, and the question again.
- `save <file>` writes the game so far. `--resume <file>` carries it on, with the same
  units, armies and table.
- `quit` ends the program.

A saved game is the list of answers given so far. With the same answers the game goes the
same way, so resuming and taking back both play the answers again, silently. The same file
is what to send along when the referee seems to have a rule wrong. Games saved before the questions
above were added can't be resumed.

## The table file

```
# terrain <name> <effects> <x0> <y0> <x1> <y1>      objective <x> <y>
terrain ruin sight,cover 30 20 42 28
terrain swamp difficult 10 18 20 26
terrain mines dangerous 52 20 58 26
objective 15 24
```

Inches on the 72" x 48" table. Effects are any of `sight` (blocks line of sight), `cover`,
`difficult`, `dangerous`, or `none`. Without `--table` the table is a random one from the seed.

## What the player decides

Who starts inside a transport, which units are set aside for Ambush and Scout, where each unit
deploys, is placed with Vanguard or arrives, which unit activates, once or a second time, its action
and where it goes or whom it charges, whether it casts before it moves, what it shoots at, and
whether it strikes back. Units with Instinctive shoot the closest enemy, as their rule says.

The rest is still done for the player's side the way the AI does it for its own: which
spells are cast and on whom, tokens to help or hinder a spell, Reinforcement's withdrawal, and
every "pick a unit" rule. The edges and the objectives are those of the table file.

## In the code

- `ArmyPlayer` in `army/army_battle.hpp` is asked in place of the AI; `ArmyBattle::players`
  holds one for each side that a person plays. Every answer is checked against the rules.
- `ArmyBattle::table` plays on a given table. `ArmyBattle::guesses` is a second roller for
  trying out spots, so that real dice are only asked for when the game rolls.
- `DiceRoller::Source` (only with `BATTLE_OUTSIDE_DICE`, which `army_referee` is built with)
  hands every roll to someone else.

`ctest -R army_referee` plays a game with a scripted stand-in for the table, saves and
resumes it, and takes a move back.

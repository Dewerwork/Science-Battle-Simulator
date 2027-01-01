# Playing against the AI in Tabletop Simulator

Three parts run on the same computer:

1. `army_referee` knows the rules and plays the AI's army ([REFEREE.md](REFEREE.md)).
2. `scripts/tts_bridge.py` runs the referee and offers what it says to the table, on this
   computer only (`http://127.0.0.1:39500`).
3. `tts/battle_sim_table.lua` is the table's Global script. It moves the models, rolls the
   dice, shows what is happening and sends back what the player chose.

## Setting up

Open the app (`run_gui.bat`), press **Play in Tabletop Simulator…** on the Home page and
follow the window. It has four pages:

1. **Simulator.** Says whether `army_referee` is built, and builds it at a button press.
2. **Armies.** Two Army Forge share links ("Share as link" in Army Forge), yours and the
   AI's, or a saved game to carry on. "Check lists" reads both lists
   (`scripts/army_forge_list.py`) and loads them in the referee, so a unit the simulator
   cannot play is named here and not in the middle of a game. Aircraft, Spawn and Split are
   refused for now.
3. **Table.** "Put the Battle Sim table into Tabletop Simulator" writes a save named
   "Battle Sim Table" into Tabletop Simulator's Saves folder (`scripts/make_tts_save.py`;
   it replaces only its own earlier copy). Loaded there, the script inside lays out the
   table by itself: a dark floor, the 72" x 48" battlefield, a flat coloured tile with its
   name and effects for every piece of terrain of `tts/table.txt`, the objectives' numbers,
   and the places for the waiting armies, the dice and the casualties. The tiles are flat so
   that models can stand in terrain. "Copy the table script" is for a table of your own:
   pasted as its Global script, the terrain is drawn there as lines.
4. **Play.** Starts the game and shows whether the table is connected and what happens.

In Tabletop Simulator both armies are imported with Tombola's OPR AF to TTS importer and
can wait anywhere, such as on the trays beside the mat. The script tells whose army an
imported army is by the unit names of the two lists (by its side of the table only when
both lists are the same), and matches units by name and number of models. A Hero and the
unit it joined count as one unit under either name, and a unit with a name of its own
("Jimmy (Grunt Leader)") is known by the name in brackets. It says in chat which units it
could not find and which have another number of models than the list. The play area is
turned so that your deployment zone is on the side where your army waits, and its height
is taken from where the models stand.

Each game gets a folder of its own in `Documents/Battle Sim games`: the army files, the
table, and the save the table's Save button makes. It also holds `game_story.txt`, what
happened in words, and `game_log.txt`, every message of the referee and every answer with
the time, which is what to send with a bug report. The folder is outside the program's, so
a new download of the program keeps the games. The table itself is `tts/table.txt`.

Without the window the same is done by hand:
`python scripts/army_forge_list.py <link a> <link b> --game <folder>` writes the army
files, and
`python scripts/tts_bridge.py build/army_referee units.txt armies.txt --human a --dice outside --table tts/table.txt`
runs the game.

On a table of your own, the numbers at the top of the script place the 72" x 48" play area on the table:
`CENTER` (its middle), `SURFACE` (its height), `DICE_AT` (where dice land) and `GRAVEYARD`
(where removed models wait).

## Playing

What shows what is going on: a card at the top of the screen (who acts, against whom, what
the dice are for and which weapon or rule they belong to, the outcome), a number over every
Tough unit with the wounds it has left, arrows for moves and attacks, a ring around the unit that
is activated and around its target, a red flash on a unit that was just hurt, and a line
across the screen when a round starts or an objective changes hands.

The panel in the lower right shows the round, who holds the objectives, what the script is
waiting for and the last lines of the log.

A card at the top of the screen says what is going on: whose unit acts, what it does and to
whom, who rolls which dice and for what, and how it ended. On the table an arrow shows each
move of the acting unit (blue for yours, orange for the AI's), a yellow arrow a shot and a
red one a melee attack, and the two units light up.

- **Choosing a unit or a spot:** ping it (Tab by default) with the pointer on a model or
  on the table.
- **An activation:** ping your unit, press Hold, Advance, Rush or Charge, ping the spot or
  the enemy unit, then press Move here or Apply. A line shows the move or charge first.
- **Shooting:** ping the target (a second ping splits fire), then Apply, or No shooting.
- **More choices.** Get in moves into a transport, Cast and pick first does spells, Buffs, Marks and the like before the move, and with Hold a
  unit that has a free move can ping a spot first. Yes and No answer questions such as Ambush or
  striking back. Pinging a unit or a spot answers the others, and the button next to Apply says no
  ("Wait", "Nobody else", ...).
- **Explain** prints the last actions with their dice. **Undo** takes back the last
  activation. **Save** writes `battle_sim_game.save` next to where the bridge was started;
  add `--resume battle_sim_game.save` to the bridge's command to carry on.

Lines on the table: the play area in white, deployment zones in blue and red, terrain by
its worst effect (grey blocks sight, green cover, yellow difficult, red dangerous; thick
lines block sight), objectives as circles in the colour of who holds them.

## Testing without the game

`ctest -R play_tts` reads a list in Army Forge's format, sets a game up and walks the
window through its pages. `ctest -R tts_bridge` plays a game through the bridge by web requests. `ctest -R tts_table`
runs the table script itself under `tests/tts_mock.lua`, which stands in for the game's
scripting API and for a player, against the real referee (needs `lua` and `curl`). None of them
proves how it looks or feels in the game: that takes a run in Tabletop Simulator.

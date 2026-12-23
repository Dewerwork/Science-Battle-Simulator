# Playing against the AI in Tabletop Simulator

Three parts run on the same computer:

1. `army_referee` knows the rules and plays the AI's army ([REFEREE.md](REFEREE.md)).
2. `scripts/tts_bridge.py` runs the referee and offers what it says to the table, on this
   computer only (`http://127.0.0.1:39500`).
3. `tts/battle_sim_table.lua` is the table's Global script. It moves the models, rolls the
   dice, shows what is happening and sends back what the player chose.

This is the first playable cut. The launcher window that starts parts 1 and 2 from the
app, and reading armies from an Army Forge link, are still to come; until then the bridge
is started by hand with the units and armies files `army_battles` takes.

## Setting up

1. Start the bridge:
   `python scripts/tts_bridge.py build/army_referee units.txt armies.txt --human a --dice outside --table table.txt`
2. In Tabletop Simulator open the table, then Modding > Scripting > Global, paste
   `tts/battle_sim_table.lua` over what is there and press Save & Play.
3. Import both armies with Tombola's OPR AF to TTS importer. Put your army on your side of
   the middle of the table (the low-z half) and the AI's on the other. The script matches
   the importer's units to the referee's by side, name and number of models, and says in
   chat which it could not find.

The numbers at the top of the script place the 72" x 48" play area on the table:
`CENTER` (its middle), `SURFACE` (its height), `DICE_AT` (where dice land) and `GRAVEYARD`
(where removed models wait).

## Playing

The panel in the lower right shows the round, who holds the objectives, what the script is
waiting for and the last lines of the log.

- **Choosing a unit or a spot:** ping it (Tab by default) with the pointer on a model or
  on the table.
- **An activation:** ping your unit, press Hold, Advance, Rush or Charge, ping the spot or
  the enemy unit, then press Move here or Apply. A line shows the move or charge first.
- **Shooting:** ping the target (a second ping splits fire), then Apply, or No shooting.
- **Explain** prints the last actions with their dice. **Undo** takes back the last
  activation. **Save** writes `battle_sim_game.save` next to where the bridge was started;
  add `--resume battle_sim_game.save` to the bridge's command to carry on.

Lines on the table: the play area in white, deployment zones in blue and red, terrain by
its worst effect (grey blocks sight, green cover, yellow difficult, red dangerous; thick
lines block sight), objectives as circles in the colour of who holds them.

## Testing without the game

`ctest -R tts_bridge` plays a game through the bridge by web requests. `ctest -R tts_table`
runs the table script itself under `tests/tts_mock.lua`, which stands in for the game's
scripting API and for a player, against the real referee (needs `lua` and `curl`). Neither
proves how it looks or feels in the game: that takes a run in Tabletop Simulator.

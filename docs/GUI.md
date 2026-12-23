# Simulator GUI

A desktop app that drives every simulator program and script from forms, so
nothing has to be typed in a terminal.

## Starting it

- **Windows:** double-click `run_gui.bat` (or `run_gui.pyw`) in the repository folder.
- **Any system:** `python -m gui` from the repository folder.

It needs Python 3.8+ with tkinter. The python.org installer for Windows includes
it; on Linux install `python3-tk`. No other packages are needed for the GUI
itself (some scripts it runs need `pdfplumber`, `openpyxl`, `pandas`, or
`duckdb`, as before).

## Using it

The left side lists every tool, grouped in workflow order:

1. **Build & test** - CMake configure, build, and the CTest suite.
2. **Unit data** - Army Forge import, PDF parsing, `opr_pipeline`, merging,
   reduction, base-unit extraction and validation.
3. **Simulate** - `battle_sim`, `batch_sim`, the four `chunk_sim` steps (plan, run,
   status, merge), single-match debug, game export, scripted matchup tests and the
   benchmark.
4. **Analyze results** - every `analyze_results` command, the combat `.bin`
   viewer and the SQL query tool.
5. **Rules maintenance** - missing-rule report, rule matching, review matrix.

Pick a tool, fill in the form (fields marked * are required) and press **Run**.
Output streams into the panel below the form. Long runs keep going if you switch
to another tool; a dot next to its name shows it is still running, and **Stop**
ends it. **Tool help** shows the program's own `-h` text, and the line above the
Run button is the exact command, which **Copy** puts on the clipboard.
**Extra arguments** passes anything a form doesn't cover.

Relative paths are relative to the repository folder. Compiled programs are
found in the build folder, including Visual Studio's `build\Release`.
**File > Settings** changes the repository folder, build folder and Python
interpreter. Settings and the last values of every form are saved in
`~/.battle_sim_gui.json`.

## Playing in Tabletop Simulator

**Play in Tabletop Simulator…** on the Home page (also in the File menu) opens a window of
its own that sets up a game against the AI step by step: [TTS_TABLE.md](TTS_TABLE.md).

## For developers

Forms are declared in `gui/tools.py`; adding a tool means adding a `Tool` entry
with its `Field`s. `tests/test_gui_tools.py` (ctest `gui_tools`) checks that every
flag a form can emit exists in the matching program, so forms fail the tests if
a program's options change.

To make the older scripts usable from forms, `merge_all_factions.py`,
`validate_merged_loadouts.py`, `find_missing_rules.py`, `match_special_rules.py`
and `generate_rules_matrix.py` now take their paths as command line options.
Their previous hardcoded paths remain the defaults (the `/home/user/...` ones
became repository-relative).

"Find missing rules" (`find_missing_rules.py`) no longer compares against
`docs/special_rules_review_matrix.xlsx`, which dates from January 2026 and does
not know the v3.6.1 rule names. It now asks the simulator itself: every rule in
the units file (.txt or .json) is put on a one-rule probe unit and parsed by
`batch_sim --check-rules`, so a rule is reported only if the simulator would
actually reject it. The report also lists the units the simulator excludes on
purpose (Aircraft, Spawn, Split). Build the simulator before running it.

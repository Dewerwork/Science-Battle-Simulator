"""Declarative descriptions of every simulator tool the GUI can drive.

Each Tool is a form: a list of Fields, plus the program to run. `build_argv`
turns the values typed into a form into a command line. Nothing here imports
tkinter, so the command building can be tested headless.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

# Field kinds
TEXT = "text"          # free text
INT = "int"            # whole number
FLOAT = "float"        # decimal number
FILE = "file"          # existing file (open dialog)
SAVE = "save"          # file to write (save dialog)
DIR = "dir"            # directory
FLAG = "flag"          # checkbox: emits `flag` when ticked
CHOICE = "choice"      # dropdown: emits `flag value` (or just value if positional)
MODE = "mode"          # dropdown whose options map to fixed argument lists
LIST = "list"          # several values, one per line (repeatable flag or positionals)

# Program kinds
EXE = "exe"            # compiled C++ executable from the CMake build
SCRIPT = "script"      # Python script in the repository
COMMAND = "command"    # an external program on PATH (cmake, ctest)
MODULE = "module"      # `python -m <name>` run from a directory in the repo


ARMY_SIZES = {"2,000 points": [], "4,000 points": ["-p", "4000"], "2,000 and 4,000 points": ["-p", "2000,4000"]}


@dataclass
class Field:
    name: str
    label: str
    kind: str = TEXT
    flag: Optional[str] = None      # None => positional argument
    required: bool = False
    default: object = ""
    help: str = ""
    choices: Sequence[str] = ()
    # MODE only: option label -> argv fragment
    modes: Dict[str, List[str]] = field(default_factory=dict)
    filetypes: Sequence[Tuple[str, str]] = ()
    # Only emit this field when another field has one of these values,
    # e.g. {"mode": ["Single matchup"]}; ["*"] means "is not blank".
    when: Dict[str, Sequence[str]] = field(default_factory=dict)
    # Emit a single argument built from the value, e.g. "-DCMAKE_BUILD_TYPE={}"
    template: Optional[str] = None


@dataclass
class Tool:
    id: str
    category: str
    title: str
    program: str                    # exe name, script path or command
    kind: str = EXE
    description: str = ""
    prefix: List[str] = field(default_factory=list)   # fixed leading args (subcommand)
    fields: List[Field] = field(default_factory=list)
    cwd: Optional[str] = None       # repo-relative working dir (MODULE tools)
    gui: bool = False               # launches its own window, no output to stream


class FormError(ValueError):
    """Raised when a form is missing a required value or has a bad number."""


def _is_active(f: Field, values: Dict[str, object]) -> bool:
    for other, allowed in f.when.items():
        val = str(values.get(other, "") or "").strip()
        if list(allowed) == ["*"]:
            if not val:
                return False
        elif val not in allowed:
            return False
    return True


def build_args(tool: Tool, values: Dict[str, object]) -> List[str]:
    """Return the argument list (without the program) for a filled-in form."""
    args: List[str] = list(tool.prefix)
    positionals: List[str] = []
    options: List[str] = []

    for f in tool.fields:
        if not _is_active(f, values):
            continue
        raw = values.get(f.name, f.default)

        if f.kind == FLAG:
            if raw in (True, 1, "1", "true", "True"):
                options.append(f.flag or "")
            continue

        if f.kind == MODE:
            key = str(raw) if raw else (next(iter(f.modes)) if f.modes else "")
            if key not in f.modes:
                raise FormError(f"{f.label}: unknown option '{key}'")
            options.extend(f.modes[key])
            continue

        if f.kind == LIST:
            items = raw if isinstance(raw, (list, tuple)) else str(raw or "").splitlines()
            items = [s.strip() for s in items if str(s).strip()]
            if f.required and not items:
                raise FormError(f"{f.label} is required")
            for item in items:
                if f.flag:
                    options.extend([f.flag, item])
                else:
                    positionals.append(item)
            continue

        text = "" if raw is None else str(raw).strip()
        if not text:
            if f.required:
                raise FormError(f"{f.label} is required")
            continue
        if f.kind == INT:
            try:
                int(text)
            except ValueError:
                raise FormError(f"{f.label} must be a whole number") from None
        elif f.kind == FLOAT:
            try:
                float(text)
            except ValueError:
                raise FormError(f"{f.label} must be a number") from None

        if f.template:
            options.append(f.template.format(text))
        elif f.flag:
            options.extend([f.flag, text])
        else:
            positionals.append(text)

    extra = str(values.get("__extra__", "") or "").strip()
    extra_args = shlex.split(extra, posix=True) if extra else []
    return args + positionals + options + extra_args


def format_command(argv: Sequence[str]) -> str:
    """Render an argv list the way a user would type it in a shell."""
    out = []
    for a in argv:
        if a == "" or any(c in a for c in ' \t"\'&|<>;()$`'):
            out.append('"' + a.replace('"', '\\"') + '"')
        else:
            out.append(a)
    return " ".join(out)


# ---------------------------------------------------------------------------
# Shared field helpers
# ---------------------------------------------------------------------------

TXT = [("Text files", "*.txt"), ("All files", "*.*")]
JSON = [("JSON files", "*.json"), ("All files", "*.*")]
TXT_JSON = [("Units files", "*.txt *.json"), ("All files", "*.*")]
BIN = [("Result files", "*.bin"), ("All files", "*.*")]
TSV = [("TSV files", "*.tsv"), ("All files", "*.*")]
CSV = [("CSV files", "*.csv"), ("All files", "*.*")]
XLSX = [("Excel files", "*.xlsx"), ("All files", "*.*")]
PDF = [("PDF files", "*.pdf"), ("All files", "*.*")]
MANIFEST = [("Manifest", "*.txt"), ("All files", "*.*")]

SHOWCASE = ["", "biggest_upset", "closest_win", "highest_elo", "most_dramatic"]


def units_file(name="units", label="Units file", flag=None, required=True):
    return Field(name, label, FILE, flag, required, filetypes=TXT_JSON,
                 help="Unit loadouts in simulator text format (two lines per unit)")


def results_file(name="results", label="Results file (.bin)", required=True):
    return Field(name, label, FILE, None, required, filetypes=BIN,
                 help="Output of batch_sim or chunk_sim merge")


def threads():
    return Field("threads", "Threads", INT, "-t", help="Blank = use every core")


# ---------------------------------------------------------------------------
# Tool catalogue
# ---------------------------------------------------------------------------

BUILD = "1. Build & test"
DATA = "2. Unit data"
SIM = "3. Simulate"
ANALYZE = "4. Analyze results"
RULES = "5. Rules maintenance"


def _analyze(cmd: str, title: str, desc: str, fields: List[Field]) -> Tool:
    return Tool(f"analyze_{cmd}", ANALYZE, title, "analyze_results", EXE, desc,
                prefix=[cmd], fields=fields)


TOOLS: List[Tool] = [
    # ---------------------------------------------------------------- build
    Tool("cmake_configure", BUILD, "Configure build (CMake)", "cmake", COMMAND,
         "Generate the build directory. Run once, or again after adding source files.",
         prefix=["-S", "."],
         fields=[
             Field("build_dir", "Build directory", DIR, "-B", True, "build"),
             Field("build_type", "Build type", CHOICE, default="Release",
                   choices=["Release", "RelWithDebInfo", "Debug"],
                   template="-DCMAKE_BUILD_TYPE={}",
                   help="Ignored by Visual Studio (pick it when building instead)"),
             Field("generator", "Generator", CHOICE, "-G", default="",
                   choices=["", "Ninja", "Visual Studio 17 2022", "MinGW Makefiles",
                            "Unix Makefiles"],
                   help="Blank = CMake's default for this computer"),
             Field("testing", "Build tests", FLAG, "-DBUILD_TESTING=ON", default=True),
         ]),
    Tool("cmake_build", BUILD, "Build simulator (CMake)", "cmake", COMMAND,
         "Compile every executable. Build all targets: some tests need batch_sim and chunk_sim.",
         prefix=["--build"],
         fields=[
             Field("build_dir", "Build directory", DIR, None, True, "build"),
             Field("config", "Configuration", CHOICE, "--config", default="Release",
                   choices=["Release", "RelWithDebInfo", "Debug"]),
             Field("jobs", "Parallel jobs", INT, "-j", default="8"),
             Field("target", "Single target", CHOICE, "--target", default="",
                   choices=["", "battle_sim", "batch_sim", "chunk_sim", "analyze_results",
                            "export_game", "opr_pipeline", "reduce_loadouts", "screen_sim",
                            "batch_test",
                            "benchmark_sim"],
                   help="Blank builds everything"),
         ]),
    Tool("ctest", BUILD, "Run test suite (CTest)", "ctest", COMMAND,
         "Run the registered tests and show which pass.",
         fields=[
             Field("build_dir", "Build directory", DIR, "--test-dir", True, "build"),
             Field("config", "Configuration", CHOICE, "-C", default="Release",
                   choices=["Release", "RelWithDebInfo", "Debug"]),
             Field("regex", "Only tests matching", TEXT, "-R", help="e.g. army_forge or p1"),
             Field("verbose", "Show test output on failure", FLAG, "--output-on-failure",
                   default=True),
         ]),

    # ---------------------------------------------------------------- data
    Tool("army_forge", DATA, "Import from Army Forge", "scripts/import_army_forge.py", SCRIPT,
         "Download official army books from Army Forge and write *_units.json files "
         "for opr_pipeline. Use 'List books' to see the names.",
         fields=[
             Field("mode", "What to import", MODE, modes={
                 "Chosen books": [], "Every official book": ["--all"],
                 "List books only": ["--list"]}, default="Chosen books"),
             Field("books", "Books (one per line)", LIST, None,
                   help="Army book names or uids, e.g. Blessed Sisters",
                   when={"mode": ["Chosen books"]}),
             Field("from_file", "Saved book JSON files", LIST, "--from-file",
                   help="Convert saved Army Forge JSON instead of downloading",
                   when={"mode": ["Chosen books"]}),
             Field("save_raw", "Also save raw JSON to", DIR, "--save-raw"),
             Field("out", "Output directory", DIR, "-o", default="army_data"),
         ]),
    Tool("parse_pdf", DATA, "Parse army book PDFs", "scripts/parse_pdf_loadouts.py", SCRIPT,
         "Older route: read faction PDFs and write *_units.json, base loadouts and CSV.",
         fields=[
             Field("pdf", "PDF file or folder", FILE, None, True, filetypes=PDF),
             Field("out", "Output directory", DIR, "-o"),
             Field("debug", "Debug output", FLAG, "-d"),
         ]),
    Tool("opr_pipeline", DATA, "Expand loadouts (opr_pipeline)", "opr_pipeline", EXE,
         "Expand every upgrade combination in *_units.json into simulator loadouts. "
         "Saves progress after each faction, so a stopped run picks up where it left off.",
         fields=[
             Field("input", "Units JSON file or folder", FILE, None, True, filetypes=JSON,
                   help="A *_units.json file, or a folder of them (use the folder button)"),
             Field("out", "Output directory", DIR, "-o", default="pipeline_output"),
             Field("mode", "Mode", MODE, modes={
                 "Raw loadouts (each combo gets a UID)": ["-r"],
                 "Grouped (stage 1/2 reduction)": ["-g"]}),
             Field("limit", "Max loadouts per unit", INT, "-l", help="0 or blank = no limit"),
             Field("workers", "Workers per unit", INT, "-w", help="Default 32"),
             Field("tasks", "Tasks per unit", INT, "-t", help="Default 256"),
             Field("fresh", "Start over (ignore saved progress)", FLAG, "--fresh",
                   help="Progress is saved after each faction; re-running skips finished ones"),
             Field("quiet", "Quiet", FLAG, "-q"),
         ]),
    Tool("army_data", DATA, "Rebuild army builder data", "scripts/build_army_data.py", SCRIPT,
         "Makes the unit data the army builder page uses (web/army-builder/data): duels of "
         "every loadout against six kinds of enemy, then full games between legal armies. "
         "About 25 minutes for all 48 books on 4 cores. Needs numpy and Node.js.",
         fields=[
             Field("input", "Reduced loadouts (.json)", FILE, None, True,
                   filetypes=[("Loadouts", "*.json"), ("All files", "*.*")],
                   help="What 'Reduce identical loadouts' wrote"),
             Field("out", "Data folder", DIR, "-o", help="Blank: web/army-builder/data"),
             Field("work", "Folder for in-between files", DIR, "--work", default="army_data_work"),
             Field("bin", "Build folder", DIR, "--bin",
                   help="Blank: found by itself in build, or in the repository"),
             Field("armies", "Random armies per faction and size", INT, "--armies",
                   help="Default 4000"),
             Field("resume", "Reuse finished duels and games (same input only)", FLAG, "--resume"),
         ]),
    Tool("merge_factions", DATA, "Merge all factions", "scripts/merge_all_factions.py", SCRIPT,
         "Combine every *.final.merged.txt in the pipeline output into "
         "all_factions_merged.json, tagging units with faction IDs.",
         fields=[Field("dir", "Pipeline output directory", DIR, None, True, "pipeline_output")]),
    Tool("reduce_loadouts", DATA, "Reduce identical loadouts", "reduce_loadouts", EXE,
         "Merge loadouts the simulator plays identically. Give it all_factions_merged.json, "
         "or the pipeline output folder to skip 'Merge all factions'. Same output as the "
         "Python reducer, in minutes and a few GB of RAM. Also writes <output>.members.tsv.",
         fields=[
             Field("input", "Loadouts (.json, .txt or pipeline folder)", FILE, None, True,
                   filetypes=[("Loadouts", "*.json *.txt"), ("All files", "*.*")],
                   help="Use the folder button for an opr_pipeline output folder"),
             Field("out", "Output file", SAVE, "-o",
                   help="Default: <input>.reduced.json (all_factions_merged.reduced.json "
                        "inside a pipeline folder), .reduced.txt for a .txt input"),
             Field("merge", "Merge", MODE, modes={
                 "Same unit only": [], "Across units in a faction": ["--merge-units"],
                 "Across units and factions": ["--merge-identical"]},
                 default="Same unit only"),
             Field("no_members", "Don't write the member list", FLAG, "--no-members"),
         ]),
    Tool("reduce_bucket", DATA, "Reduce identical loadouts (Python, slow)",
         "docs/reduce_loadouts_by_bucket.py",
         SCRIPT, "Python reference for 'Reduce identical loadouts'. Loads everything into "
         "memory: the full loadout set needs 35+ GB of RAM.",
         fields=[
             Field("input", "Loadout file (.json or .txt)", FILE, None, True,
                   filetypes=[("Loadouts", "*.json *.txt"), ("All files", "*.*")]),
             Field("out", "Output file", SAVE, "-o",
                   help="Default: <input>.reduced.json for all_factions_merged.json, else .reduced.txt"),
             Field("merge", "Merge", MODE, modes={
                 "Same unit only": [], "Across units in a faction": ["--merge-units"],
                 "Across units and factions": ["--merge-identical"]},
                 default="Same unit only"),
         ]),
    Tool("reduce_rules", DATA, "Reduce by rule buckets",
         "docs/reduce_loadouts_by_special_rules_buckets.py", SCRIPT,
         "Merge loadouts whose rules the simulator plays identically (names grouped in "
         "special_rules_buckets.xlsx). Aggressive also merges similar rules: approximate.",
         fields=[
             Field("input", "Loadout file (.json or .txt)", FILE, None, True,
                   filetypes=[("Loadouts", "*.json *.txt"), ("All files", "*.*")]),
             Field("out", "Output file", SAVE, "-o",
                   help="Default: <input>.bucket_reduced.json for a .json input, else .txt"),
             Field("buckets", "Buckets spreadsheet", FILE, "-b", filetypes=XLSX,
                   help="Default: docs/special_rules_buckets.xlsx"),
             Field("show", "Show sample mappings", FLAG, "-m"),
             Field("aggr", "Aggressive grouping", FLAG, "-a"),
         ]),
    Tool("rule_buckets", DATA, "Rebuild rule buckets spreadsheet",
         "scripts/build_special_rules_buckets.py", SCRIPT,
         "Rebuild docs/special_rules_buckets.xlsx by running every rule name through the "
         "unit parser. Needs the rule_signatures program built.",
         fields=[
             Field("army", "Army Forge books folder", DIR, "--army-data", default="army_data"),
             Field("texts", "Rule texts JSON (optional)", FILE, "--texts", filetypes=JSON),
             Field("out", "Output spreadsheet", SAVE, "-o", filetypes=XLSX,
                   help="Default: docs/special_rules_buckets.xlsx"),
         ]),
    Tool("bucket_json", DATA, "Bucket file to JSON", "scripts/bucket_reduced_to_json.py",
         SCRIPT, "Convert a .bucket_reduced.txt file to a structured JSON (one object per unit) "
         "for reading. The simulator and reducers cannot read it. Default output: "
         "<input>.structured.json.",
         fields=[
             Field("input", "Bucket reduced file", FILE, None, True, filetypes=TXT),
             Field("out", "Output JSON", SAVE, "-o", filetypes=JSON),
         ]),
    Tool("extract_base", DATA, "Extract base units", "scripts/extract_base_units.py", SCRIPT,
         "Write the default (no upgrade) loadout of every unit to one file. Save as .json "
         "to keep faction names in batch_sim and analyze_results output.",
         fields=[
             Field("src", "Input is", MODE, modes={"A folder": [], "A file or pattern": []},
                   default="A folder"),
             Field("dir", "Folder of *_units.json", DIR, "--input-dir",
                   when={"src": ["A folder"]}, default="army_data"),
             Field("input", "File or glob pattern", FILE, "--input", filetypes=JSON,
                   when={"src": ["A file or pattern"]}),
             Field("out", "Output file", SAVE, "-o", True, "default_loadouts.json",
                   filetypes=[JSON[0], TXT[0], ("All files", "*.*")]),
         ]),
    Tool("validate_merged", DATA, "Validate reduced loadouts",
         "scripts/validate_merged_loadouts.py", SCRIPT,
         "Compare a reduced loadout file against its merged source and write an Excel report.",
         fields=[
             Field("source", "Merged source file", FILE, "--source", True,
                   filetypes=[("Loadouts", "*.json *.txt"), ("All files", "*.*")]),
             Field("reduced", "Reduced file", FILE, "--reduced", True, filetypes=TXT),
             Field("out", "Report (.xlsx)", SAVE, "-o", True, "validation_report.xlsx",
                   filetypes=XLSX),
         ]),

    # ---------------------------------------------------------------- simulate
    Tool("battle_sim", SIM, "Quick matchup (battle_sim)", "battle_sim", EXE,
         "Play one matchup many times, every unit against every other, or a built-in demo.",
         fields=[
             Field("mode", "Run", MODE, modes={
                 "Single matchup": [], "All matchups in file": ["-A"], "Demo": ["-d"]},
                 default="Single matchup"),
             Field("units", "Units file", FILE, "-f", filetypes=TXT,
                   when={"mode": ["Single matchup", "All matchups in file"]}),
             Field("a", "Unit A name", TEXT, "-a", when={"mode": ["Single matchup"]}),
             Field("b", "Unit B name", TEXT, "-b", when={"mode": ["Single matchup"]}),
             Field("n", "Games", INT, "-n", default="10000"),
             Field("verbose", "Verbose", FLAG, "-v"),
         ]),
    Tool("batch_sim", SIM, "Full batch run (batch_sim)", "batch_sim", EXE,
         "Every unit against every unit, with checkpoints so long runs can resume.",
         fields=[
             units_file(),
             Field("out", "Results file", SAVE, "-o", default="results.bin", filetypes=BIN),
             Field("format", "Result format", MODE, modes={
                 "Compact (win/loss, 8 B/result)": [],
                 "Compact extended (game stats, 16 B)": ["-E"],
                 "Extended (full stats, 24 B)": ["-e"],
                 "Aggregated (per unit, 128 B/unit)": ["-A"]}),
             Field("matches", "Matches per matchup", INT, "-n",
                   help="Blank = 1. More matches average out dice luck; time and file "
                        "size grow by the same factor. Try 100 for default loadouts"),
             Field("checkpoint", "Checkpoint file", SAVE, "-c", default="checkpoint.bin",
                   filetypes=BIN),
             Field("batch", "Batch size", INT, "-b", help="Default 10000"),
             Field("interval", "Checkpoint interval", INT, "-i", help="Default 1000000"),
             threads(),
             Field("resume", "Resume from checkpoint", FLAG, "-r"),
             Field("quiet", "Quiet", FLAG, "-q"),
         ]),
    Tool("build_armies", SIM, "Build and test armies", "scripts/build_armies.py", SCRIPT,
         "Turns the finalists and the screening panel into legal army lists for every faction, "
         "improves them by playing full games, then plays the best lists against each other. "
         "Reports winning, damaging and surviving per list and per unit.",
         fields=[
             Field("builds", "Finalists and panel tables", LIST, None, True,
                   help="One .tsv file per line: <prefix>.finalists.tsv from the screening "
                        "round, and a panel table if you have one"),
             Field("out", "Results prefix", TEXT, "-o", default="armies",
                   help="Writes <prefix>.txt (the lists), _lists.csv, _units.csv, "
                        "_matchups.csv, _coverage.csv (every unit and its best list) and "
                        "_replay.txt (one game told move by move)"),
             Field("points", "Points per army", MODE, modes=ARMY_SIZES,
                   help="With both, each size gets its own files: <prefix>_2000... and <prefix>_4000..."),
             Field("faction", "Only this faction", TEXT, "-f", help="Blank: all factions"),
             Field("every_unit", "A list for every unit", FLAG, "--every-unit",
                   help="Also finds the best list with each unit of a faction, so every unit "
                        "that fits is tested. Takes hours for all factions"),
             Field("rounds", "Rounds of improving the lists", INT, "--rounds",
                   help="Default 4. More rounds find better lists; 12 for a long run"),
             Field("foes", "Opponents per list and round", INT, "--foes",
                   help="Default 30; 100 for a long run"),
             Field("games", "Final: games per pair of lists", INT, "-n", help="Default 20"),
             Field("seed", "Seed", INT, "--seed", help="Default 1"),
             Field("fresh", "Start over", FLAG, "--fresh",
                   help="A stopped run otherwise goes on after its last finished round"),
             threads(),
             Field("bin", "Build folder", DIR, "--bin",
                   help="Blank: found by itself in build, or in the repository"),
         ]),
    Tool("survey_armies", SIM, "Survey army lists", "scripts/survey_armies.py", SCRIPT,
         "Builds many legal army lists around every loadout and lets all of them play equally "
         "often. No list is dropped or changed. Every list is played in four styles "
         "(winning, damaging, surviving, balanced) against the same opponents, so styles, "
         "units and loadouts can be compared. A stopped run goes on when you start it again.",
         fields=[
             Field("builds", "Finalists and panel tables", LIST, None, True,
                   help="One .tsv file per line, as for 'Build and test armies'"),
             Field("out", "Results prefix", TEXT, "-o", default="survey",
                   help="Writes <prefix>_factions.csv, _units.csv, _loadouts.csv, _lists.csv, "
                        "_lists.txt and _progress.pkl"),
             Field("points", "Points per army", MODE, modes=ARMY_SIZES,
                   help="With both, each size gets its own files: <prefix>_2000... and <prefix>_4000..."),
             Field("faction", "Only this faction", TEXT, "-f", help="Blank: all factions"),
             Field("lists", "Lists per loadout", INT, "--lists", help="Default 9"),
             Field("opponents", "Opponents per list", INT, "--opponents",
                   help="Default 30, each met once per play style. A finished run goes on when "
                        "you start it again with a higher number"),
             Field("fresh", "Start over", FLAG, "--fresh"),
             Field("seed", "Seed", INT, "--seed", help="Default 1"),
             threads(),
             Field("bin", "Build folder", DIR, "--bin",
                   help="Blank: found by itself in build, or in the repository"),
         ]),
    Tool("search_armies", SIM, "Search the strongest army list", "scripts/search_armies.py", SCRIPT,
         "Looks for the strongest army list, round by round: it learns from all games so far what "
         "wins, tries new lists like that, and learns again. You choose what strongest means: who "
         "the lists play, and what to aim for. Every choice is a search of its own. Part of every round explores other kinds of lists, so that it doesn't "
         "get stuck on the first good one. Run it again with the same results prefix to add "
         "more rounds to what was already played.",
         fields=[
             Field("builds", "Finalists and panel tables", LIST, None, True,
                   help="One .tsv file per line, as for 'Build and test armies'"),
             Field("against", "Opponents", MODE, modes={
                 "The top lists": [], "The best list of every faction": ["--against", "factions"],
                 "Random legal lists": ["--against", "random"]},
                   help="The top lists: the mix of the best lists that is hardest to beat. Every "
                        "faction: the best list found so far of each, all equally often. Random: "
                        "others every fourth round"),
             Field("aim", "Aim for", MODE, modes={
                 "Highest win rate": [], "Highest win rate, with a minimum in every match-up": ["--aim", "minimum"],
                 "Biggest win (objectives, then points destroyed)": ["--aim", "margin"]},
                   help="Biggest win: the lead in objectives held. Points destroyed decide only the "
                        "games where both sides hold as many"),
             Field("minimum", "Minimum win rate (%)", INT, "--minimum", default="50",
                   when={"aim": ["Highest win rate, with a minimum in every match-up"]},
                   help="A list below it against any faction ranks "
                        "behind all lists that reach it. You can change it between runs"),
             Field("all_builds", "All legal loadouts", FILE, "--all-builds", filetypes=TXT_JSON,
                   help="all_factions_merged.reduced.json from 'Reduce identical loadouts'. With it, "
                        "units may use any legal loadout and the tables above are only where the "
                        "search starts. Blank: only the loadouts in the tables"),
             Field("rivals", "Lists to beat", LIST, "--rivals",
                   help="Optional, one file per line: top lists of other searches "
                        "(<prefix>_top_lists.txt) or your own. New lists must beat them too. With other "
                        "opponents than the top lists: strong lists to start from, for example "
                        "those of a search you already have"),
             Field("out", "Results prefix", TEXT, "-o", default="search",
                   help="The same prefix, opponents and aim go on with that search. Other choices than "
                        "the first ones are added to the prefix, as in search_random_wins. Writes <prefix>_lists.txt (the "
                        "best lists), _lists.csv, _top_lists.txt (the lists to beat), _matchups.csv, _shape.csv (what strong lists "
                        "have in common), _rounds.csv and _progress.pkl"),
             Field("rounds", "Rounds to play now", INT, "--rounds",
                   help="Default 10, added to the rounds already played. A stopped run keeps its "
                        "finished rounds. 0: only the final check"),
             Field("points", "Points per army", MODE, modes=ARMY_SIZES,
                   help="With both, each size gets its own files: <prefix>_2000... and <prefix>_4000..."),
             Field("faction", "Only this faction", TEXT, "-f",
                   help="New lists only for this faction, against all others. You can change this "
                        "between runs of the same search. Blank: all factions"),
             Field("even", "Same effort for every faction", FLAG, "--even",
                   help="Otherwise strong factions get more of the new lists. Tick it to find the "
                        "best list of every faction; you can change it between runs"),
             Field("lists", "New lists per round", INT, "--lists",
                   help="Default 1200. More lists make a round better and longer"),
             Field("fresh", "Start over", FLAG, "--fresh",
                   help="Throws away the rounds already played under this prefix"),
             Field("seed", "Seed", INT, "--seed",
                   help="Default 1. Another seed (with another prefix) is an independent search. "
                        "Give its _top_lists.txt to this one under 'Lists to beat'"),
             threads(),
             Field("bin", "Build folder", DIR, "--bin",
                   help="Blank: found by itself in build, or in the repository"),
         ]),
    Tool("army_games", SIM, "Full games between army lists", "scripts/army_games.py", SCRIPT,
         "Whole armies by the full rules: terrain, 3 to 5 objectives, transports, spells and "
         "an AI for each side. Every list plays every other. Lists are text files from "
         "'Build and test armies' or the army builder page. Reports winning, damaging and "
         "surviving per list and per unit, and every pairing.",
         fields=[
             Field("lists", "Army list files", LIST, None, True,
                   help="One file per line; a file may hold several lists"),
             Field("out", "Results prefix", TEXT, "-o", default="army_games",
                   help="Writes <prefix>_lists.csv, _units.csv, _matchups.csv and _replay.txt"),
             Field("games", "Games per pair of lists", INT, "-n", help="Default 200"),
             Field("seed", "Dice seed", INT, "--seed", help="Default 1"),
             threads(),
             Field("bin", "Build folder", DIR, "--bin",
                   help="Blank: found by itself in build, or in the repository"),
         ]),
    Tool("validate_list", SIM, "Validate an army list", "scripts/validate_list.py", SCRIPT,
         "Checks with up to millions of games whether a list is really as good as it looks. It "
         "plays the best list so far, and both play the same field of strong lists. Run it again "
         "with the same results prefix to add games.",
         fields=[
             Field("lists", "File with the list to test", LIST, None, True,
                   help="Its first list is tested, unless you give a name. <prefix>_lists.txt of "
                        "'Search the strongest army list' starts with the best one"),
             Field("name", "Name of the list", TEXT, "--name",
                   help="Or a part of it. Blank: the first list of the file"),
             Field("against", "Files with opponents", LIST, "--against",
                   help="One file per line, the best list so far first. Blank: the other lists of "
                        "the file above"),
             Field("out", "Results prefix", TEXT, "-o", default="validation",
                   help="Writes <prefix>_matchups.csv and _progress.json"),
             Field("games", "Games to play now", INT, "-n",
                   help="Default 200000, in all, added to those already played. A stopped run keeps its "
                        "games. 0: only the report"),
             Field("fresh", "Start over", FLAG, "--fresh",
                   help="Throws away the games already played under this prefix"),
             Field("seed", "Dice seed", INT, "--seed", help="Default 1"),
             threads(),
             Field("bin", "Build folder", DIR, "--bin",
                   help="Blank: found by itself in build, or in the repository"),
         ]),
    Tool("screen_sim", SIM, "Screening round (screen_sim)", "screen_sim", EXE,
         "For loadout sets too big for all-vs-all. Every loadout plays a panel (each "
         "unit's cheapest, middle and most expensive loadout), then the few of each "
         "unit that win most go to <prefix>.finalists.json (ties: most damage dealt, least "
         "damage taken, best value for points). Run batch_sim on that file "
         "for the finals. A stopped run continues when you start it again.",
         fields=[
             Field("units", "Reduced loadouts", FILE, None, True, filetypes=TXT_JSON,
                   help="all_factions_merged.reduced.json from 'Reduce identical loadouts'"),
             Field("out", "Output prefix", TEXT, "-o",
                   help="Default: the input's name, e.g. all_factions_merged.reduced"),
             Field("top", "Finalists per unit", INT, "--top", help="Default 5"),
             Field("matches", "Matches per panel opponent", INT, "-n",
                   help="Default 1. Time grows by the same factor"),
             threads(),
             Field("panel_only", "Only write the panel (see its size first)", FLAG, "--panel-only"),
             Field("fresh", "Start over (ignore saved progress)", FLAG, "--fresh"),
         ]),
    Tool("chunk_plan", SIM, "Chunked run 1: plan", "chunk_sim", EXE,
         "Split a huge run into chunks and write a manifest.",
         prefix=["plan"],
         fields=[
             units_file(),
             Field("out", "Chunk directory", DIR, "-o", default="chunks"),
             Field("manifest", "Manifest file", SAVE, "-m", filetypes=MANIFEST,
                   help="Default: <chunk dir>/manifest.txt"),
             Field("split", "Split by", MODE, modes={
                 "Automatic": [], "Number of chunks": [], "Matchups per chunk": [],
                 "Rows per chunk": [], "Grid": []}, default="Automatic"),
             Field("n", "Number of chunks", INT, "-n", when={"split": ["Number of chunks"]}),
             Field("s", "Matchups per chunk", INT, "-s", when={"split": ["Matchups per chunk"]}),
             Field("r", "Rows per chunk", INT, "-r", when={"split": ["Rows per chunk"]}),
             Field("grid", "Grid rows,cols", TEXT, "--grid", when={"split": ["Grid"]},
                   help="e.g. 100,100"),
             Field("fmt", "Result format", CHOICE, "-f", default="",
                   choices=["", "compact", "extended", "cextended", "aggregated"]),
         ]),
    Tool("chunk_run", SIM, "Chunked run 2: run chunks", "chunk_sim", EXE,
         "Process chunks from a manifest. Several copies can run at once.",
         prefix=["run"],
         fields=[
             Field("manifest", "Manifest file", FILE, None, True, "chunks/manifest.txt",
                   filetypes=MANIFEST),
             Field("which", "Process", MODE, modes={
                 "All remaining chunks": ["--all"], "Next available chunks": ["--auto"],
                 "One specific chunk": []}, default="All remaining chunks"),
             Field("count", "How many chunks", INT, "-n",
                   when={"which": ["Next available chunks"]}),
             Field("chunk", "Chunk ID", INT, "-c", when={"which": ["One specific chunk"]}),
             Field("batch", "Batch size", INT, "-b"),
             threads(),
             Field("resume", "Resume partial chunk", FLAG, "-r"),
             Field("retry", "Also chunks left in progress", FLAG, "--retry-running",
                   help="After a run was cut off; not while another copy is running",
                   when={"which": ["All remaining chunks", "Next available chunks"]}),
             Field("quiet", "Quiet", FLAG, "-q"),
             Field("rate", "Sample rate", FLOAT, "--sample-rate", help="Default 0.003"),
             Field("strategy", "Showcase strategy", CHOICE, "--showcase-strategy",
                   choices=SHOWCASE),
             Field("nosamp", "No sampling", FLAG, "--no-sampling"),
             Field("noshow", "No showcases", FLAG, "--no-showcases"),
         ]),
    Tool("chunk_status", SIM, "Chunked run 3: status", "chunk_sim", EXE,
         "Show how far a chunked run has got.",
         prefix=["status"],
         fields=[
             Field("manifest", "Manifest file", FILE, None, True, "chunks/manifest.txt",
                   filetypes=MANIFEST),
             Field("verbose", "List every chunk", FLAG, "-v"),
             Field("filter", "Only show", MODE, modes={
                 "All": [], "Pending": ["--pending"], "Running": ["--running"],
                 "Completed": ["--completed"], "Failed": ["--failed"]}, default="All"),
         ]),
    Tool("chunk_merge", SIM, "Chunked run 4: merge", "chunk_sim", EXE,
         "Combine finished chunks into one results file.",
         prefix=["merge"],
         fields=[
             Field("manifest", "Manifest file", FILE, None, True, "chunks/manifest.txt",
                   filetypes=MANIFEST),
             Field("out", "Results file", SAVE, "-o", True, "results.bin", filetypes=BIN),
             Field("force", "Merge even if chunks are unfinished", FLAG, "--force"),
             Field("delete", "Delete chunk files afterwards", FLAG, "--delete"),
             Field("samples", "Merge samples into", SAVE, "--merge-samples"),
             Field("showcases", "Merge showcases into", SAVE, "--merge-showcases"),
             Field("strategy", "Showcase strategy", CHOICE, "--showcase-strategy",
                   choices=SHOWCASE),
         ]),
    Tool("chunk_debug", SIM, "Debug one match (chunk_sim)", "chunk_sim", EXE,
         "Play a single match between two unit IDs with a full log.",
         prefix=["debug"],
         fields=[
             units_file(),
             Field("a", "Unit A ID", INT, "--unit-a", True),
             Field("b", "Unit B ID", INT, "--unit-b", True),
             Field("seed", "Seed", INT, "--seed"),
             Field("out", "Log file", SAVE, "-o", filetypes=TXT, help="Blank = show here"),
         ]),
    Tool("export_game", SIM, "Export a full game", "export_game", EXE,
         "Play one game and export every dice roll as JSON and a readable report.",
         fields=[
             Field("a", "Unit A file", FILE, "-a", True, filetypes=TXT),
             Field("b", "Unit B file", FILE, "-b", True, filetypes=TXT),
             Field("out", "Output path (no extension)", SAVE, "-o", default="game_export"),
             Field("seed", "Seed", INT, "-s"),
             Field("fmt", "Formats", MODE, modes={
                 "JSON and text": [], "JSON only": ["--json-only"],
                 "Text only": ["--text-only"]}),
         ]),
    Tool("batch_test", SIM, "Scripted matchup tests", "batch_test", EXE,
         "Run the matchups listed in a test file and write CSVs.",
         fields=[
             Field("input", "Matchup file", FILE, None, True, "docs/test_matchups.txt",
                   filetypes=TXT),
             Field("out", "Output directory", DIR, "--output", default="batch_test_results"),
             Field("iters", "Iterations", INT, "--iterations"),
             Field("matchup", "Only matchup", TEXT, "--matchup"),
             Field("verbose", "Verbose", FLAG, "--verbose"),
         ]),
    Tool("benchmark", SIM, "Benchmark speed", "benchmark_sim", EXE,
         "Measure matchups per second.",
         fields=[
             Field("units", "Units file", FILE, None, filetypes=TXT,
                   help="Blank = built-in sample units"),
             Field("n", "Matchups", INT, None, default="10000",
                   help="Used with a units file", when={"units": ["*"]}),
         ]),

    # ---------------------------------------------------------------- analyze
    _analyze("summary", "Summary report", "Overall summary of a results file.",
             [results_file()]),
    _analyze("top", "Top units", "Best units by win rate.",
             [results_file(), units_file(), Field("n", "How many", INT, None, default="20")]),
    _analyze("unit", "One unit", "Stats for one unit ID.",
             [results_file(), units_file(), Field("id", "Unit ID", INT, None, True)]),
    _analyze("matchup", "One matchup", "Head to head between two unit IDs.",
             [results_file(), Field("a", "Unit A ID", INT, None, True),
              Field("b", "Unit B ID", INT, None, True)]),
    _analyze("elo", "Elo ratings", "Elo ratings for every unit. Needs aggregated results "
             "(batch_sim Aggregated format); use the other Elo tool for the other formats.",
             [results_file(), units_file(),
              Field("csv", "Save to CSV", SAVE, None, filetypes=CSV),
              Field("n", "Show top", TEXT, None, default="20", help="A number, or all")]),
    _analyze("elo-iter", "Elo ratings (from every match)", "Elo ratings that fit all matches "
             "best. Needs a format with single matches (not Aggregated).",
             [results_file(), units_file(),
              Field("csv", "Save to CSV", SAVE, None, filetypes=CSV),
              Field("n", "Show top", TEXT, None, default="20", help="A number, or all")]),
    _analyze("game-stats", "Game stats report", "Needs extended results (batch_sim -e or -E).",
             [results_file(), units_file(), Field("n", "How many", INT, None, default="10")]),
    _analyze("ext-matchup", "Extended matchup", "Needs extended results.",
             [results_file(), units_file(), Field("a", "Unit A ID", INT, None, True),
              Field("b", "Unit B ID", INT, None, True)]),
    _analyze("csv-stats", "Export unit stats CSV", "Per unit stats as CSV.",
             [results_file(), units_file(),
              Field("csv", "CSV file", SAVE, None, True, "unit_stats.csv", filetypes=CSV)]),
    _analyze("csv-matchups", "Export matchups CSV", "Every matchup as CSV.",
             [results_file(),
              Field("csv", "CSV file", SAVE, None, True, "matchups.csv", filetypes=CSV)]),
    _analyze("json", "Export stats JSON", "Per unit stats as JSON (shown below).",
             [results_file(), units_file()]),
    _analyze("unit-traits", "Export unit traits", "Parsed traits of every unit (class, "
             "wounds, range, damage) as TSV.",
             [units_file(), Field("tsv", "TSV file", SAVE, None, True, "unit_traits.tsv",
                                  filetypes=[("TSV files", "*.tsv"), ("All files", "*.*")])]),
    Tool("analysis_suite", ANALYZE, "Analysis suite (tables)", "scripts/analysis_suite.py",
         SCRIPT, "Value for points, factions, traits, special rules, cost brackets, "
         "playstyles and more. Results in the default, -E or -e format also get "
         "head-to-head tables (ratings, counters, upsets, faction matchups). Writes CSV "
         "tables and summary.md. Needs numpy and pandas.",
         fields=[
             Field("results", "Results file (.bin)", FILE, None, True, filetypes=BIN,
                   help="Output of batch_sim (-A, default, -E or -e)"),
             units_file(),
             Field("out", "Output folder", DIR, "-o", True, "analysis_out"),
             Field("analyzer", "analyze_results program", FILE, "--analyzer",
                   help="Blank: the build folder the GUI uses (see Settings)"),
             Field("members", "Members list (reduced runs)", FILE, "--members",
                   filetypes=TSV,
                   help="<reduced>.members.tsv from the bucket reducer: every merged unit, "
                        "faction and points value gets its loadout's results"),
             Field("pairs", "Also write every pairing (large CSV)", FLAG, "--pairs-csv"),
         ]),
    Tool("screening_report", ANALYZE, "Screening report (tables)", "scripts/screening_report.py",
         SCRIPT, "Report on a screen_sim run: best build of every unit, how much the loadout "
         "matters, factions, traits and rules of the best builds. Reads the .screen.bin, "
         ".finalists.tsv and .panel.json next to the input. Needs numpy and pandas.",
         fields=[
             Field("prefix", "Screening input (.json)", FILE, None, True,
                   filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
                   help="The file screen_sim screened, e.g. all_factions_merged.reduced.json "
                        "(only the files screen_sim wrote next to it are read)"),
             Field("out", "Output folder", DIR, "-o", True, "screening_out"),
             Field("analyzer", "analyze_results program", FILE, "--analyzer",
                   help="Blank: the build folder the GUI uses (see Settings)"),
         ]),
    Tool("combat_bin", ANALYZE, "View combat log (.bin)", "parse_combat_bin.py", SCRIPT,
         "Read a combat .bin file, or generate a sample one.",
         fields=[
             Field("file", "Combat .bin file", FILE, None, filetypes=BIN),
             Field("gen", "Generate sample to", SAVE, "-g", filetypes=BIN),
             Field("seed", "Seed", INT, "-s"),
             Field("verbose", "Show every dice roll", FLAG, "-v"),
         ]),
    Tool("csv_query", ANALYZE, "CSV query tool (SQL)", "csv_query_tool", MODULE,
         "Open the SQL query and charting app on a CSV export. "
         "Needs: pip install duckdb pandas matplotlib",
         cwd="scripts", gui=True,
         fields=[Field("csv", "CSV file", FILE, None, filetypes=CSV)]),

    # ---------------------------------------------------------------- rules
    Tool("rule_scenarios", RULES, "Check special rules", "tests/rule_scenarios/run_rule_scenarios.py",
         SCRIPT, "Play a scenario for each special rule and check the logged dice and "
         "results against the official rule text. Prints PASS or FAIL per check.",
         fields=[
             Field("only", "Only rules containing", TEXT, "--only"),
             Field("iterations", "Matches per scenario", INT, "--iterations"),
             Field("out", "Keep logs and report in", DIR, "--out"),
             Field("texts", "Official rule texts for the report", FILE, "--texts", filetypes=JSON),
             Field("self_test", "Check the checks instead (remove each rule)", FLAG, "--self-test"),
         ]),
    Tool("missing_rules", RULES, "Find missing rules", "scripts/find_missing_rules.py", SCRIPT,
         "List special rules in a units file (.txt or .json, e.g. default_loadouts.json) "
         "that the simulator does not handle. Checks each rule with the simulator's own "
         "parser (batch_sim --check-rules), so build the simulator first.",
         fields=[
             Field("units", "Units file", FILE, "--units", True, "docs/MERGED_ALL_TXT.txt",
                   filetypes=TXT_JSON),
             Field("out", "Report", SAVE, "-o", default="docs/missing_rules_report.txt"),
         ]),
    Tool("match_rules", RULES, "Match rules to units", "scripts/match_special_rules.py",
         SCRIPT, "Find the first unit using each special rule.",
         fields=[
             Field("rules", "Rules CSV", FILE, "--rules",
                   default="docs/special_rules_supergrouping.csv", filetypes=CSV),
             Field("units", "Units file", FILE, "--units", default="docs/MERGED_ALL_TXT.txt",
                   filetypes=TXT),
             Field("out", "Results CSV", SAVE, "-o",
                   default="docs/special_rules_match_results.csv", filetypes=CSV),
         ]),
    Tool("rules_matrix", RULES, "Generate rules matrix", "scripts/generate_rules_matrix.py",
         SCRIPT, "Build the special rules review spreadsheet from the faction rules workbook.",
         fields=[
             Field("input", "Faction rules workbook", FILE, "--input",
                   default="Faction Specific Army Rules.xlsx", filetypes=XLSX),
             Field("out", "Matrix to write", SAVE, "-o",
                   default="docs/special_rules_review_matrix.xlsx", filetypes=XLSX),
         ]),
]

TOOLS_BY_ID: Dict[str, Tool] = {t.id: t for t in TOOLS}


def categories() -> List[str]:
    seen: List[str] = []
    for t in TOOLS:
        if t.category not in seen:
            seen.append(t.category)
    return seen


def default_values(tool: Tool) -> Dict[str, object]:
    vals: Dict[str, object] = {}
    for f in tool.fields:
        if f.kind == MODE and not f.default and f.modes:
            vals[f.name] = next(iter(f.modes))
        else:
            vals[f.name] = f.default
    return vals

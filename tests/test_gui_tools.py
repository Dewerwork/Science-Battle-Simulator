#!/usr/bin/env python3
"""Checks that the GUI's tool forms match the real programs.

Runs without tkinter or a display: it only exercises gui/tools.py.
  * every compiled tool names a real CMake target,
  * every flag a form can emit for a C++ tool appears in that tool's source,
  * every flag a form can emit for a Python script is accepted by its argparse,
  * a few forms produce exactly the expected command line.
"""

import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gui import tools as T  # noqa: E402

EXE_SOURCES = {
    "battle_sim": "src/main.cpp", "batch_sim": "src/batch_sim.cpp",
    "chunk_sim": "src/chunk_sim.cpp", "analyze_results": "src/analyze_results.cpp",
    "export_game": "src/export_game.cpp", "opr_pipeline": "src/opr_pipeline_main.cpp",
    "batch_test": "src/batch_test.cpp", "benchmark_sim": "src/benchmark_sim.cpp",
    "reduce_loadouts": "src/reduce_loadouts.cpp", "screen_sim": "src/screen_sim.cpp",
}


def emitted_flags(tool):
    flags = set()
    for f in tool.fields:
        if f.flag and f.flag.startswith("-") and not f.flag.startswith("-D"):
            flags.add(f.flag)
        for frag in f.modes.values():
            flags.update(a for a in frag if a.startswith("-"))
    return flags


class ToolCatalogue(unittest.TestCase):
    def test_ids_unique(self):
        ids = [t.id for t in T.TOOLS]
        self.assertEqual(len(ids), len(set(ids)))

    def test_executables_are_cmake_targets(self):
        cmake = (ROOT / "CMakeLists.txt").read_text(encoding="utf-8")
        targets = set(re.findall(r"add_executable\(\s*(\w+)", cmake))
        for t in T.TOOLS:
            if t.kind == T.EXE:
                self.assertIn(t.program, targets, t.id)
                self.assertIn(t.program, EXE_SOURCES, t.id)

    def test_exe_flags_exist_in_source(self):
        for t in T.TOOLS:
            if t.kind != T.EXE:
                continue
            src = (ROOT / EXE_SOURCES[t.program]).read_text(encoding="utf-8")
            for flag in emitted_flags(t):
                self.assertIn(f'"{flag}"', src, f"{t.id}: {flag} not in {t.program}")
            for word in t.prefix:
                self.assertIn(f'"{word}"', src, f"{t.id}: subcommand {word}")

    def test_scripts_exist_and_accept_flags(self):
        for t in T.TOOLS:
            if t.kind != T.SCRIPT:
                continue
            path = ROOT / t.program
            self.assertTrue(path.is_file(), t.program)
            text = path.read_text(encoding="utf-8")
            self.assertIn("argparse", text, f"{t.program} has no command line options")
            for flag in emitted_flags(t):
                self.assertRegex(text, re.escape(f'"{flag}"') + "|" + re.escape(f"'{flag}'"),
                                 f"{t.id}: {flag} not accepted by {t.program}")

    def test_scripts_open_no_windows(self):
        # The app runs scripts without a console, so on Windows every program they
        # start opens one and takes the focus, unless told not to.
        for t in T.TOOLS:
            if t.kind != T.SCRIPT:
                continue
            for call in ast.walk(ast.parse((ROOT / t.program).read_text(encoding="utf-8"))):
                if isinstance(call, ast.Call) and ast.unparse(call.func) in ("subprocess.run", "subprocess.Popen"):
                    self.assertIn("creationflags", [k.arg for k in call.keywords], f"{t.program}:{call.lineno}")

    def test_script_help_runs(self):
        # Scripts whose imports are all in the standard library.
        for rel in ["scripts/merge_all_factions.py", "scripts/match_special_rules.py",
                    "scripts/import_army_forge.py", "scripts/bucket_reduced_to_json.py",
                    "scripts/extract_base_units.py"]:
            res = subprocess.run([sys.executable, str(ROOT / rel), "-h"],
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(res.returncode, 0, f"{rel}: {res.stderr}")
            self.assertIn("usage", res.stdout.lower())

    def test_every_form_builds_with_defaults(self):
        for t in T.TOOLS:
            vals = T.default_values(t)
            for f in t.fields:
                if f.required and not vals.get(f.name):
                    vals[f.name] = "7" if f.kind == T.INT else "x"
            T.build_args(t, vals)


class CommandLines(unittest.TestCase):
    def build(self, tool_id, **vals):
        t = T.TOOLS_BY_ID[tool_id]
        v = T.default_values(t)
        v.update(vals)
        return T.build_args(t, v)

    def test_batch_sim(self):
        self.assertEqual(
            self.build("batch_sim", units="u.txt", format="Compact extended (game stats, 16 B)",
                       threads="4", resume=True),
            ["u.txt", "-o", "results.bin", "-E", "-c", "checkpoint.bin", "-t", "4", "-r"])
        self.assertEqual(
            self.build("batch_sim", units="u.txt", matches="100"),
            ["u.txt", "-o", "results.bin", "-n", "100", "-c", "checkpoint.bin"])

    def test_battle_sim_modes(self):
        self.assertEqual(self.build("battle_sim", mode="Demo"), ["-d", "-n", "10000"])
        self.assertEqual(
            self.build("battle_sim", units="u.txt", a="Marines", b="Orks", n="500"),
            ["-f", "u.txt", "-a", "Marines", "-b", "Orks", "-n", "500"])
        # Unit names are dropped outside single-matchup mode
        self.assertEqual(self.build("battle_sim", mode="All matchups in file", units="u.txt",
                                    a="Marines"), ["-A", "-f", "u.txt", "-n", "10000"])

    def test_chunk_run(self):
        self.assertEqual(self.build("chunk_run", which="Next available chunks", count="10"),
                         ["run", "chunks/manifest.txt", "--auto", "-n", "10"])
        self.assertEqual(self.build("chunk_run", which="One specific chunk", chunk="3",
                                    count="10"),
                         ["run", "chunks/manifest.txt", "-c", "3"])

    def test_army_forge(self):
        self.assertEqual(self.build("army_forge", books="Blessed Sisters\n\nAlien Hives\n"),
                         ["Blessed Sisters", "Alien Hives", "-o", "army_data"])
        self.assertEqual(self.build("army_forge", mode="Every official book", books="x"),
                         ["--all", "-o", "army_data"])

    def test_army_tools(self):
        self.assertEqual(self.build("army_games", lists="a.txt\nb.txt", games="50"),
                         ["a.txt", "b.txt", "-o", "army_games", "-n", "50"])
        self.assertEqual(self.build("validate_list", lists="a.txt", against="b.txt\nc.txt", games="5000"),
                         ["a.txt", "--against", "b.txt", "--against", "c.txt", "-o", "validation", "-n", "5000"])
        self.assertEqual(self.build("build_armies", builds="f.tsv\npanel.tsv", faction="Alien Hives", rounds="2"),
                         ["f.tsv", "panel.tsv", "-o", "armies", "-f", "Alien Hives", "--rounds", "2"])
        self.assertEqual(self.build("build_armies", builds="f.tsv", every_unit=True, fresh=True),
                         ["f.tsv", "-o", "armies", "--every-unit", "--fresh"])
        self.assertEqual(self.build("build_armies", builds="f.tsv", points="4,000 points"), ["f.tsv", "-o", "armies", "-p", "4000"])
        self.assertEqual(self.build("survey_armies", builds="f.tsv", points="2,000 and 4,000 points", lists="5"),
                         ["f.tsv", "-o", "survey", "-p", "2000,4000", "--lists", "5"])
        self.assertEqual(self.build("survey_armies", builds="f.tsv", threads="12"), ["f.tsv", "-o", "survey", "-t", "12"])
        self.assertEqual(self.build("search_armies", builds="f.tsv", rounds="5", faction="Alien Hives", all_builds="all.json"),
                         ["f.tsv", "--all-builds", "all.json", "-o", "search", "--rounds", "5", "-f", "Alien Hives"])
        self.assertEqual(self.build("search_armies", builds="f.tsv", rivals="a.txt\nb.txt", even=True),
                         ["f.tsv", "--rivals", "a.txt", "--rivals", "b.txt", "-o", "search", "--even"])
        self.assertEqual(self.build("search_armies", builds="f.tsv", against="Random legal lists",
                                    aim="Highest win rate, with a minimum in every match-up", minimum="45"),
                         ["f.tsv", "--against", "random", "--aim", "minimum", "--minimum", "45", "-o", "search"])
        self.assertEqual(self.build("army_data", input="r.json", resume=True),
                         ["r.json", "--work", "army_data_work", "--resume"])

    def test_analyze_elo(self):
        self.assertEqual(self.build("analyze_elo", results="r.bin", units="u.txt", n="all"),
                         ["elo", "r.bin", "u.txt", "all"])

    def test_cmake(self):
        self.assertEqual(self.build("cmake_configure"),
                         ["-S", ".", "-B", "build", "-DCMAKE_BUILD_TYPE=Release",
                          "-DBUILD_TESTING=ON"])

    def test_benchmark_needs_file_for_count(self):
        self.assertEqual(self.build("benchmark"), [])
        self.assertEqual(self.build("benchmark", units="u.txt"), ["u.txt", "10000"])

    def test_extra_args_and_errors(self):
        self.assertEqual(self.build("chunk_status", __extra__='-v "a b"'),
                         ["status", "chunks/manifest.txt", "-v", "a b"])
        with self.assertRaises(T.FormError):
            self.build("batch_sim", units="")
        with self.assertRaises(T.FormError):
            self.build("batch_sim", units="u.txt", threads="many")


if __name__ == "__main__":
    unittest.main()

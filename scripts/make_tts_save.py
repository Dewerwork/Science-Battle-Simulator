#!/usr/bin/env python3
"""Makes the Battle Sim table for Tabletop Simulator: a save to load there.

The save holds the table script (tts/battle_sim_table.lua) with the fixed table
(tts/table.txt) written into it. Loaded in Tabletop Simulator, the script lays out the
floor, the mat, the terrain and the objectives by itself, so the player has nothing to
paste. docs/TTS_TABLE.md says how it is used.

    python scripts/make_tts_save.py                 writes into Tabletop Simulator's Saves folder
    python scripts/make_tts_save.py --out FILE      writes that file
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SAVE_NAME = "Battle Sim Table"
WIDTH, DEPTH = 72, 48


def read_table(text):
    """tts/table.txt as {"terrain": [...], "objectives": [...]}; the format is in docs/REFEREE.md."""
    terrain, objectives = [], []
    for number, line in enumerate(text.splitlines(), 1):
        words = line.split("#")[0].split()
        if not words:
            continue
        try:
            if words[0] == "terrain" and len(words) == 7:
                terrain.append({"name": words[1], "effects": words[2], "box": [float(w) for w in words[3:]]})
            elif words[0] == "objective" and len(words) == 3:
                objectives.append([float(words[1]), float(words[2])])
            else:
                raise ValueError("not a terrain or an objective line")
        except ValueError as e:
            raise ValueError(f"table file, line {number}: {e}") from None
    return {"terrain": terrain, "objectives": objectives}


def _number(value):
    return str(int(value)) if value == int(value) else repr(value)


def layout_lua(table):
    """The table as the Lua value the script's LAYOUT wants."""
    def name(text):
        return '"' + re.sub(r'[^A-Za-z0-9 ,_-]', "", text) + '"'
    terrain = ", ".join(
        "{name = %s, effects = %s, x0 = %s, y0 = %s, x1 = %s, y1 = %s}"
        % (name(t["name"]), name(t["effects"].replace("sight", "blocks sight").replace(",", ", ")), *(_number(v) for v in t["box"]))
        for t in table["terrain"])
    objectives = ", ".join("{%s, %s}" % (_number(x), _number(y)) for x, y in table["objectives"])
    return "{width = %d, depth = %d, terrain = {%s}, objectives = {%s}}" % (WIDTH, DEPTH, terrain, objectives)


def script_for_save(script, table_text):
    """The table script with the table written into it."""
    line = "LAYOUT = nil\n"
    if script.count(line) != 1:
        raise ValueError("the table script has no single 'LAYOUT = nil' line")
    return script.replace(line, "LAYOUT = " + layout_lua(read_table(table_text)) + "\n")


def version_of(script):
    found = re.search(r'^VERSION = "([^"]+)"', script, re.M)
    return found.group(1) if found else "?"


def make_save(script, table_text):
    """The whole save, as the dict Tabletop Simulator reads from a .json file."""
    colors = [("Rules", "Grey", .5, .5, .5), ("White", "White", 1, 1, 1), ("Brown", "Brown", .443, .231, .09),
              ("Red", "Red", .856, .1, .094), ("Orange", "Orange", .956, .392, .113), ("Yellow", "Yellow", .905, .898, .172),
              ("Green", "Green", .192, .701, .168), ("Blue", "Blue", .118, .53, 1), ("Teal", "Teal", .129, .694, .607),
              ("Purple", "Purple", .627, .125, .941), ("Pink", "Pink", .96, .439, .807), ("Black", "Black", .25, .25, .25)]
    tabs = {str(k): {"title": title, "body": "", "color": color, "visibleColor": {"r": r, "g": g, "b": b}, "id": k}
            for k, (title, color, r, g, b) in enumerate(colors)}
    grey = {"r": 0.5, "g": 0.5, "b": 0.5}
    return {
        "SaveName": SAVE_NAME,
        "EpochTime": int(time.time()),
        "Date": time.strftime("%m/%d/%Y %I:%M:%S %p"),
        "VersionNumber": "v13.3",
        "GameMode": SAVE_NAME,
        "GameType": "Game",
        "GameComplexity": "Low Complexity",
        "PlayingTime": [60, 180],
        "PlayerCounts": [1, 1],
        "Tags": [],
        "Gravity": 0.5,
        "PlayArea": 0.5,
        "Table": "Table_None",
        "Sky": "Sky_Museum",
        "Note": "Battle Sim table, script " + version_of(script),
        "TabStates": tabs,
        "Grid": {"Type": 0, "Lines": False, "Color": {"r": 0, "g": 0, "b": 0}, "Opacity": 0.75, "ThickLines": False,
                 "Snapping": False, "Offset": False, "BothSnapping": False, "xSize": 1.0, "ySize": 1.0,
                 "PosOffset": {"x": 0.0, "y": 1.0, "z": 0.0}},
        "Lighting": {"LightIntensity": 0.54, "LightColor": {"r": 1.0, "g": 0.9804, "b": 0.8902}, "AmbientIntensity": 1.3,
                     "AmbientType": 0, "AmbientSkyColor": grey, "AmbientEquatorColor": grey, "AmbientGroundColor": grey,
                     "ReflectionIntensity": 1.0, "LutIndex": 0, "LutContribution": 1.0, "LutURL": ""},
        "Hands": {"Enable": True, "DisableUnused": False, "Hiding": 0},
        "ComponentTags": {"labels": []},
        "Turns": {"Enable": False, "Type": 0, "TurnOrder": [], "Reverse": False, "SkipEmpty": False,
                  "DisableInteractions": False, "PassTurns": True, "TurnColor": ""},
        "DecalPallet": [],
        "LuaScript": script_for_save(script, table_text),
        "LuaScriptState": "",
        "XmlUI": "",
        "ObjectStates": [],
    }


# ------------------------------------------------------------------ where the saves are

def saves_folders():
    """Tabletop Simulator's Saves folders on this computer, the likeliest first."""
    homes = [Path.home()]
    for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(name):
            homes.append(Path(os.environ[name]))
    found = []
    for home in homes:
        for documents in (home / "Documents", home / "OneDrive" / "Documents", home):
            folder = documents / "My Games" / "Tabletop Simulator" / "Saves"
            if folder.is_dir() and folder not in found:
                found.append(folder)
    # The one Tabletop Simulator wrote to last is the one it uses.
    def newest(folder):
        try:
            return max((f.stat().st_mtime for f in folder.iterdir()), default=0)
        except OSError:
            return 0
    return sorted(found, key=newest, reverse=True)


def _save_name(path):
    """A save's name without reading the whole file: it is the first thing in it."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            found = re.search(r'"SaveName"\s*:\s*"((?:[^"\\]|\\.)*)"', f.read(600))
        return found.group(1) if found else None
    except OSError:
        return None


def save_file(folder):
    """The file of the Battle Sim table in a Saves folder: the one from before, or the next free number."""
    numbers = [0]
    for path in Path(folder).glob("TS_Save_*.json"):
        number = path.stem[len("TS_Save_"):]
        if number.isdigit():
            numbers.append(int(number))
            if _save_name(path) == SAVE_NAME:
                return path
    return Path(folder) / f"TS_Save_{max(numbers) + 1}.json"


def write_save(folder=None, out=None, root=REPO_ROOT):
    """Writes the save and returns its path. Only ever replaces a Battle Sim table of its own."""
    script = (Path(root) / "tts" / "battle_sim_table.lua").read_text(encoding="utf-8")
    table_text = (Path(root) / "tts" / "table.txt").read_text(encoding="utf-8")
    save = make_save(script, table_text)
    if out is None:
        if folder is None:
            folders = saves_folders()
            if not folders:
                raise FileNotFoundError("Tabletop Simulator's Saves folder was not found")
            folder = folders[0]
        out = save_file(folder)
    out = Path(out)
    out.write_text(json.dumps(save, indent=2), encoding="utf-8")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", help="write this file instead of into Tabletop Simulator's Saves folder")
    parser.add_argument("--folder", help="Tabletop Simulator's Saves folder, when it is not found by itself")
    args = parser.parse_args()
    try:
        path = write_save(folder=args.folder, out=args.out)
    except (OSError, ValueError) as e:
        sys.exit(f"error: {e}")
    print(f'Written: {path}\nIn Tabletop Simulator: Games > Save & Load > "{SAVE_NAME}".')


if __name__ == "__main__":
    main()

"""What a game against the tool in Tabletop Simulator needs on this computer, without any window:
reading the two Army Forge lists, keeping each game's files in a folder of its own, and running
the referee with its link to the table. gui/play_wizard.py is the window on top of this.
"""
from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import army_forge_list  # noqa: E402
import make_tts_save  # noqa: E402,F401  (the wizard uses it)
import tts_bridge  # noqa: E402

ListError = army_forge_list.ListError
PORT = 39500                       # the port tts/battle_sim_table.lua asks on
LOG_NAME = "game_log.txt"          # every message of the game program and every answer: for a bug report
STORY_NAME = "game_story.txt"      # what happened, in words
SAVE_NAME = "battle_sim_game.save"  # the file the table's Save button writes
MAX_RECENT = 12


def games_folder() -> Path:
    """Where games are kept: outside the program's folder, so a new download keeps them."""
    documents = Path.home() / "Documents"
    return (documents if documents.is_dir() else Path.home()) / "Battle Sim games"


def table_script(root: Path = REPO_ROOT) -> str:
    return (root / "tts" / "battle_sim_table.lua").read_text(encoding="utf-8")


# ------------------------------------------------------------------ lists

def recent_lists(folder: Optional[Path] = None) -> List[Dict[str, str]]:
    """Lists used before, newest first: [{"link": ..., "name": ...}]."""
    try:
        data = json.loads(((folder or games_folder()) / "recent_lists.json").read_text(encoding="utf-8"))
        return [d for d in data if isinstance(d, dict) and d.get("link")][:MAX_RECENT]
    except (OSError, ValueError):
        return []


def remember_list(link: str, name: str, folder: Optional[Path] = None) -> None:
    folder = folder or games_folder()
    ident = army_forge_list.list_id(link)
    kept = [d for d in recent_lists(folder) if army_forge_list.list_id(d["link"]) != ident]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "recent_lists.json").write_text(
        json.dumps(([{"link": link.strip(), "name": name}] + kept)[:MAX_RECENT], indent=1), encoding="utf-8")


def quiet() -> dict:
    """No console window for a program started from the window (Windows)."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if hasattr(subprocess, "CREATE_NO_WINDOW") else {}


def check_lists(referee: Path, armies: List[dict], table: Path) -> dict:
    """Loads both lists in the referee itself, which is the real test that every unit can be played.
    Returns its setup message (the units with models, wounds and points). Raises ListError."""
    with tempfile.TemporaryDirectory() as folder:
        units, lists = army_forge_list.write_game(armies, folder)
        try:
            done = subprocess.run([str(referee), str(units), str(lists), "--human", "both", "--table", str(table)],
                                  input="quit\n", capture_output=True, text=True, encoding="utf-8", timeout=120, **quiet())
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ListError(f"The simulator could not be run: {e}") from e
    first = done.stdout.split("\n", 1)[0].strip()
    try:
        setup = json.loads(first)
    except ValueError:
        setup = None
    if not isinstance(setup, dict) or setup.get("t") != "setup":
        raise ListError("The simulator cannot play these lists: " + (done.stderr.strip() or "it gave no reason."))
    return setup


def describe(army: dict, setup: dict, side: int) -> str:
    """A list as the simulator read it, for the person to compare with Army Forge."""
    lines = [f"{army['name']} ({army['faction']}), {army['points']} points"]
    for u in (u for u in setup["units"] if u["side"] == side):
        hero = f" with {u['hero']}" if u.get("hero") else ""
        lines.append(f"   {u['name']}{hero}: {u['models']} models, {u['points']} points")
    return "\n".join(lines + ["   Note: " + n for n in army["notes"]])


# ------------------------------------------------------------------ games

def new_game(armies: List[dict], links: List[str], table: Path, folder: Optional[Path] = None) -> Path:
    """Writes a new game's files into a folder of its own and returns it."""
    base = folder or games_folder()
    stamp = time.strftime("%Y-%m-%d %H.%M")
    game = base / stamp
    for n in range(2, 100):
        if not game.exists():
            break
        game = base / f"{stamp} ({n})"
    army_forge_list.write_game(armies, game)
    shutil.copyfile(table, game / "table.txt")
    (game / "lists.txt").write_text("\n".join(army_forge_list.as_text(a) for a in armies), encoding="utf-8")
    (game / "game.json").write_text(json.dumps({
        "seed": random.randrange(1, 2 ** 31), "links": links, "started": time.strftime("%Y-%m-%d %H:%M"),
        "armies": [{"name": a["name"], "faction": a["faction"], "points": a["points"]} for a in armies]}, indent=1),
        encoding="utf-8")
    return game


def game_info(game: Path) -> Optional[dict]:
    try:
        info = json.loads((game / "game.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not all((game / f).is_file() for f in ("units.txt", "armies.txt", "table.txt")):
        return None
    info["folder"] = game
    info["saved"] = (game / SAVE_NAME).is_file()
    return info


def saved_games(folder: Optional[Path] = None) -> List[dict]:
    """Games with a save made by the table's Save button, newest first."""
    base = folder or games_folder()
    try:
        games = [g for g in (game_info(d) for d in base.iterdir() if d.is_dir()) if g and g["saved"]]
    except OSError:
        return []
    return sorted(games, key=lambda g: (g["folder"] / SAVE_NAME).stat().st_mtime, reverse=True)


def game_title(info: dict) -> str:
    a, b = info["armies"]
    return f"{info['started']}   {a['name']} ({a['points']}) against {b['name']} ({b['points']})"


class Game:
    """One running game: the referee and the web link the table asks."""

    def __init__(self, referee: Path, game: Path, resume: bool = False, port: int = PORT):
        info = game_info(game)
        if info is None:
            raise ListError(f"The game's files in {game} are not complete.")
        command = [referee, "units.txt", "armies.txt", "--human", "a", "--dice", "outside", "--table", "table.txt"]
        command += ["--resume", SAVE_NAME] if resume else ["--seed", info["seed"]]
        self.folder = game
        self.referee = tts_bridge.Referee(command, cwd=str(game), record=game / LOG_NAME)
        self.story = game / STORY_NAME
        try:
            self.server = tts_bridge.serve(self.referee, port)
        except OSError as e:
            self.referee.stop()
            raise ListError(f"Another game is still running on this computer (port {port} is taken). "
                            "Close it, or restart the app, and start again.") from e
        self.read = 0
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def connected(self) -> bool:
        """Whether the table asked in the last few seconds (it asks all the time while it is open)."""
        last = self.server.last_poll
        return last is not None and time.monotonic() - last < 5

    def news(self) -> dict:
        """What happened since the last call: {"lines": [text], "running": bool, "error": str, "end": dict or None}."""
        messages, self.read, running, error = self.referee.after(self.read, 0)
        lines, end = [], None
        for raw in messages:
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            if m.get("t") == "say":
                lines.append(m.get("text", ""))
            elif m.get("t") == "saved":
                lines.append("Game saved.")
            elif m.get("t") == "rewound":
                lines.append("The last step was taken back.")
            elif m.get("t") == "end":
                end = m
        if lines:
            try:
                with open(self.story, "a", encoding="utf-8") as out:
                    out.write("\n".join(lines) + "\n")
            except OSError:
                pass
        return {"lines": lines, "running": running, "error": error, "end": end}

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.referee.stop()

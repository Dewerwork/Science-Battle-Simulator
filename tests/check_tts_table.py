"""Runs the Tabletop Simulator table script against the real referee, outside the game:
tests/tts_mock.lua stands in for the game's scripting API and for the player.

    python check_tts_table.py <army_referee>

Needs a Lua interpreter and curl; exits 77 (skipped) without them.
"""
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))
import check_referee  # noqa: E402
import make_tts_save  # noqa: E402


def main():
    lua = next((shutil.which(n) for n in ("lua5.4", "lua5.3", "lua") if shutil.which(n)), None)
    if not lua or not shutil.which("curl"):
        print("skipped: needs lua and curl")
        return 77
    exe = Path(sys.argv[1]).resolve()
    play(lua, exe, "lists.txt", "uneven")            # the AI has more units: its run of activations is explained
    far = play(lua, exe, "lists.txt", "far")         # the armies as a real table had them
    assert "units matched" in far and "No models found" not in far, far
    own = play(lua, exe, "lists.txt", own_table=True)    # the Battle Sim table save: the script lays out the table
    assert "table laid out: 17 pieces, 24 words" in own, own
    asked = play(lua, exe, "choices.txt")            # an army with every kind of choice
    for what in ("ambush", "scout", "load", "arrive", "vanguard", "activate_again", "coordinate", "delay", "leave"):
        assert what in asked, asked
    ruled = play(lua, exe, "rolls.txt")              # rules that roll dice of their own: each is named, with its unit
    assert "Riders Regeneration: roll 1 die, 5+ ignores the wound" in ruled and " (die 1 of " in ruled, ruled
    assert "Riders Bounding: roll 1 die, extra inches to move: " in ruled, ruled
    new = play(lua, exe, "new_units.txt")            # Spawn and Split: pieces for units that are in no list
    assert "spawn" in new and "split" in new and "new units: " in new and "No models found" not in new, new
    jets = play(lua, exe, "aircraft.txt")
    assert "Aircraft may only Advance, in a straight line of up to 36" in jets, jets
    return 0


def play(lua, exe, lists, *more, own_table=False):
    """One game through the bridge. Returns what the script and its player printed."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        check_referee.write_armies(tmp, lists)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        bridge = subprocess.Popen([sys.executable, str(ROOT / "scripts/tts_bridge.py"), str(exe), str(tmp / "units.txt"),
                                   str(tmp / "armies.txt"), "--port", str(port), "--human", "a", "--dice", "outside", "--seed", "5",
                                   *(["--table", str(ROOT / "tts/table.txt")] if own_table else [])],
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8", cwd=tmp)
        try:
            assert "Waiting for the table" in bridge.stdout.readline()
            script = (ROOT / "tts/battle_sim_table.lua").read_text(encoding="utf-8")
            if own_table:
                save = make_tts_save.make_save(script, (ROOT / "tts/table.txt").read_text(encoding="utf-8"))
                assert save["SaveName"] == make_tts_save.SAVE_NAME and save["ObjectStates"] == []
                script = save["LuaScript"]
            script = script.replace("127.0.0.1:39500", f"127.0.0.1:{port}")
            (tmp / "table.lua").write_text(script, encoding="utf-8")
            done = subprocess.run([lua, str(ROOT / "tests/tts_mock.lua"), str(tmp / "table.lua"), str(port), *more],
                                  capture_output=True, text=True, encoding="utf-8", timeout=600)
            assert done.returncode == 0 and "mock ok" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
            print(done.stdout.strip())
            return done.stdout
        finally:
            bridge.terminate()
            bridge.wait(timeout=10)


if __name__ == "__main__":
    sys.exit(main())

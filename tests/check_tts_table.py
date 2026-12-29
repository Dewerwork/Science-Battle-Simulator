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
import check_referee  # noqa: E402


def main():
    lua = next((shutil.which(n) for n in ("lua5.4", "lua5.3", "lua") if shutil.which(n)), None)
    if not lua or not shutil.which("curl"):
        print("skipped: needs lua and curl")
        return 77
    exe = Path(sys.argv[1]).resolve()
    play(lua, exe, "lists.txt")
    far = play(lua, exe, "lists.txt", "far")         # the armies as a real table had them
    assert "units matched" in far and "No models found" not in far, far
    asked = play(lua, exe, "choices.txt")            # an army with every kind of choice
    for what in ("ambush", "scout", "load", "arrive", "vanguard", "activate_again", "coordinate", "delay", "leave"):
        assert what in asked, asked
    return 0


def play(lua, exe, lists, *more):
    """One game through the bridge. Returns what the script and its player printed."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        check_referee.write_armies(tmp, lists)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        bridge = subprocess.Popen([sys.executable, str(ROOT / "scripts/tts_bridge.py"), str(exe), str(tmp / "units.txt"),
                                   str(tmp / "armies.txt"), "--port", str(port), "--human", "a", "--dice", "outside", "--seed", "5"],
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8", cwd=tmp)
        try:
            assert "Waiting for the table" in bridge.stdout.readline()
            script = (ROOT / "tts/battle_sim_table.lua").read_text(encoding="utf-8").replace("127.0.0.1:39500", f"127.0.0.1:{port}")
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

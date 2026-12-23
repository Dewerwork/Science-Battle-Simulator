"""Plays a game through tts_bridge.py the way a table script would: by web requests only.

    python check_tts_bridge.py <army_referee>
"""
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import check_referee  # noqa: E402


def get(port, path, **query):
    url = f"http://127.0.0.1:{port}{path}?{urllib.parse.urlencode(query)}"
    with urllib.request.urlopen(url, timeout=40) as reply:
        return json.loads(reply.read().decode("utf-8"))


class OverTheBridge(check_referee.StandIn):
    def open(self, command):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.proc = subprocess.Popen([sys.executable, str(ROOT / "scripts/tts_bridge.py"), *command, "--port", str(self.port)],
                                     stdout=subprocess.PIPE, text=True, encoding="utf-8")
        assert "Waiting for the table" in self.proc.stdout.readline()
        self.next, self.waiting = 0, []

    def read(self):
        while not self.waiting:
            reply = get(self.port, "/poll", after=self.next, wait=5)
            assert reply["running"] or reply["messages"], reply
            self.waiting, self.next = reply["messages"], reply["next"]
        return self.waiting.pop(0)

    def send(self, line):
        assert get(self.port, "/answer", line=line)["ok"]

    def close(self):
        for _ in range(50):
            if not get(self.port, "/status")["running"]:
                break
            time.sleep(0.1)
        status = get(self.port, "/status")
        assert not status["running"] and not status["error"], status
        assert not get(self.port, "/answer", line="unit 0")["ok"]        # nobody is listening any more
        self.proc.terminate()
        self.proc.wait(timeout=10)


def main():
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        check_referee.write_armies(tmp)
        options = ("--human", "a", "--dice", "outside", "--seed", "5")
        direct = check_referee.StandIn(exe, tmp, *options).play()
        bridged = OverTheBridge(exe, tmp, *options)
        assert bridged.play() == direct, "the game went another way over the bridge"
        assert bridged.asks > 20
    print("bridge ok")


if __name__ == "__main__":
    main()

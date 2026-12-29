"""The link between army_referee and a Tabletop Simulator table.

A table script can only make web requests, so this runs the referee and serves what it
says on this computer alone (127.0.0.1):

    GET /poll?after=<n>&wait=<seconds>   the referee's messages after number n, as
                                         {"game": id of this run, "next": m, "messages": [...],
                                          "running": true}
    GET /answer?line=<text>              an answer to the last question, or undo / save <file>
    GET /status                          {"running": ..., "next": m}

    python tts_bridge.py <army_referee> <units.txt> <armies.txt> [--port 39500] [referee options]

The message and answer formats are the referee's own: docs/REFEREE.md.
"""
import argparse
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


class Referee:
    """Runs army_referee and keeps everything it has said, numbered from 1."""

    def __init__(self, command, cwd=None, record=None):
        # No console window of its own on Windows, where the launcher has none either.
        quiet = {"creationflags": subprocess.CREATE_NO_WINDOW} if hasattr(subprocess, "CREATE_NO_WINDOW") else {}
        self.proc = subprocess.Popen([str(c) for c in command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, encoding="utf-8", cwd=cwd, **quiet)
        self.messages = []
        # Everything said and answered, as it happens, for a report of what went wrong.
        self.record = open(record, "a", encoding="utf-8") if record else None
        self.write(time.strftime("=== %Y-%m-%d %H:%M:%S  ") + " ".join(str(c) for c in command[1:]))
        self.changed = threading.Condition()
        self.running = True
        self.error = ""
        threading.Thread(target=self._read, daemon=True).start()

    def write(self, line):
        if self.record:
            try:
                self.record.write(line + "\n")
                self.record.flush()
            except (OSError, ValueError):
                pass

    def _read(self):
        for line in self.proc.stdout:
            line = line.strip()
            if line:
                with self.changed:
                    self.messages.append(line)
                    self.changed.notify_all()
                self.write(time.strftime("%H:%M:%S ") + line)
        error = self.proc.stderr.read().strip()
        if error:
            self.write("stopped: " + error)
        with self.changed:
            self.running = False
            self.error = error
            self.changed.notify_all()

    def after(self, number, wait):
        """The messages after `number`, waiting up to `wait` seconds for the first."""
        with self.changed:
            self.changed.wait_for(lambda: len(self.messages) > number or not self.running, timeout=wait)
            return self.messages[number:], len(self.messages), self.running, self.error

    def answer(self, line):
        if not self.running:
            return False
        try:
            self.proc.stdin.write(line.replace("\n", " ") + "\n")
            self.proc.stdin.flush()
            self.write(time.strftime("%H:%M:%S ") + "> " + line.replace("\n", " "))
            return True
        except OSError:
            return False

    def stop(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
        if self.record:
            self.record.close()
            self.record = None


def serve(referee, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, code=200):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            try:
                if url.path == "/poll":
                    self.server.last_poll = time.monotonic()
                    number = max(0, int(query.get("after", ["0"])[0]))
                    wait = min(25.0, max(0.0, float(query.get("wait", ["0"])[0])))
                    messages, last, running, error = referee.after(number, wait)
                    # The messages are JSON already: put them in as they are.
                    self.reply('{"game":"%s","next":%d,"running":%s,"error":%s,"messages":[%s]}'
                               % (self.server.game, last, json.dumps(running), json.dumps(error), ",".join(messages)))
                elif url.path == "/answer":
                    line = query.get("line", [""])[0].strip()
                    self.reply(json.dumps({"ok": bool(line) and referee.answer(line)}))
                elif url.path == "/status":
                    _, last, running, error = referee.after(10 ** 9, 0)
                    self.reply(json.dumps({"running": running, "next": last, "error": error}))
                else:
                    self.reply('{"error":"unknown"}', 404)
            except ValueError:
                self.reply('{"error":"bad request"}', 400)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.game = "%x" % time.time_ns()         # tells the table one run of the referee from the next
    server.last_poll = None                     # when the table last asked: tells whether it is connected
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("referee", help="the army_referee program")
    parser.add_argument("units")
    parser.add_argument("armies")
    parser.add_argument("--port", type=int, default=39500)
    args, options = parser.parse_known_args(argv)
    referee = Referee([args.referee, args.units, args.armies, *options])
    server = serve(referee, args.port)
    print(f"Waiting for the table on http://127.0.0.1:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        referee.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

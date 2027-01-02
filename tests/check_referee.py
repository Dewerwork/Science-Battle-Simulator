"""Plays army_referee with a scripted stand-in for the table and the player.

    python check_referee.py <army_referee>

Checks that a game with a person and outside dice runs to its end, that answers the rules
don't allow are refused and asked for again, that a saved game resumes to the same result,
and that "undo" takes the game back.
"""
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import army_games  # noqa: E402


def write_armies(folder, lists="lists.txt"):
    lists = army_games.read_lists([ROOT / "tests/data/referee" / lists])
    known, loadouts, armies = {}, [], []
    for l in lists:
        words, host = [], -1
        for u in l["units"]:
            text = f"{l['faction']}\x1f{u['head']}\n{u['weapons']}\n"
            if text not in known:
                known[text] = len(loadouts)
                loadouts.append(text)
            if not u["joined"]:
                host = len(words)
            words.append(f"{known[text]}>{host}" if u["joined"] else str(known[text]))
        armies.append(" ".join(words))
    (folder / "units.txt").write_text("\n".join(loadouts), encoding="utf-8")
    (folder / "armies.txt").write_text("\n".join(armies) + "\n")


class StandIn:
    """Answers the referee the way a table script would: dice by number of the roll, and a
    simple player that walks to the nearest objective and shoots the first target."""

    def __init__(self, exe, folder, *options, rolls=0):
        self.open([str(exe), str(folder / "units.txt"), str(folder / "armies.txt"), *options])
        self.rolls = rolls            # dice rolls answered so far: the faces depend only on this
        self.setup = self.read()
        assert self.setup["t"] == "setup", self.setup
        self.side = {u["id"]: u["side"] for u in self.setup["units"]}
        self.state = None
        self.seen = []                # every message
        self.tries = {}               # question -> answers tried, until one is accepted
        self.asks = 0
        self.refused = False
        self.on_ask = None            # called with the question; may return a line to send instead ("": nothing)

    def open(self, command):
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")

    def close(self):
        self.proc.stdin.close()
        assert self.proc.wait(timeout=30) == 0

    def read(self):
        line = self.proc.stdout.readline()
        assert line, "the referee stopped: " + str(self.proc.poll())
        return json.loads(line)

    def send(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def faces(self, count):
        self.rolls += 1
        digest = hashlib.sha256(f"roll {self.rolls}".encode()).digest()
        return [digest[k % 32] % 6 + 1 for k in range(count)]

    def answer(self, q):
        key = json.dumps(q, sort_keys=True)
        tried = self.tries.setdefault(key, 0)
        self.tries[key] += 1
        what = q["what"]
        if what == "activate_unit" and q["delay"]:
            return "delay 999" if tried == 0 else f"delay {q['delay'][0]}"
        if what in ("deploy_unit", "activate_unit"):
            return f"unit {q['units'][0]}"
        if what in ("ambush", "scout", "strike_back", "leave", "withdraw"):
            return "perhaps" if tried == 0 else "yes"
        if what in ("load", "redeploy", "activate_again", "coordinate"):
            if what == "load" and len(q["units"]) < 5:
                return "none"
            return "unit 999" if tried == 0 else f"unit {q['units'][0]}"
        if what in ("arrive", "return", "vanguard"):
            if tried == 0:
                return "at 36 500"
            if tried == 60 or (what == "arrive" and self.state["round"] == 2 and tried == 1):
                return "none"                           # waits for the next round
            if what == "vanguard":
                me = next(u for u in self.state["units"] if u["id"] == q["unit"])
                return f"at {me['x'] + 1 + tried % 7} {me['y']}"
            return f"at {3 + (8 * tried + tried // 54) % 66} {4 + 8 * (tried // 9 % 6)}"
        if what in ("spawn", "split"):
            if tried > 24:
                return "none"
            x, y = q["at"]
            assert 0 < q["reach"][0] <= q["reach"][1] < 8 and next(u for u in self.state["units"] if u["id"] == q["unit"])["where"] == "unborn"
            return "nowhere" if tried == 0 else f"at {x + 9 * math.cos(tried)} {y + 9 * math.sin(tried)}"
        if what == "deploy_spot":
            side = self.side[q["unit"]]
            if tried == 0:
                return "at 36 24"                       # the middle of the table: not allowed
            x = 6 + 9 * ((tried - 1) % 8)
            y = 4 + 3 * ((tried - 1) // 8)
            return f"at {x} {48 - y if side else y}"
        if what == "order":
            me = next(u for u in self.state["units"] if u["id"] == q["unit"])
            if q["carried"]:
                return "stay" if self.state["round"] < 2 else ("advance 36 24", "hold", "stay")[min(tried, 2)]
            assert not q.get("aircraft") or (q["reach"][0] >= 30 and q["reach"][1:] == [0, 0] and not q["free"] and not q["board"]), q
            if tried == 0 and q["cast"]:
                return "cast"
            if tried == 0 and q["board"]:
                return f"board {q['board'][0]}"
            if tried == 0 and q["free"]:
                return "hold 36 24"
            if tried == 0:
                return "charge 999"                     # no such unit
            if tried == 1:
                o = min(self.setup["objectives"], key=lambda o: math.dist(o, (me["x"], me["y"])))
                return f"advance {o[0]} {o[1]}"
            return "hold"
        if what == "targets":
            return "shoot 999" if tried == 0 else f"shoot {q['units'][0]}"
        raise AssertionError(q)

    def play(self):
        """Runs until the game ends. Returns the end message."""
        while True:
            m = self.read()
            self.seen.append(m)
            if m["t"] == "refused":
                self.refused = True
            elif m["t"] == "state":
                self.state = m
                for u in m["units"]:
                    if u["where"] == "table":
                        assert 0 <= u["x"] <= 72 and 0 <= u["y"] <= 48, u
            elif m["t"] == "roll":
                assert m["n"] > 0 and m["why"] in ("hit", "block", "test", "roll"), m
                self.send("dice " + " ".join(map(str, self.faces(m["n"]))))
            elif m["t"] == "ask":
                self.asks += 1
                if not self.refused:
                    self.tries.clear()                  # a new question
                self.refused = False
                line = self.on_ask(m) if self.on_ask else None
                self.send(self.answer(m) if line is None else line)
            elif m["t"] == "end":
                self.close()
                return m


def check_labels(seen):
    """Every roll says who rolls and what the dice do. Returns the rules named."""
    rules = set()
    for m in seen:
        if m["t"] != "roll":
            continue
        assert "unit" in m or m.get("rule") == "Who goes first", m
        assert ("weapon" in m) if "rule" not in m else m["rule"], m
        assert m["why"] not in ("test", "roll") or m["does"], m
        assert (m["need"] > 0) == (m["why"] != "roll"), m
        assert 1 <= m.get("die", 1) <= m.get("of", 1), m
        rules.add(m.get("rule"))
    return rules


def main():
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        write_armies(tmp)
        table = tmp / "table.txt"
        table.write_text("# a small fixed table\n"
                         "terrain ruin sight,cover 30 20 42 28\n"
                         "terrain swamp difficult 10 18 20 26\n"
                         "terrain mines dangerous 52 20 58 26\n"
                         "objective 15 24\nobjective 36 17\nobjective 60 30\n")
        options = ("--human", "a", "--dice", "outside", "--table", table, "--seed", "5")
        options = tuple(map(str, options))

        # 1. A whole game, saved on the way.
        save = tmp / "game.save"
        first = StandIn(exe, tmp, *options)
        assert len(first.setup["terrain"]) == 3 and len(first.setup["objectives"]) == 3
        assert first.setup["terrain"][0]["sight"] is True and first.setup["rounds"] == 4

        def save_once(q):
            if q["what"] == "activate_unit" and first.asks > 25 and not save.exists():
                first.send(f"save {save}")
                assert first.read()["t"] == "saved"
                assert first.read()["t"] == "state" and first.read() == q      # asked again
                first.rolls_at_save = first.rolls
            return None
        first.on_ask = save_once
        end = first.play()
        kinds = [m["t"] for m in first.seen]
        why = {m["why"] for m in first.seen if m["t"] == "roll"}
        # A roll for a weapon names it, with what the weapon does and how many models use it.
        named = [m for m in first.seen if m["t"] == "roll" and "weapon" in m]
        assert named and all(m["why"] in ("hit", "block") and m["carried"] > 0 and "A" in m["profile"] for m in named), named[:3]
        assert any('"' in m["profile"] for m in named) and any("(" in m["profile"] for m in named), named[:5]
        print("a roll:", json.dumps(named[0]))
        assert {"Who goes first", "Morale Test"} <= check_labels(first.seen)
        refused = [m["why"] for m in first.seen if m["t"] == "refused"]
        assert save.exists(), "the game was too short to save"
        assert {"hit", "block"} <= why, why
        assert any("deployment zone" in r for r in refused), refused
        assert any("not an enemy unit" in r for r in refused), refused
        assert any("can't shoot at that" in r for r in refused), refused
        assert kinds.count("say") > 20 and sum(end["objectives"]) <= 3
        asked = {m["what"] for m in first.seen if m["t"] == "ask"}
        assert asked == {"deploy_unit", "deploy_spot", "activate_unit", "order", "targets"}, asked
        final = [m for m in first.seen if m["t"] == "state"][-1]

        # 2. Resumed from the save, with the same dice from there on: the same end.
        again = StandIn(exe, tmp, *options, "--resume", str(save), rolls=first.rolls_at_save)
        assert again.play() == end
        assert [m for m in again.seen if m["t"] == "state"][-1] == final

        # 3. Undo: nothing to take back at the very start; later it goes back to an earlier question.
        third = StandIn(exe, tmp, *options)
        undone = []

        def undo(q):
            if third.asks == 1:
                third.send("undo")
                assert third.read()["t"] == "refused"
                assert third.read()["t"] == "state" and third.read() == q
            if q["what"] == "activate_unit" and third.asks > 30 and not undone:
                before = third.asks
                third.send("undo")
                assert third.read()["t"] == "rewound"
                undone.append(before)
                third.tries.clear()
                return ""                               # the next message is the earlier question
            return None
        third.on_ask = undo

        def blank_safe_send(line, send=third.send):
            if line:
                send(line)
        third.send = blank_safe_send
        assert third.play()["t"] == "end" and undone

        # 4. An army with every other choice: each question comes, and nonsense is refused.
        rich = tmp / "rich"
        rich.mkdir()
        write_armies(rich, "choices.txt")
        kinds = {"deploy_unit", "deploy_spot", "activate_unit", "order", "targets", "ambush", "scout", "strike_back", "load",
                 "redeploy", "activate_again", "coordinate", "leave", "withdraw", "arrive", "return", "vanguard",
                 "with cast", "with free", "with board", "with delay"}
        words = {"gets into", "gets out of", "activates again", "is deployed again", "with Vanguard", "arrives at", "returns at", "starts inside", "casts", "coordinates",
                 "uses Delayed Action", "leaves the table", "is withdrawn"}
        for seed in range(1, 21):                       # not every game has everything
            fourth = StandIn(exe, rich, "--human", "a", "--dice", "outside", "--table", str(table), "--seed", str(seed))
            assert fourth.play()["t"] == "end"
            check_labels(fourth.seen)
            for m in fourth.seen:
                if m["t"] == "ask":
                    kinds.discard(m["what"])
                    kinds -= {"with " + k for k in ("cast", "free", "board", "delay") if m.get(k)}
                elif m["t"] == "say":
                    words = {w for w in words if w not in m["text"]}
            if not kinds and not words:
                break
        assert not kinds and not words, (kinds, words)

        # 5. Armies whose rules roll dice of their own: each roll names its rule, by the name the unit has for it,
        #    and the unit that rolls it. Wounds are ignored by their owner, never by the attacker.
        ruled = tmp / "ruled"
        ruled.mkdir()
        write_armies(ruled, "rolls.txt")
        missing = {"Regeneration", "Self-Repair", "Plaguebound", "Hazardous", "Bounding", "Impact", "Breath Attack", "Dangerous terrain",
                   "Morale Test", "Fearless", "No Retreat", "Honor Code"}
        has = {"Regeneration": "Riders", "Self-Repair": "Robots", "Plaguebound": "Daemon", "Honor Code": "Robots", "Bounding": "Riders"}
        for seed in range(1, 31):
            fifth = StandIn(exe, ruled, "--human", "a", "--dice", "outside", "--table", str(table), "--seed", str(seed), rolls=1000 * seed)
            assert fifth.play()["t"] == "end"
            missing -= check_labels(fifth.seen)
            names = {u["id"]: u["name"] for u in fifth.setup["units"]}
            for m in fifth.seen:
                if m.get("rule") in has and m["why"] != "block":
                    assert names[m["unit"]] == has[m["rule"]], (m, names[m["unit"]])
                if m.get("rule") == "Regeneration":
                    assert m["need"] == 5 and m["does"] == "ignores the wound", m
                if m.get("rule") == "Hazardous" and m["why"] == "hit":
                    assert m["n"] == 1 and "Hazardous" in m["profile"], m
            if not missing:
                break
        assert not missing, missing

        # 6. Units that Spawn and Split bring: listed from the start, on the table once they are brought.
        brought = tmp / "brought"
        brought.mkdir()
        write_armies(brought, "new_units.txt")
        missing = {"ask spawn", "ask split", "is spawned by", "splits off", "a third unit", "both sides", "the same round"}
        for seed in range(1, 21):
            sixth = StandIn(exe, brought, "--human", "a", "--dice", "outside", "--table", str(table), "--seed", str(seed), rolls=1000 * seed)
            units = sixth.setup["units"]
            by = {u["id"]: u["from"] for u in units if "from" in u}
            assert [u["id"] for u in units] == list(range(len(units))) and min(by) == 8 and len(by) == 10, by
            assert all(units[a]["side"] == units[b]["side"] for a, b in by.items())
            assert sixth.play()["t"] == "end"
            check_labels(sixth.seen)
            before, sides, came = {}, set(), None
            for m in sixth.seen:
                if m["t"] == "ask" and m["what"] in ("spawn", "split"):
                    missing.discard("ask " + m["what"])
                elif m["t"] == "say":
                    missing -= {w for w in missing if w in m["text"]}
                elif m["t"] == "state":
                    for u in m["units"]:
                        old = before.get(u["id"], "unborn")
                        if u["where"] == "unborn":
                            assert old == "unborn" and u["id"] in by and u["models"] == u["wounds"] == 0, u
                        elif old == "unborn" and u["id"] in by and u["where"] == "table":
                            came = (u["id"], m["round"])
                            sides.add(units[u["id"]]["side"])
                            if by[u["id"]] in by:
                                missing.discard("a third unit")
                        if came and came[0] == u["id"] and u["done"] and m["round"] == came[1]:
                            missing.discard("the same round")
                        before[u["id"]] = u["where"]
            if len(sides) == 2:
                missing.discard("both sides")
            if not missing:
                break
        assert not missing, missing

        # 7. Aircraft: may only Advance, with its usual distance and 30" more; the setup says which units they are.
        flying = tmp / "flying"
        flying.mkdir()
        write_armies(flying, "aircraft.txt")
        seventh = StandIn(exe, flying, "--human", "a", "--dice", "outside", "--table", str(table), "--seed", "3", rolls=3000)
        assert [u["id"] for u in seventh.setup["units"] if u.get("aircraft")] == [0, 2, 4]
        assert seventh.play()["t"] == "end"
        asked = [m for m in seventh.seen if m["t"] == "ask" and m["what"] == "order"]
        assert asked and all((m["unit"] in (0, 2)) == (m.get("aircraft") is True) for m in asked)
        assert any(m["t"] == "refused" and "only use Advance" in m["why"] for m in seventh.seen)

        # 8. The AI against itself with dice made here: the same seed gives the same game.
        runs = [subprocess.run([str(exe), str(tmp / "units.txt"), str(tmp / "armies.txt"), "--seed", "9"],
                               capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL) for _ in range(2)]
        assert runs[0].returncode == 0 and runs[0].stdout == runs[1].stdout
        assert json.loads(runs[0].stdout.splitlines()[-1])["t"] == "end"
    print("referee ok")


if __name__ == "__main__":
    main()

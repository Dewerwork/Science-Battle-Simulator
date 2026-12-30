"""Checks the setup of a game in Tabletop Simulator: reading an Army Forge list, the game's
files, the running game with its link to the table, and (where a screen is there) the window.

    python check_play_tts.py <army_referee>
"""
import json
import os
import socket
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import army_forge_list as forge  # noqa: E402
from gui import play  # noqa: E402


def weapon(name, count, attacks, reach=0, rules=()):
    return {"type": "ArmyBookWeapon", "name": name, "count": count, "attacks": attacks, "range": reach,
            "specialRules": [{"name": n, "rating": r} for n, r in rules]}


def rule(name, rating=None, count=None):
    return {"type": "ArmyBookRule", "name": name, "rating": rating, "count": count}


def unit(selection, ident, name, size, cost, quality, defense, rules, loadout, **more):
    return dict({"selectionId": selection, "id": ident, "armyId": "book1", "name": name, "size": size, "cost": cost,
                 "quality": quality, "defense": defense, "rules": [{"name": n, "rating": r} for n, r in rules],
                 "loadout": loadout, "selectedUpgrades": [], "combined": False, "joinToUnit": None}, **more)


def upgrade(unit_id, cost):
    return {"option": {"costs": [{"unitId": "other", "cost": 99}, {"unitId": unit_id, "cost": cost}]}}


def sample_list(name="Test Brothers"):
    """A list in the shape Army Forge serves: a combined unit, a Hero joined to it, a squad where
    one model has a tougher weapon team and two have shields, and a lone vehicle."""
    squad = [weapon("Heavy Rifle", 5, 1, 18, [("AP", 1)]), weapon("Strike", 5, 1)]
    seer = {"type": "ArmyBookItem", "name": "Seer", "count": 1, "content": [rule("Caster", 1)]}
    return {"gameSystem": "gf", "name": name, "listPoints": 1045, "units": [
        unit("s1", "bb", "Battle Brothers", 5, 130, 3, 3, [("Fearless", None)], squad + [seer], combined=True),
        unit("s2", "bb", "Battle Brothers", 5, 130, 3, 3, [("Fearless", None)],
             [weapon("Heavy Rifle", 4, 1, 18, [("AP", 1)]), weapon("Strike", 5, 1), weapon("Flamer", 1, 1, 12, [("Blast", 3), ("Reliable", None)]), seer],
             combined=True, joinToUnit="s1", selectedUpgrades=[upgrade("bb", 5)]),
        unit("h1", "mb", "Master Brother", 1, 80, 3, 3, [("Hero", None), ("Tough", 3), ("Fearless", None)],
             [weapon("Hand Weapon", 1, 3), {"type": "ArmyBookItem", "name": "Jetpack", "count": 1, "content": [rule("Flying")]}],
             joinToUnit="s2", selectedUpgrades=[upgrade("mb", 10)]),
        unit("s3", "sb", "Support Brothers", 3, 150, 4, 4, [("Fearless", None), ("Tough", 3)],
             [weapon("Carbine", 3, 1, 24),
              {"type": "ArmyBookItem", "name": "Weapon Team", "count": 1,
               "content": [rule("Tough", 3), weapon("Heavy Machinegun", 1, 3, 30, [("AP", 1)])]},
              {"type": "ArmyBookItem", "name": "Combat Shield", "count": 2, "content": [rule("Defense", 3)]}]),
        unit("s4", "wk", "Attack Walker", 1, 350, 3, 2, [("Fear", 2), ("Fearless", None), ("Tough", 12)],
             [weapon("Stomp", 1, 4, 0, [("AP", 1)]), weapon("Storm Rifle", 2, 3, 24)],
             selectedUpgrades=[upgrade("wk", 60), upgrade("wk", 0)]),
    ]}


def opener_for(lists):
    """Stands in for the web: answers a list by its id and any army book by a name."""
    class Answer:
        def __init__(self, data): self.data = json.dumps(data).encode()
        def read(self): return self.data
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def opener(request, timeout=0):
        url = request.full_url
        if "/tts?id=" in url:
            return Answer(lists[url.split("id=")[1]])
        return Answer({"name": "Battle Brothers"})
    return opener


def check_lists():
    assert forge.list_id("https://army-forge.onepagerules.com/share?id=ab_C-12&name=My_List") == "ab_C-12"
    assert forge.list_id("  ab_C-12 ") == "ab_C-12"
    for bad in ("", "https://army-forge.onepagerules.com/share?name=x", "hello there"):
        try:
            forge.list_id(bad)
            raise AssertionError("accepted " + bad)
        except forge.ListError:
            pass

    army = forge.read("https://x/share?id=one", opener=opener_for({"one": sample_list()}))
    heads = [("+ " if u["joined"] else "") + u["head"] for u in army["units"]]
    assert heads == [
        "Battle Brothers [10] Q3+ D3+ | 265pts | Fearless, 2x Caster(1)",
        "+ Master Brother [1] Q3+ D3+ | 90pts | Hero, Fearless, Flying, Tough(3)",
        "Support Brothers [3] Q4+ D4+ | 150pts | Fearless, Tough(3), 1x Tough(6), 2x Defense(3)",
        "Attack Walker [1] Q3+ D2+ | 410pts | Fearless, Fear(2), Tough(12)"], heads
    assert army["units"][0]["weapons"] == '9x 18" heavy rifle (A1, AP(1)), 10x strike (A1), 12" flamer (A1, Blast(3), Reliable)'
    assert army["units"][2]["weapons"] == '3x 24" carbine (A1), 30" heavy machinegun (A3, AP(1))'
    assert army["units"][3]["weapons"] == 'stomp (A4, AP(1)), 2x 24" storm rifle (A3)'
    assert army["faction"] == "Battle Brothers" and army["points"] == 915
    assert army["notes"] and "1045" in army["notes"][0]            # the list's own total differs: said, not hidden
    assert forge.as_text(army).startswith("== Battle Brothers, Test Brothers\nBattle Brothers [10]")

    def refused(change, word):
        data = sample_list()
        change(data)
        try:
            forge.convert(data)
            raise AssertionError("accepted a list that cannot be played: " + word)
        except forge.ListError as e:
            assert word in str(e), str(e)
    refused(lambda d: d.update(gameSystem="aof"), "another game")
    refused(lambda d: d["units"][4]["rules"].append({"name": "Aircraft", "rating": None}), "Attack Walker (Aircraft)")
    refused(lambda d: d["units"][3]["rules"].append({"name": "Spawn", "rating": "Spores [5]"}), "Spawn")
    refused(lambda d: d.update(units=[]), "no units")
    return army


def get(port, path):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as answer:
        return json.loads(answer.read().decode())


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def check_game(referee, army, folder):
    table = ROOT / "tts" / "table.txt"
    other = forge.convert(sample_list("The Other Side"), {"book1": "Battle Brothers"})
    setup = play.check_lists(referee, [army, other], table)
    assert len(setup["terrain"]) == 15 and len(setup["objectives"]) == 5
    mine = [u for u in setup["units"] if u["side"] == 0]
    assert [(u["name"], u["models"], u["points"]) for u in mine] == [
        ("Battle Brothers", 11, 355), ("Support Brothers", 3, 150), ("Attack Walker", 1, 410)], mine
    assert mine[0]["hero"] == "Master Brother" and mine[1]["wounds"] == 12
    text = play.describe(army, setup, 0)
    assert "Battle Brothers with Master Brother: 11 models, 355 points" in text and "Note:" in text

    unknown = dict(army["units"][2], head=army["units"][2]["head"] + ", Made Up Rule")
    try:
        play.check_lists(referee, [dict(army, units=[unknown]), other], table)
        raise AssertionError("a rule the simulator does not know was accepted")
    except play.ListError as e:
        assert "cannot play these lists" in str(e) and "Made Up Rule" in str(e), str(e)

    play.remember_list("https://x/share?id=first1", "One", folder)
    play.remember_list("https://x/share?id=second", "Two", folder)
    play.remember_list("https://x/share?id=first1&name=again", "One again", folder)
    assert [d["name"] for d in play.recent_lists(folder)] == ["One again", "Two"]

    game_folder = play.new_game([army, other], ["a", "b"], table, folder)
    assert play.new_game([army, other], ["a", "b"], table, folder) != game_folder     # never over an older game
    assert play.game_info(game_folder)["armies"][1]["name"] == "The Other Side"
    assert play.saved_games(folder) == []

    port = free_port()
    game = play.Game(referee, game_folder, port=port)
    try:
        assert not game.connected()
        try:
            play.Game(referee, game_folder, port=port)
            raise AssertionError("two games on one port")
        except play.ListError as e:
            assert "still running" in str(e)
        first = get(port, "/poll?after=0&wait=5")
        assert game.connected() and first["game"] and first["messages"][0]["t"] == "setup"
        seen, at = list(first["messages"]), first["next"]
        while not any(m["t"] in ("ask", "roll") for m in seen):       # the game waits for the table
            more = get(port, f"/poll?after={at}&wait=5")
            assert more["running"], more["error"]
            seen, at = seen + more["messages"], more["next"]
        assert get(port, "/answer?line=" + urllib.parse.quote(f"save {play.SAVE_NAME}"))["ok"]
        for _ in range(50):
            if (game_folder / play.SAVE_NAME).is_file():
                break
            time.sleep(0.1)
        assert (game_folder / play.SAVE_NAME).is_file(), "the save lands in the game's own folder"
        lines = []
        for _ in range(50):
            news = game.news()
            lines += news["lines"]
            assert news["running"] and news["end"] is None, news
            if "Game saved." in lines:
                break
            time.sleep(0.1)
        assert "Game saved." in lines, lines
    finally:
        game.stop()
    log = (game_folder / play.LOG_NAME).read_text(encoding="utf-8")
    assert '"t":"setup"' in log and f"> save {play.SAVE_NAME}" in log and log.startswith("==="), log[:300]
    assert "Game saved." in (game_folder / play.STORY_NAME).read_text(encoding="utf-8")
    saved = play.saved_games(folder)
    assert [g["folder"] for g in saved] == [game_folder] and "against The Other Side" in play.game_title(saved[0])

    again = play.Game(referee, game_folder, resume=True, port=port)       # the port is free again after a stop
    try:
        second = get(port, "/poll?after=0&wait=5")
        assert second["game"] != first["game"] and second["messages"][0] == first["messages"][0]
    finally:
        again.stop()
    return other


def check_window(referee, army, other, folder):
    """Walks the window through its four pages. Returns False where no window can be shown."""
    try:
        import tkinter as tk
        from gui import play_wizard
        from gui.app import Settings
        root = tk.Tk()
    except Exception as e:  # no tkinter, or no screen
        print("window not checked:", e)
        return False
    root.withdraw()
    settings = Settings(folder / "settings.json")
    settings.build_dir = str(Path(referee).resolve().parent)
    window = play_wizard.PlayWizard(root, settings, folder / "window games")
    play.PORT, port = free_port(), play.PORT
    original = play.Game.__init__.__defaults__
    play.Game.__init__.__defaults__ = (False, play.PORT)

    def wait(until, what, seconds=20):
        end = time.time() + seconds
        while not until():
            assert time.time() < end, "waited too long for: " + what
            root.update()
            time.sleep(0.02)

    try:
        root.update()
        assert window.step == 0 and str(window.next_btn["state"]) == "normal", "the built simulator is found"
        window.go_next()
        assert window.step == 1 and str(window.next_btn["state"]) == "disabled"
        window.check()                                       # no links yet
        assert "both boxes" in window.list_out.get("1.0", "end")
        window.link_vars[0].set("https://x/share?id=mine01")
        window.link_vars[1].set("https://x/share?id=tool01")
        lists = {"mine01": army, "tool01": other}
        window.check(fetch=lambda link: lists[forge.list_id(link)])
        wait(lambda: window.armies is not None, "the list check")
        shown = window.list_out.get("1.0", "end")
        assert "Both lists can be played" in shown and "Attack Walker: 1 models, 410 points" in shown
        assert str(window.next_btn["state"]) == "normal"
        window.link_vars[1].set("https://x/share?id=other1")  # a changed link has to be checked again
        assert str(window.next_btn["state"]) == "disabled"
        window.link_vars[1].set("https://x/share?id=tool01")
        window.go_next()
        window.copy_script()
        assert root.clipboard_get() == play.table_script() and "Copied" in window.copied["text"]
        # The table save goes where Tabletop Simulator keeps its saves, and replaces only itself.
        saves = folder / "My Games" / "Tabletop Simulator" / "Saves"
        saves.mkdir(parents=True)
        (saves / "TS_Save_7.json").write_text('{"SaveName": "Someone else\'s", "ObjectStates": []}', encoding="utf-8")
        found = play.make_tts_save.saves_folders
        play.make_tts_save.saves_folders = lambda: [saves]
        try:
            window.write_table()
            window.write_table()
        finally:
            play.make_tts_save.saves_folders = found
        assert sorted(f.name for f in saves.iterdir()) == ["TS_Save_7.json", "TS_Save_8.json"], list(saves.iterdir())
        save = json.loads((saves / "TS_Save_8.json").read_text(encoding="utf-8"))
        assert save["SaveName"] == "Battle Sim Table" and "LAYOUT = {width = 72" in save["LuaScript"]
        assert "Someone else" in (saves / "TS_Save_7.json").read_text(encoding="utf-8") and "Done" in window.copied["text"]
        window.go_next()
        assert window.step == 3
        window.start()
        assert window.game is not None and str(window.back_btn["state"]) == "disabled"
        wait(lambda: "Waiting for Tabletop Simulator" in window.lamp["text"], "the waiting lamp")
        get(play.PORT, "/poll?after=0&wait=2")               # the table asks
        wait(lambda: "Connected" in window.lamp["text"], "the connected lamp")
        get(play.PORT, "/answer?line=" + urllib.parse.quote(f"save {play.SAVE_NAME}"))
        wait(lambda: "Game saved." in window.game_out.content(), "the save in the log")
        window.stop()
        assert window.game is None and len(window.saved) == 1 and str(window.start_btn["state"]) == "normal"
        window.go_back()
        window.go_back()
        window.mode.set("saved")
        window._mode_changed()
        assert str(window.next_btn["state"]) == "disabled"
        window.saved_list.selection_set(0)
        window.refresh()
        window.go_next()
        window.go_next()
        window.start()
        assert window.game is not None and "Carrying on the saved game" in window.game_out.content()
        window.stop()
        window.close()
        assert not window.winfo_exists()
    finally:
        play.Game.__init__.__defaults__ = original
        play.PORT = port
        root.destroy()
    return True


def main():
    referee = Path(sys.argv[1]).resolve()
    army = check_lists()
    with tempfile.TemporaryDirectory() as folder:
        other = check_game(referee, army, Path(folder))
        shown = check_window(referee, army, other, Path(folder))
    print("play ok" + ("" if shown else " (without the window)"))


if __name__ == "__main__":
    main()

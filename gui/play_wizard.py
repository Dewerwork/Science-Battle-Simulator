"""Play against the tool in Tabletop Simulator: a window that walks through the setup.

Four steps, each with its own page: the simulator is built, the two Army Forge lists are read
(or a saved game is picked), the table in Tabletop Simulator is prepared, and the game runs.
Nothing has to be typed in a terminal and no file has to be moved by hand. The work itself is
in gui/play.py.

Opened from the app (Home > Play in Tabletop Simulator) or alone with `python -m gui.play_wizard`.
"""
from __future__ import annotations

import queue
import shutil
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, List, Optional

try:
    from . import play
    from .app import Console, Runner, Settings, find_executable, open_path
except ImportError:  # run as a plain script
    import play  # type: ignore
    from app import Console, Runner, Settings, find_executable, open_path  # type: ignore

make_tts_save = play.make_tts_save

STEPS = ["1. Simulator", "2. Armies", "3. Table", "4. Play"]

TABLE_STEPS = """In Tabletop Simulator:

1.  Choose Games, then Save & Load, and load "Battle Sim Table". The table lays itself out:
     the battlefield with its terrain and objectives on a dark floor, and a dark panel that
     says "Battle Sim" at the lower right of the screen.
     (If Tabletop Simulator was already open and the save is not in the list, restart it.)

2.  Bring in both armies, made with Tombola's importer: select an army's models where you
     imported them, press Ctrl+C, load "Battle Sim Table" and press Ctrl+V.
     Put your army on the floor at "YOUR ARMY WAITS HERE" and the tool's army on the other
     long side. The exact spots do not matter: the tool deploys the units.

3.  To keep the armies for next time, save under a new name (Games > Save & Load > Save).
     Press the button above again after every new download of Battle Sim, so that the
     "Battle Sim Table" save has the newest script.

Playing on a table of your own instead: press "Copy the table script", then in Tabletop
Simulator choose Modding > Scripting > Global, replace everything there with Ctrl+V and
press "Save & Play". The terrain is then drawn as lines on your table."""

PLAY_HELP = """How to play, in Tabletop Simulator:

•  The panel at the lower right says what the tool is waiting for.
•  To pick a unit or a spot, hold the pointer over it and press Tab.
•  Your turn: pick one of your units, press Hold, Advance, Rush or Charge, pick the spot or
   the enemy, then press "Move here" or "Apply".
•  The dice are rolled on the table for both sides. The tool takes its own turns.
•  Undo takes the last step back. Explain says why. Save keeps the game for later."""


class PlayWizard(tk.Toplevel):
    def __init__(self, master: tk.Misc, settings: Optional[Settings] = None,
                 games: Optional[Path] = None):
        super().__init__(master)
        self.settings = settings or Settings()
        self.games = games or play.games_folder()
        self.title("Play in Tabletop Simulator")
        self.geometry("860x640")
        self.minsize(760, 560)
        self.runner = Runner()                 # the build
        self.build_steps: List[List[str]] = []
        self.work: "queue.Queue[tuple]" = queue.Queue()   # results of the list check
        self.armies: Optional[List[dict]] = None
        self.checked_links: Optional[List[str]] = None
        self.game: Optional[play.Game] = None
        self.last_folder: Optional[Path] = None
        self.step = 0

        self.header = ttk.Frame(self, padding=(14, 10))
        self.header.pack(fill="x")
        self.step_labels = [ttk.Label(self.header, text=s, padding=(0, 0, 18, 0)) for s in STEPS]
        for label in self.step_labels:
            label.pack(side="left")
        ttk.Separator(self).pack(fill="x")
        self.body = ttk.Frame(self, padding=14)
        self.body.pack(fill="both", expand=True)
        ttk.Separator(self).pack(fill="x")
        bar = ttk.Frame(self, padding=10)
        bar.pack(fill="x")
        self.next_btn = ttk.Button(bar, text="Next", command=self.go_next)
        self.next_btn.pack(side="right")
        self.back_btn = ttk.Button(bar, text="Back", command=self.go_back)
        self.back_btn.pack(side="right", padx=6)
        self.hint = ttk.Label(bar, foreground="#555555")
        self.hint.pack(side="left")

        self.pages = [self._page_simulator(), self._page_armies(), self._page_table(), self._page_play()]
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.show(0)
        self.after(200, self._tick)

    # ------------------------------------------------------------------ frame
    def show(self, step: int) -> None:
        self.pages[self.step].pack_forget()
        self.step = step
        self.pages[step].pack(fill="both", expand=True)
        for i, label in enumerate(self.step_labels):
            label.configure(font=("TkDefaultFont", 10, "bold" if i == step else "normal"),
                            foreground="#000000" if i <= step else "#888888")
        self.refresh()

    def refresh(self) -> None:
        """Which buttons can be pressed now, and the line that says why not."""
        ready, why = self.ready()
        playing = self.game is not None
        self.back_btn.configure(state="normal" if self.step > 0 and not playing else "disabled")
        last = self.step == len(STEPS) - 1
        self.next_btn.configure(state="disabled" if last or not ready else "normal")
        self.hint.configure(text=why)
        if self.step == 0:
            self._refresh_simulator()

    def ready(self) -> tuple:
        if self.step == 0:
            return (True, "") if self.referee() else (False, "The simulator has to be built first.")
        if self.step == 1:
            if self.mode.get() == "saved":
                return (True, "") if self.saved_pick() else (False, "Pick a saved game.")
            if self.armies and self.checked_links == self.links():
                return True, ""
            return False, 'Paste both links and press "Check lists".'
        return True, ""

    def go_next(self) -> None:
        if self.ready()[0] and self.step < len(STEPS) - 1:
            self.show(self.step + 1)

    def go_back(self) -> None:
        if self.step > 0 and self.game is None:
            self.show(self.step - 1)

    def referee(self) -> Optional[Path]:
        return find_executable(self.settings, "army_referee")

    def table_file(self) -> Path:
        return self.settings.root / "tts" / "table.txt"

    # ------------------------------------------------------------------ 1. simulator
    def _page_simulator(self) -> ttk.Frame:
        page = ttk.Frame(self.body)
        ttk.Label(page, text="The simulator", style="Title.TLabel").pack(anchor="w")
        ttk.Label(page, justify="left", wraplength=800, text=(
            "The tool plays the game with a program that is built once on this computer. "
            "After a new download it has to be built again.")).pack(anchor="w", pady=(6, 10))
        self.sim_state = ttk.Label(page, justify="left", wraplength=800)
        self.sim_state.pack(anchor="w")
        self.build_btn = ttk.Button(page, text="Build it now", command=self.build)
        self.build_btn.pack(anchor="w", pady=8)
        self.build_out = Console(page)
        self.build_out.pack(fill="both", expand=True)
        return page

    def _refresh_simulator(self) -> None:
        exe = self.referee()
        if self.runner.running:
            self.sim_state.configure(text="Building. This takes a few minutes the first time…", foreground="#000000")
            self.build_btn.configure(state="disabled")
        elif exe:
            self.sim_state.configure(text=f"✔  Ready: {exe}", foreground="#1a7f37")
            self.build_btn.configure(state="normal", text="Build again")
        elif shutil.which("cmake") is None:
            self.sim_state.configure(foreground="#b3261e", text=(
                "✘  CMake was not found on this computer, so the simulator cannot be built. "
                "Install CMake and a C++ compiler (as for the other tools of this app), then open this window again."))
            self.build_btn.configure(state="disabled")
        else:
            self.sim_state.configure(text="✘  Not built yet. Press the button below.", foreground="#b3261e")
            self.build_btn.configure(state="normal", text="Build it now")

    def build(self) -> None:
        if self.runner.running:
            return
        build = self.settings.build_path()
        self.build_steps = []
        if not (build / "CMakeCache.txt").is_file():
            self.build_steps.append(["cmake", "-S", ".", "-B", str(build), "-DCMAKE_BUILD_TYPE=Release"])
        self.build_steps.append(["cmake", "--build", str(build), "--config", "Release", "--target", "army_referee", "-j", "8"])
        self.build_out.clear()
        self._next_build_step()

    def _next_build_step(self) -> None:
        argv = self.build_steps.pop(0)
        self.build_out.write("> " + " ".join(argv) + "\n", "cmd")
        try:
            self.runner.start(argv, self.settings.root)
        except OSError as e:
            self.build_steps = []
            self.build_out.write(f"Could not start: {e}\n", "err")
        self.refresh()

    def _pump_build(self) -> None:
        while True:
            try:
                kind, value = self.runner.out.get_nowait()
            except queue.Empty:
                return
            if kind == "data":
                self.build_out.write(value)
            elif value == 0 and self.build_steps:
                self._next_build_step()
            else:
                self.build_steps = []
                self.build_out.write("Built.\n" if value == 0 else f"The build stopped with an error (code {value}).\n",
                                     "ok" if value == 0 else "err")
                self.refresh()

    # ------------------------------------------------------------------ 2. armies
    def _page_armies(self) -> ttk.Frame:
        page = ttk.Frame(self.body)
        ttk.Label(page, text="The armies", style="Title.TLabel").pack(anchor="w")
        self.mode = tk.StringVar(value="new")
        ttk.Radiobutton(page, text="New game", variable=self.mode, value="new", command=self._mode_changed).pack(anchor="w", pady=(8, 0))
        self.new_box = ttk.Frame(page, padding=(22, 4, 0, 0))
        self.new_box.pack(fill="x")
        ttk.Label(self.new_box, justify="left", wraplength=780, text=(
            'In Army Forge open each list, choose "Share as link" and paste the link here. '
            "Use the same two lists you import into Tabletop Simulator.")).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        recent = [d["link"] for d in play.recent_lists(self.games)]
        self.link_vars = [tk.StringVar(), tk.StringVar()]
        for row, (text, var) in enumerate(zip(("Your army", "The tool's army"), self.link_vars), 1):
            ttk.Label(self.new_box, text=text).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=3)
            box = ttk.Combobox(self.new_box, textvariable=var, values=recent)
            box.grid(row=row, column=1, sticky="ew", pady=3)
            var.trace_add("write", lambda *_: self.refresh())
        self.new_box.columnconfigure(1, weight=1)
        self.check_btn = ttk.Button(self.new_box, text="Check lists", command=self.check)
        self.check_btn.grid(row=3, column=1, sticky="w", pady=6)

        ttk.Radiobutton(page, text="Continue a saved game", variable=self.mode, value="saved", command=self._mode_changed).pack(anchor="w", pady=(8, 0))
        self.saved_box = ttk.Frame(page, padding=(22, 4, 0, 0))
        self.saved_box.pack(fill="x")
        self.saved = play.saved_games(self.games)
        self.saved_list = tk.Listbox(self.saved_box, height=4, exportselection=False)
        for g in self.saved:
            self.saved_list.insert("end", play.game_title(g))
        if not self.saved:
            self.saved_list.insert("end", "No saved games yet. The Save button on the table makes one.")
        self.saved_list.pack(fill="x")
        self.saved_list.bind("<<ListboxSelect>>", lambda _e: self.refresh())

        self.list_out = tk.Text(page, height=10, wrap="word", state="disabled", background="#f6f6f6", relief="flat")
        self.list_out.pack(fill="both", expand=True, pady=(8, 0))
        self.list_out.tag_configure("err", foreground="#b3261e")
        self._mode_changed()
        return page

    def _mode_changed(self) -> None:
        new = self.mode.get() == "new"
        for child in self.new_box.winfo_children():
            if isinstance(child, (ttk.Combobox, ttk.Button)):
                child.configure(state="normal" if new else "disabled")
        self.saved_list.configure(state="normal" if not new and self.saved else "disabled")
        if hasattr(self, "hint"):
            self.refresh()

    def links(self) -> List[str]:
        return [v.get().strip() for v in self.link_vars]

    def saved_pick(self) -> Optional[dict]:
        chosen = self.saved_list.curselection()
        return self.saved[chosen[0]] if chosen and self.saved else None

    def say_lists(self, text: str, error: bool = False) -> None:
        self.list_out.configure(state="normal")
        self.list_out.delete("1.0", "end")
        self.list_out.insert("end", text, "err" if error else ())
        self.list_out.configure(state="disabled")

    def check(self, fetch: Callable[[str], dict] = play.army_forge_list.read) -> None:
        links = self.links()
        if not all(links):
            self.say_lists("Paste a link in both boxes first.", True)
            return
        referee, table = self.referee(), self.table_file()
        self.check_btn.configure(state="disabled")
        self.say_lists("Reading the lists from Army Forge…")

        def work() -> None:
            try:
                armies = [fetch(link) for link in links]
                setup = play.check_lists(referee, armies, table)
                self.work.put(("lists", links, armies, setup))
            except play.ListError as e:
                self.work.put(("error", str(e)))
            except Exception as e:  # a bug must not leave the window waiting forever
                self.work.put(("error", f"Something went wrong while reading the lists: {e!r}"))

        threading.Thread(target=work, daemon=True).start()

    def _pump_work(self) -> None:
        try:
            result = self.work.get_nowait()
        except queue.Empty:
            return
        self.check_btn.configure(state="normal" if self.mode.get() == "new" else "disabled")
        if result[0] == "error":
            self.armies = None
            self.say_lists(result[1], True)
        else:
            _, links, armies, setup = result
            self.armies, self.checked_links = armies, links
            for link, army in zip(links, armies):
                play.remember_list(link, army["name"], self.games)
            self.say_lists("Both lists can be played. This is how the tool read them:\n\n"
                           "YOU:  " + play.describe(armies[0], setup, 0) + "\n\n"
                           "THE TOOL:  " + play.describe(armies[1], setup, 1))
        self.refresh()

    # ------------------------------------------------------------------ 3. table
    def _page_table(self) -> ttk.Frame:
        page = ttk.Frame(self.body)
        ttk.Label(page, text="The table in Tabletop Simulator", style="Title.TLabel").pack(anchor="w")
        row = ttk.Frame(page)
        row.pack(anchor="w", pady=10)
        ttk.Button(row, text="Put the Battle Sim table into Tabletop Simulator", style="Accent.TButton",
                   command=self.write_table).pack(side="left")
        ttk.Button(row, text="Copy the table script", command=self.copy_script).pack(side="left", padx=8)
        self.copied = ttk.Label(page, foreground="#1a7f37", wraplength=760, justify="left")
        self.copied.pack(anchor="w", pady=(0, 8))
        ttk.Label(page, text=TABLE_STEPS, justify="left").pack(anchor="w")
        return page

    def write_table(self) -> None:
        """Writes the Battle Sim table save where Tabletop Simulator keeps its saves."""
        folders = make_tts_save.saves_folders()
        folder = folders[0] if folders else None
        if folder is None:
            messagebox.showinfo("Battle Sim table", "Tabletop Simulator's Saves folder was not found.\n\n"
                                "Choose it in the next window. It is usually Documents > My Games > "
                                "Tabletop Simulator > Saves.", parent=self)
            chosen = filedialog.askdirectory(parent=self, title="Tabletop Simulator's Saves folder")
            if not chosen:
                return
            folder = Path(chosen)
        try:
            path = make_tts_save.write_save(folder=folder, root=self.settings.root)
        except (OSError, ValueError) as e:
            messagebox.showerror("Battle Sim table", f"The table could not be written: {e}", parent=self)
            return
        self.copied.configure(text=f'✔  Done. Load "{make_tts_save.SAVE_NAME}" in Tabletop Simulator (step 1 below).  File: {path}')

    def copy_script(self) -> None:
        try:
            script = play.table_script(self.settings.root)
        except OSError as e:
            messagebox.showerror("Table script", f"The script could not be read: {e}", parent=self)
            return
        self.clipboard_clear()
        self.clipboard_append(script)
        self.update()                       # keeps the clipboard after the window closes
        self.copied.configure(text="✔  Copied. Paste it into your own table as the last lines below say.")

    # ------------------------------------------------------------------ 4. play
    def _page_play(self) -> ttk.Frame:
        page = ttk.Frame(self.body)
        ttk.Label(page, text="Play", style="Title.TLabel").pack(anchor="w")
        row = ttk.Frame(page)
        row.pack(anchor="w", pady=8)
        self.start_btn = ttk.Button(row, text="Start the game", style="Accent.TButton", command=self.start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(row, text="Stop the game", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        self.folder_btn = ttk.Button(row, text="Open the game's folder", command=self.open_folder, state="disabled")
        self.folder_btn.pack(side="left")
        ttk.Label(row, text="  Holds game_story.txt and game_log.txt.",
                  foreground="#555555").pack(side="left")
        self.lamp = tk.Label(page, text="Not started", anchor="w", justify="left", padx=10, pady=6, background="#dddddd")
        self.lamp.pack(fill="x")
        ttk.Label(page, text=PLAY_HELP, justify="left").pack(anchor="w", pady=8)
        self.game_out = Console(page)
        self.game_out.pack(fill="both", expand=True)
        return page

    def start(self) -> None:
        if self.game is not None:
            return
        try:
            referee = self.referee()
            if referee is None:
                raise play.ListError("The simulator is not built. Go back to step 1.")
            if self.mode.get() == "saved":
                picked = self.saved_pick()
                if picked is None:
                    raise play.ListError("Go back to step 2 and pick a saved game.")
                folder, resume = picked["folder"], True
            else:
                if not self.armies:
                    raise play.ListError("Go back to step 2 and check the lists.")
                folder, resume = play.new_game(self.armies, self.checked_links or [], self.table_file(), self.games), False
            self.game = play.Game(referee, folder, resume)
            self.last_folder = folder
        except (play.ListError, OSError) as e:
            messagebox.showerror("Start the game", str(e), parent=self)
            return
        self.game_out.clear()
        self.game_out.write(("Carrying on the saved game" if resume else "New game") + f" in {folder}\n", "cmd")
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.folder_btn.configure(state="normal")
        self.refresh()

    def stop(self) -> None:
        if self.game is None:
            return
        self.game.stop()
        self.game = None
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.lamp.configure(text="Stopped", background="#dddddd")
        self.saved = play.saved_games(self.games)       # a save made in this game can be picked now
        self.saved_list.configure(state="normal")
        self.saved_list.delete(0, "end")
        for g in self.saved:
            self.saved_list.insert("end", play.game_title(g))
        self._mode_changed()

    def open_folder(self) -> None:
        if self.last_folder is not None:
            open_path(self.last_folder)

    def _pump_game(self) -> None:
        if self.game is None:
            return
        news = self.game.news()
        for line in news["lines"]:
            self.game_out.write(line + "\n")
        if news["end"]:
            held = news["end"].get("objectives", [0, 0])
            winner = news["end"].get("winner", -1)
            result = "You win" if winner == 0 else "The tool wins" if winner == 1 else "A draw"
            self.game_out.write(f"The game is over. {result}: you hold {held[0]} objectives, the tool {held[1]}.\n", "ok")
            self.lamp.configure(text=f"The game is over. {result}.", background="#cfe8ff")
        elif not news["running"]:
            if news["error"]:
                self.game_out.write("The simulator stopped: " + news["error"] + "\n", "err")
            if "over" not in self.lamp.cget("text"):
                self.lamp.configure(text="The simulator stopped. Press Stop, then start again.", background="#f4c7c3")
        elif self.game.connected():
            self.lamp.configure(text="✔  Connected to Tabletop Simulator. Play on the table.", background="#c8e6c9")
        else:
            self.lamp.configure(background="#ffe9a8", text=(
                "Waiting for Tabletop Simulator… Load the table with the script (step 3). It connects by itself.\n"
                "If it stays like this: Tabletop Simulator has to allow the table's script to reach this computer "
                "(its Network Access setting). The first line of the panel on the table says why it cannot connect."))

    # ------------------------------------------------------------------ housekeeping
    def _tick(self) -> None:
        self._pump_build()
        self._pump_work()
        self._pump_game()
        self.after(200, self._tick)

    def close(self) -> None:
        if self.game is not None and not messagebox.askyesno(
                "Close", "A game is running. Closing this window stops it. Close anyway?", parent=self):
            return
        if self.game is not None:
            self.game.stop()
        self.runner.stop()
        self.destroy()


def main() -> None:
    root = tk.Tk()
    root.withdraw()
    st = ttk.Style(root)
    st.configure("Title.TLabel", font=("TkDefaultFont", 14, "bold"))
    st.configure("Accent.TButton", font=("TkDefaultFont", 10, "bold"))
    window = PlayWizard(root)
    window.bind("<Destroy>", lambda e: root.destroy() if e.widget is window else None)
    root.mainloop()


if __name__ == "__main__":
    main()

"""Tkinter front end for the Science Battle Simulator tool chain.

Every tool in gui/tools.py gets a form. Filling it in builds the same command
line you would type yourself; Run starts it in the background and streams its
output into the panel underneath. Tools keep running while you look at others.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List, Optional

try:
    from . import tools as T
except ImportError:  # run as a plain script
    import tools as T  # type: ignore

IS_WINDOWS = sys.platform.startswith("win")
REPO_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = Path.home() / ".battle_sim_gui.json"
EXE_SUBDIRS = ["", "Release", "RelWithDebInfo", "Debug", "MinSizeRel"]


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

class Settings:
    def __init__(self, path: Path = SETTINGS_PATH):
        self.path = path
        self.repo_root = str(REPO_ROOT)
        self.build_dir = "build"
        self.python = sys.executable or "python"
        self.forms: Dict[str, Dict[str, object]] = {}
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        # Run from the folder the GUI was started from. A saved folder only wins if it
        # was chosen in Settings: otherwise a fresh download would keep running the
        # scripts of an older copy that was used first.
        root = data.get("repo_root")
        if data.get("repo_root_custom") and root and Path(root).is_dir():
            self.repo_root = root
        self.build_dir = data.get("build_dir", self.build_dir)
        py = data.get("python")
        if py and (Path(py).exists() or shutil.which(py)):
            self.python = py
        self.forms = data.get("forms", {})

    def save(self) -> None:
        custom = Path(self.repo_root).resolve() != REPO_ROOT
        data = {"repo_root": self.repo_root, "repo_root_custom": custom,
                "build_dir": self.build_dir,
                "python": self.python, "forms": self.forms}
        try:
            self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError:
            pass

    @property
    def root(self) -> Path:
        return Path(self.repo_root)

    def build_path(self) -> Path:
        p = Path(self.build_dir)
        return p if p.is_absolute() else self.root / p


def find_executable(settings: Settings, name: str) -> Optional[Path]:
    """Locate a compiled simulator executable in the build tree."""
    # Settings' build folder first, then the folder the Build form last used,
    # then the repository itself (a build configured with build directory ".").
    bases = [settings.build_path()]
    form_dir = str(settings.forms.get("cmake_build", {}).get("build_dir", "") or "").strip()
    if form_dir:
        p = Path(form_dir)
        bases.append(p if p.is_absolute() else settings.root / p)
    bases.append(settings.root)
    names = [name + ".exe", name] if IS_WINDOWS else [name, name + ".exe"]
    for build in bases:
        for sub in EXE_SUBDIRS:
            for n in names:
                cand = build / sub / n if sub else build / n
                if cand.is_file():
                    return cand
    return None


def program_argv(settings: Settings, tool: T.Tool) -> List[str]:
    """The command that starts a tool, before any of its arguments."""
    if tool.kind == T.EXE:
        exe = find_executable(settings, tool.program)
        if exe is None:
            raise T.FormError(
                f"{tool.program} has not been built yet. Open '1. Build & test', run "
                f"'Configure build' then 'Build simulator' (or check the build folder "
                f"in Settings).")
        return [str(exe)]
    if tool.kind == T.SCRIPT:
        return [settings.python, "-u", str(settings.root / tool.program)]
    if tool.kind == T.MODULE:
        return [settings.python, "-m", tool.program]
    if shutil.which(tool.program) is None:
        raise T.FormError(f"'{tool.program}' was not found on PATH. Install it first.")
    return [tool.program]


def resolve_command(settings: Settings, tool: T.Tool, values: Dict[str, object]) -> List[str]:
    """Full argv for a tool. Raises FormError with a readable message."""
    if tool.cwd:
        # The tool runs from a sub folder, so make repo-relative paths absolute.
        values = dict(values)
        for f in tool.fields:
            v = str(values.get(f.name, "") or "").strip()
            if f.kind in (T.FILE, T.SAVE, T.DIR) and v and not Path(v).is_absolute():
                values[f.name] = str(settings.root / v)
    args = T.build_args(tool, values)
    if tool.id in ("analysis_suite", "screening_report") and "--analyzer" not in args:
        # The script only looks in <repo>/build; hand it the build the GUI uses.
        exe = find_executable(settings, "analyze_results")
        if exe is not None:
            args += ["--analyzer", str(exe)]
    return program_argv(settings, tool) + args


def open_path(path: Path) -> None:
    if IS_WINDOWS:
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


# ---------------------------------------------------------------------------
# Process runner
# ---------------------------------------------------------------------------

class Runner:
    """Runs one process and hands its output to the UI thread via a queue."""

    def __init__(self) -> None:
        self.proc: Optional[subprocess.Popen] = None
        self.out: "queue.Queue[tuple]" = queue.Queue()
        self.started = 0.0

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, argv: List[str], cwd: Path) -> None:
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        kw = {}
        if IS_WINDOWS:
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | \
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        self.proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
        self.started = time.time()
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()

    def _pump(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        fd = proc.stdout.fileno()
        while True:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            self.out.put(("data", chunk.decode("utf-8", errors="replace")))
        code = proc.wait()
        self.out.put(("exit", code))

    def stop(self) -> None:
        if self.running:
            assert self.proc is not None
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()


# ---------------------------------------------------------------------------
# Widgets
# ---------------------------------------------------------------------------

class Console(ttk.Frame):
    """Read-only output panel that understands carriage-return progress lines."""

    MAX_LINES = 20000

    def __init__(self, master: tk.Misc):
        super().__init__(master)
        self.text = tk.Text(self, wrap="none", height=12, font=("Consolas", 10)
                            if IS_WINDOWS else "TkFixedFont",
                            background="#1e1e1e", foreground="#d4d4d4",
                            insertbackground="#d4d4d4")
        ys = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        xs = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=ys.set, xscrollcommand=xs.set, state="disabled")
        self.text.tag_configure("cmd", foreground="#4fc1ff")
        self.text.tag_configure("ok", foreground="#6a9955")
        self.text.tag_configure("err", foreground="#f48771")
        self.text.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self._cr_pending = False

    def write(self, s: str, tag: Optional[str] = None) -> None:
        t = self.text
        at_end = t.yview()[1] >= 0.999
        t.configure(state="normal")
        s = s.replace("\r\n", "\n")
        parts = s.split("\r")
        for i, part in enumerate(parts):
            if i > 0:
                self._cr_pending = True
            if not part:
                continue
            if self._cr_pending:
                t.delete("end-1c linestart", "end-1c")
                self._cr_pending = False
            t.insert("end", part, tag or ())
        lines = int(t.index("end-1c").split(".")[0])
        if lines > self.MAX_LINES:
            t.delete("1.0", f"{lines - self.MAX_LINES}.0")
        t.configure(state="disabled")
        if at_end:
            t.see("end")

    def clear(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        self._cr_pending = False

    def content(self) -> str:
        return self.text.get("1.0", "end-1c")


class ScrollFrame(ttk.Frame):
    def __init__(self, master: tk.Misc):
        super().__init__(master)
        self.canvas = tk.Canvas(self, highlightthickness=0, height=220)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(
            self._win, width=e.width))
        self.canvas.configure(yscrollcommand=sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        # Mouse wheel scrolls the form while the pointer is over it.
        self.bind("<Enter>", lambda e: self._wheel(True))
        self.bind("<Leave>", lambda e: self._wheel(False))

    def _wheel(self, on: bool) -> None:
        if on:
            self.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(
                int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units"))
            self.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-1, "units"))
            self.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(1, "units"))
        else:
            for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.unbind_all(ev)


class ToolPanel(ttk.Frame):
    """Form + output for one tool."""

    def __init__(self, master: tk.Misc, app: "App", tool: T.Tool):
        super().__init__(master, padding=8)
        self.app, self.tool = app, tool
        self.runner = Runner()
        self.vars: Dict[str, tk.Variable] = {}
        self.list_widgets: Dict[str, tk.Text] = {}
        self.rows: Dict[str, List[tk.Widget]] = {}
        self._build()
        self._load_values()
        self._refresh_visibility()
        self._update_preview()

    # ---------------------------------------------------------------- layout
    def _build(self) -> None:
        t = self.tool
        head = ttk.Frame(self)
        head.pack(fill="x")
        ttk.Label(head, text=t.title, style="Title.TLabel").pack(anchor="w")
        if t.description:
            ttk.Label(head, text=t.description, wraplength=760, justify="left",
                      foreground="#555").pack(anchor="w", pady=(2, 6))

        panes = ttk.PanedWindow(self, orient="vertical")
        panes.pack(fill="both", expand=True)

        top = ttk.Frame(panes)
        panes.add(top, weight=2)
        sf = ScrollFrame(top)
        sf.pack(fill="both", expand=True)
        form = sf.inner
        form.columnconfigure(1, weight=1)

        r = 0
        for f in t.fields:
            r = self._add_field(form, r, f)
        # free-form extra arguments
        lab = ttk.Label(form, text="Extra arguments")
        lab.grid(row=r, column=0, sticky="w", padx=(0, 8), pady=3)
        v = tk.StringVar()
        self.vars["__extra__"] = v
        e = ttk.Entry(form, textvariable=v)
        e.grid(row=r, column=1, sticky="ew", pady=3)
        ttk.Label(form, text="Typed as on a command line", foreground="#777").grid(
            row=r, column=2, columnspan=2, sticky="w", padx=6)
        v.trace_add("write", lambda *_: self._update_preview())

        cmdbar = ttk.Frame(top)
        cmdbar.pack(fill="x", pady=(6, 0))
        self.preview = tk.StringVar()
        ent = ttk.Entry(cmdbar, textvariable=self.preview, state="readonly")
        ent.pack(side="left", fill="x", expand=True)
        ttk.Button(cmdbar, text="Copy", width=6, command=self._copy_cmd).pack(side="left", padx=4)

        btns = ttk.Frame(top)
        btns.pack(fill="x", pady=6)
        self.run_btn = ttk.Button(btns, text="▶ Run", style="Accent.TButton",
                                  command=self.run)
        self.run_btn.pack(side="left")
        self.stop_btn = ttk.Button(btns, text="■ Stop", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=4)
        if t.kind != T.MODULE:
            ttk.Button(btns, text="Tool help", command=self.show_help).pack(side="left", padx=4)
        ttk.Button(btns, text="Reset form", command=self.reset).pack(side="left", padx=4)
        ttk.Button(btns, text="Open folder", command=self.open_folder).pack(side="left", padx=4)
        ttk.Button(btns, text="Save output…", command=self.save_output).pack(side="right")
        ttk.Button(btns, text="Clear output", command=lambda: self.console.clear()).pack(
            side="right", padx=4)
        self.status = ttk.Label(btns, text="", foreground="#555")
        self.status.pack(side="left", padx=10)

        self.console = Console(panes)
        panes.add(self.console, weight=3)

    def _add_field(self, form: ttk.Frame, r: int, f: T.Field) -> int:
        label = f.label + (" *" if f.required else "")
        widgets: List[tk.Widget] = []
        lab = ttk.Label(form, text=label)
        lab.grid(row=r, column=0, sticky="nw" if f.kind == T.LIST else "w",
                 padx=(0, 8), pady=3)
        widgets.append(lab)

        if f.kind == T.FLAG:
            v: tk.Variable = tk.BooleanVar()
            w: tk.Widget = ttk.Checkbutton(form, variable=v)
            w.grid(row=r, column=1, sticky="w", pady=3)
        elif f.kind in (T.CHOICE, T.MODE):
            v = tk.StringVar()
            opts = list(f.modes) if f.kind == T.MODE else list(f.choices)
            w = ttk.Combobox(form, textvariable=v, values=opts, state="readonly")
            w.grid(row=r, column=1, sticky="ew", pady=3)
        elif f.kind == T.LIST:
            v = tk.StringVar()
            w = tk.Text(form, height=3, width=40, font=("TkDefaultFont", 10))
            w.grid(row=r, column=1, sticky="ew", pady=3)
            w.bind("<<Modified>>", lambda e, n=f.name: self._list_changed(n))
            self.list_widgets[f.name] = w
        else:
            v = tk.StringVar()
            w = ttk.Entry(form, textvariable=v)
            w.grid(row=r, column=1, sticky="ew", pady=3)
        widgets.append(w)
        self.vars[f.name] = v
        v.trace_add("write", lambda *_: (self._refresh_visibility(), self._update_preview()))

        side = ttk.Frame(form)
        side.grid(row=r, column=2, sticky="w", padx=4)
        widgets.append(side)
        if f.kind in (T.FILE, T.SAVE, T.DIR):
            ttk.Button(side, text="Browse…", width=8,
                       command=lambda fld=f: self._browse(fld)).pack(side="left")
            if f.kind == T.FILE and f.name == "input" and self.tool.id == "opr_pipeline":
                ttk.Button(side, text="Folder…", width=8,
                           command=lambda fld=f: self._browse(fld, force_dir=True)).pack(
                               side="left", padx=2)
        if f.kind == T.LIST and f.flag == "--from-file":
            ttk.Button(side, text="Add…", width=8,
                       command=lambda fld=f: self._add_files(fld)).pack(side="left")
        if self.tool.id == "army_forge" and f.name == "books":
            ttk.Button(side, text="Pick books…",
                       command=lambda: BookPicker(self)).pack(side="left")
        if f.help:
            hl = ttk.Label(form, text=f.help, foreground="#777", wraplength=300, justify="left")
            hl.grid(row=r, column=3, sticky="w", padx=6)
            widgets.append(hl)
        self.rows[f.name] = widgets
        return r + 1

    # ---------------------------------------------------------------- values
    def values(self) -> Dict[str, object]:
        out: Dict[str, object] = {}
        for name, v in self.vars.items():
            if name in self.list_widgets:
                out[name] = self.list_widgets[name].get("1.0", "end-1c")
            else:
                out[name] = v.get()
        return out

    def set_values(self, vals: Dict[str, object]) -> None:
        for f in self.tool.fields:
            if f.name not in vals:
                continue
            val = vals[f.name]
            if f.kind == T.LIST:
                w = self.list_widgets[f.name]
                w.delete("1.0", "end")
                if isinstance(val, (list, tuple)):
                    val = "\n".join(val)
                w.insert("1.0", str(val or ""))
                w.edit_modified(False)
            elif f.kind == T.FLAG:
                self.vars[f.name].set(bool(val))
            else:
                self.vars[f.name].set("" if val is None else str(val))
        if "__extra__" in vals:
            self.vars["__extra__"].set(str(vals["__extra__"] or ""))
        self._refresh_visibility()
        self._update_preview()

    def _load_values(self) -> None:
        vals = T.default_values(self.tool)
        saved = self.app.settings.forms.get(self.tool.id, {})
        vals.update({k: v for k, v in saved.items() if k in vals or k == "__extra__"})
        self.set_values(vals)

    def remember(self) -> None:
        self.app.settings.forms[self.tool.id] = self.values()

    def reset(self) -> None:
        vals = T.default_values(self.tool)
        vals["__extra__"] = ""
        self.set_values(vals)

    def _list_changed(self, name: str) -> None:
        w = self.list_widgets[name]
        if w.edit_modified():
            w.edit_modified(False)
            self._update_preview()

    def _refresh_visibility(self) -> None:
        vals = self.values()
        for f in self.tool.fields:
            show = T._is_active(f, vals)
            for w in self.rows.get(f.name, []):
                if show:
                    w.grid()
                else:
                    w.grid_remove()

    def _update_preview(self) -> None:
        try:
            argv = resolve_command(self.app.settings, self.tool, self.values())
            self.preview.set(T.format_command(argv))
        except T.FormError as e:
            prog = self.tool.program
            try:
                args = T.format_command(T.build_args(self.tool, self.values()))
                self.preview.set(f"{prog} {args}    [{prog} is not built yet]"
                                 if self.tool.kind == T.EXE else f"{prog} {args}    [{e}]")
            except T.FormError as e2:
                self.preview.set(f"{prog} …    [{e2}]")

    def _copy_cmd(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.preview.get())

    # ---------------------------------------------------------------- browse
    def _rel(self, path: str) -> str:
        try:
            return str(Path(path).resolve().relative_to(self.app.settings.root.resolve()))
        except ValueError:
            return path

    def _initialdir(self, current: str) -> str:
        root = self.app.settings.root
        if current:
            p = Path(current)
            p = p if p.is_absolute() else root / p
            if p.is_dir():
                return str(p)
            if p.parent.is_dir():
                return str(p.parent)
        return str(root)

    def _browse(self, f: T.Field, force_dir: bool = False) -> None:
        cur = self.vars[f.name].get()
        init = self._initialdir(cur)
        ft = list(f.filetypes) or [("All files", "*.*")]
        if f.kind == T.DIR or force_dir:
            path = filedialog.askdirectory(initialdir=init, title=f.label)
        elif f.kind == T.SAVE:
            path = filedialog.asksaveasfilename(initialdir=init, title=f.label, filetypes=ft,
                                                initialfile=Path(cur).name if cur else "")
        else:
            path = filedialog.askopenfilename(initialdir=init, title=f.label, filetypes=ft)
        if path:
            self.vars[f.name].set(self._rel(path))

    def _add_files(self, f: T.Field) -> None:
        paths = filedialog.askopenfilenames(initialdir=str(self.app.settings.root),
                                            title=f.label, filetypes=list(f.filetypes) or
                                            [("JSON files", "*.json"), ("All files", "*.*")])
        w = self.list_widgets[f.name]
        for p in paths:
            existing = w.get("1.0", "end-1c")
            w.insert("end", ("\n" if existing.strip() else "") + self._rel(p))
        self._update_preview()

    def add_list_items(self, name: str, items: List[str]) -> None:
        w = self.list_widgets[name]
        have = {s.strip() for s in w.get("1.0", "end-1c").splitlines() if s.strip()}
        new = [i for i in items if i not in have]
        if new:
            existing = w.get("1.0", "end-1c")
            w.insert("end", ("\n" if existing.strip() else "") + "\n".join(new))
        self._update_preview()

    # ---------------------------------------------------------------- running
    def run(self, argv: Optional[List[str]] = None) -> None:
        if self.runner.running:
            return
        if argv is None:
            try:
                argv = resolve_command(self.app.settings, self.tool, self.values())
            except T.FormError as e:
                messagebox.showerror(self.tool.title, str(e), parent=self)
                return
            self.remember()
            self.app.settings.save()
        cwd = self.app.settings.root / self.tool.cwd if self.tool.cwd else self.app.settings.root
        self.console.write(f"\n$ {T.format_command(argv)}\n", "cmd")
        try:
            self.runner.start(argv, cwd)
        except OSError as e:
            self.console.write(f"Could not start: {e}\n", "err")
            return
        self.run_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.status.configure(text="Running…")
        self.app.set_running(self.tool.id, True)
        self.after(50, self._poll)

    def _poll(self) -> None:
        done = None
        buf = []
        try:
            while True:
                kind, payload = self.runner.out.get_nowait()
                if kind == "data":
                    buf.append(payload)
                else:
                    done = payload
        except queue.Empty:
            pass
        if buf:
            self.console.write("".join(buf))
        if done is None:
            secs = int(time.time() - self.runner.started)
            self.status.configure(text=f"Running… {secs // 60}:{secs % 60:02d}")
            self.after(100, self._poll)
            return
        secs = time.time() - self.runner.started
        ok = done == 0
        self.console.write(
            f"\n[{'finished' if ok else 'exited with code ' + str(done)} in {secs:.1f}s]\n",
            "ok" if ok else "err")
        self.status.configure(text="Finished" if ok else f"Failed (code {done})")
        self.run_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.app.set_running(self.tool.id, False)
        self.app.on_finished(self.tool, ok)

    def stop(self) -> None:
        self.runner.stop()
        self.console.write("\n[stopped by user]\n", "err")

    def show_help(self) -> None:
        t = self.tool
        try:
            prog = program_argv(self.app.settings, t)
        except T.FormError as e:
            messagebox.showerror(t.title, str(e), parent=self)
            return
        self.run(prog + (["--help"] if t.kind == T.COMMAND else list(t.prefix) + ["-h"]))

    def open_folder(self) -> None:
        vals = self.values()
        root = self.app.settings.root
        for name in ("out", "csv", "dir", "manifest"):
            f = next((f for f in self.tool.fields if f.name == name), None)
            if not f or not str(vals.get(name, "")).strip():
                continue
            p = Path(str(vals[name]))
            p = p if p.is_absolute() else root / p
            target = p if p.is_dir() else p.parent
            if target.is_dir():
                open_path(target)
                return
        open_path(root)

    def save_output(self) -> None:
        path = filedialog.asksaveasfilename(
            initialdir=str(self.app.settings.root), defaultextension=".txt",
            initialfile=f"{self.tool.id}_output.txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if path:
            Path(path).write_text(self.console.content(), encoding="utf-8")


class BookPicker(tk.Toplevel):
    """Fetch the Army Forge book list and tick the ones to import."""

    def __init__(self, panel: ToolPanel):
        super().__init__(panel)
        self.panel = panel
        self.title("Pick army books")
        self.geometry("520x560")
        self.transient(panel.winfo_toplevel())
        self.filter = tk.StringVar()
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        ttk.Label(top, text="Filter").pack(side="left")
        ent = ttk.Entry(top, textvariable=self.filter)
        ent.pack(side="left", fill="x", expand=True, padx=6)
        self.filter.trace_add("write", lambda *_: self._fill())
        self.listbox = tk.Listbox(self, selectmode="extended", activestyle="none")
        self.listbox.pack(fill="both", expand=True, padx=8)
        bot = ttk.Frame(self, padding=8)
        bot.pack(fill="x")
        self.msg = ttk.Label(bot, text="Loading the book list from Army Forge…")
        self.msg.pack(side="left")
        ttk.Button(bot, text="Add selected", command=self._add).pack(side="right")
        self.books: List[str] = []
        self.q: "queue.Queue" = queue.Queue()
        threading.Thread(target=self._fetch, daemon=True).start()
        self.after(100, self._wait)

    def _fetch(self) -> None:
        s = self.panel.app.settings
        argv = [s.python, "-u", str(s.root / "scripts/import_army_forge.py"), "--list"]
        try:
            kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if IS_WINDOWS else {}
            res = subprocess.run(argv, cwd=str(s.root), capture_output=True, text=True,
                                 timeout=120, **kw)
            self.q.put((res.returncode, res.stdout, res.stderr))
        except (OSError, subprocess.TimeoutExpired) as e:
            self.q.put((1, "", str(e)))

    def _wait(self) -> None:
        try:
            code, out, err = self.q.get_nowait()
        except queue.Empty:
            self.after(100, self._wait)
            return
        if code != 0:
            self.msg.configure(text="Could not load the list (see output panel).")
            self.panel.console.write(err or out, "err")
            return
        self.books = []
        for line in out.splitlines():
            parts = line.split("  ")
            if len(parts) >= 2 and parts[1].strip():
                self.books.append(parts[1].strip())
        self.msg.configure(text=f"{len(self.books)} books. Ctrl/Shift-click to pick several.")
        self._fill()

    def _fill(self) -> None:
        f = self.filter.get().lower()
        self.listbox.delete(0, "end")
        for b in self.books:
            if f in b.lower():
                self.listbox.insert("end", b)

    def _add(self) -> None:
        picked = [self.listbox.get(i) for i in self.listbox.curselection()]
        self.panel.add_list_items("books", picked)
        self.destroy()


# ---------------------------------------------------------------------------
# Home page and settings
# ---------------------------------------------------------------------------

HOME_TEXT = """\
Every simulator program and script has a form in the list on the left.
Fill in the form, press Run, and the output appears underneath. You can start
a long run, switch to another tool, and come back: it keeps running.

Typical workflow
  1. Build & test        Configure build, then Build simulator (once, and after code changes).
  2. Unit data           Import from Army Forge -> Expand loadouts (opr_pipeline)
                         -> Merge all factions -> optional reduce / extract steps.
  3. Simulate            Quick matchup to try units out; Full batch run, or the four
                         Chunked run steps for very large runs.
  4. Analyze results     Top units, Elo ratings, CSV exports, the SQL query tool.
  5. Rules maintenance   Spreadsheets and reports about special rule coverage.

Relative paths are relative to the repository folder shown below. The exact
command for every form is shown above its Run button, so you can copy it into a
terminal too. Form values are remembered between sessions.
"""


class HomePanel(ttk.Frame):
    def __init__(self, master: tk.Misc, app: "App"):
        super().__init__(master, padding=12)
        self.app = app
        ttk.Label(self, text="Science Battle Simulator", style="Title.TLabel").pack(anchor="w")
        ttk.Label(self, text=HOME_TEXT, justify="left", font="TkFixedFont").pack(
            anchor="w", pady=8)
        self.info = ttk.Label(self, justify="left")
        self.info.pack(anchor="w", pady=4)
        row = ttk.Frame(self)
        row.pack(anchor="w", pady=6)
        ttk.Button(row, text="Settings…", command=app.open_settings).pack(side="left")
        ttk.Button(row, text="Refresh", command=self.refresh).pack(side="left", padx=6)
        ttk.Button(row, text="Open repository folder",
                   command=lambda: open_path(app.settings.root)).pack(side="left")
        ttk.Button(self, text="Play in Tabletop Simulator…", style="Accent.TButton",
                   command=app.open_play).pack(anchor="w", pady=10)
        self.refresh()

    def refresh(self) -> None:
        s = self.app.settings
        names = sorted({t.program for t in T.TOOLS if t.kind == T.EXE})
        built = [n for n in names if find_executable(s, n)]
        missing = [n for n in names if n not in built]
        lines = [f"Repository:  {s.root}",
                 f"Build folder: {s.build_path()}",
                 f"Python:      {s.python}",
                 f"cmake: {'found' if shutil.which('cmake') else 'NOT FOUND (install CMake)'}",
                 f"Built programs: {', '.join(built) if built else 'none yet'}"]
        if missing:
            lines.append(f"Not built yet:  {', '.join(missing)}  "
                         f"(use 1. Build & test)")
        self.info.configure(text="\n".join(lines))


class SettingsDialog(tk.Toplevel):
    def __init__(self, app: "App"):
        super().__init__(app.root)
        self.app = app
        self.title("Settings")
        self.transient(app.root)
        s = app.settings
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(1, weight=1)
        self.vars = {"repo_root": tk.StringVar(value=s.repo_root),
                     "build_dir": tk.StringVar(value=s.build_dir),
                     "python": tk.StringVar(value=s.python)}
        labels = {"repo_root": "Repository folder", "build_dir": "Build folder",
                  "python": "Python interpreter"}
        for r, (k, v) in enumerate(self.vars.items()):
            ttk.Label(frm, text=labels[k]).grid(row=r, column=0, sticky="w", pady=4)
            ttk.Entry(frm, textvariable=v, width=60).grid(row=r, column=1, sticky="ew", padx=6)
            ttk.Button(frm, text="Browse…", command=lambda k=k: self._browse(k)).grid(
                row=r, column=2)
        ttk.Label(frm, text="The build folder may be relative to the repository. "
                  "Visual Studio builds in build\\Release are found automatically.",
                  foreground="#777", wraplength=520).grid(row=3, column=0, columnspan=3,
                                                          sticky="w", pady=6)
        b = ttk.Frame(frm)
        b.grid(row=4, column=0, columnspan=3, sticky="e")
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(b, text="Save", command=self._save).pack(side="right", padx=6)

    def _browse(self, key: str) -> None:
        if key == "python":
            p = filedialog.askopenfilename(parent=self, title="Python interpreter")
        else:
            p = filedialog.askdirectory(parent=self, initialdir=self.app.settings.repo_root)
        if p:
            self.vars[key].set(p)

    def _save(self) -> None:
        root = self.vars["repo_root"].get().strip()
        if not Path(root).is_dir():
            messagebox.showerror("Settings", "Repository folder does not exist.", parent=self)
            return
        s = self.app.settings
        s.repo_root = root
        s.build_dir = self.vars["build_dir"].get().strip() or "build"
        s.python = self.vars["python"].get().strip() or sys.executable
        s.save()
        self.app.refresh_all()
        self.destroy()


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class App:
    def __init__(self, root: tk.Tk, settings: Optional[Settings] = None):
        self.root = root
        self.settings = settings or Settings()
        root.title("Science Battle Simulator")
        root.geometry("1280x820")
        root.minsize(900, 600)
        self._style()

        outer = ttk.PanedWindow(root, orient="horizontal")
        outer.pack(fill="both", expand=True)

        left = ttk.Frame(outer, padding=(6, 6, 0, 6))
        outer.add(left, weight=0)
        self.tree = ttk.Treeview(left, show="tree", selectmode="browse")
        self.tree.column("#0", width=250)
        tsb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tsb.set)
        tsb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.insert("", "end", iid="home", text="Home")
        for cat in T.categories():
            self.tree.insert("", "end", iid=cat, text=cat, open=True)
        for t in T.TOOLS:
            self.tree.insert(t.category, "end", iid=t.id, text=t.title)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        self.body = ttk.Frame(outer)
        outer.add(self.body, weight=1)
        self.panels: Dict[str, ttk.Frame] = {}
        self.current: Optional[str] = None
        self.play_window: Optional[tk.Toplevel] = None

        menubar = tk.Menu(root)
        filem = tk.Menu(menubar, tearoff=False)
        filem.add_command(label="Settings…", command=self.open_settings)
        filem.add_command(label="Play in Tabletop Simulator…", command=self.open_play)
        filem.add_separator()
        filem.add_command(label="Quit", command=self.quit)
        menubar.add_cascade(label="File", menu=filem)
        root.configure(menu=menubar)
        root.protocol("WM_DELETE_WINDOW", self.quit)

        self.tree.selection_set("home")
        self.show("home")

    def _style(self) -> None:
        st = ttk.Style(self.root)
        if IS_WINDOWS and "vista" in st.theme_names():
            st.theme_use("vista")
        elif "clam" in st.theme_names():
            st.theme_use("clam")
        st.configure("Title.TLabel", font=("TkDefaultFont", 14, "bold"))
        st.configure("Accent.TButton", font=("TkDefaultFont", 10, "bold"))

    def _on_select(self, _e=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        iid = sel[0]
        if iid in T.TOOLS_BY_ID or iid == "home":
            self.show(iid)

    def panel(self, iid: str) -> ttk.Frame:
        if iid not in self.panels:
            if iid == "home":
                self.panels[iid] = HomePanel(self.body, self)
            else:
                self.panels[iid] = ToolPanel(self.body, self, T.TOOLS_BY_ID[iid])
        return self.panels[iid]

    def show(self, iid: str) -> None:
        if self.current and self.current in self.panels:
            self.panels[self.current].pack_forget()
        p = self.panel(iid)
        p.pack(fill="both", expand=True)
        self.current = iid
        if isinstance(p, HomePanel):
            p.refresh()

    def set_running(self, tool_id: str, running: bool) -> None:
        t = T.TOOLS_BY_ID[tool_id]
        self.tree.item(tool_id, text=("● " if running else "") + t.title)

    def on_finished(self, tool: T.Tool, ok: bool) -> None:
        if tool.id in ("cmake_build", "cmake_configure"):
            for p in self.panels.values():
                if isinstance(p, ToolPanel):
                    p._update_preview()
                elif isinstance(p, HomePanel):
                    p.refresh()

    def open_settings(self) -> None:
        SettingsDialog(self)

    def open_play(self) -> None:
        """The setup window for a game against the tool: one at a time, in a window of its own."""
        try:                               # needs this module, so it is loaded when asked for
            from . import play_wizard
        except ImportError:                # run as a plain script
            import play_wizard  # type: ignore
        if self.play_window is None or not self.play_window.winfo_exists():
            self.play_window = play_wizard.PlayWizard(self.root, self.settings)
        self.play_window.deiconify()
        self.play_window.lift()

    def refresh_all(self) -> None:
        for p in self.panels.values():
            if isinstance(p, ToolPanel):
                p._update_preview()
            elif isinstance(p, HomePanel):
                p.refresh()

    def quit(self) -> None:
        running = [p for p in self.panels.values()
                   if isinstance(p, ToolPanel) and p.runner.running]
        if running and not messagebox.askyesno(
                "Quit", f"{len(running)} tool(s) still running. Stop them and quit?"):
            return
        for p in self.panels.values():
            if isinstance(p, ToolPanel):
                p.remember()
                p.runner.stop()
        if self.play_window is not None and self.play_window.winfo_exists():
            self.play_window.close()
            if self.play_window.winfo_exists():      # a game is running and the person kept it
                return
        self.settings.save()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()

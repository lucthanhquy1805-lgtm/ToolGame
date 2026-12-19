"""Application shell: language toggle, the account panel, global stop.

Single-account mode is the shipped layout: one game window, one character, the
same surface v1 had. rc13.11.49 (bước 2): the "multi" box (AppSettings.multi, or
MULTI_ACCOUNT_UI) brings back one tab per account with add / remove, "start all",
"stop all" and "arrange 2 windows"; every tab keeps its own settings, paired with
its game window by the login e-mail in the title (runtime/multi.py).
"""

import os
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import keyboard

from ..config.models import STOP_KEYS
from ..config.store import ConfigStore
from ..runtime.cursor_profile import CursorProfile
from ..runtime.manager import SessionManager
from ..runtime.multi import arrange_layout, title_email
from ..winapi.hotkeys import start_escape_threads
from .account_tab import AccountTab
from .panels.base import Tooltip
from .i18n import Translator

MULTI_ACCOUNT_UI = False

HP_POLL_SECONDS = 0.4
STATE_POLL_MS = 500
SINGLE_GEOMETRY = ("440x640", 320, 400)  # UI v7 tabs fit 440x640; small min: the game window covers part of it  # + scan and record panels (PLAN 0.1, 0.6)
MULTI_GEOMETRY = ("640x1000", 600, 960)


class MainWindow:
    def __init__(self, root):
        self.root = root
        self.store = ConfigStore()
        self.settings = self.store.load()
        self._drop_duplicate_cursors()
        self.translator = Translator(self.settings.lang)
        self.manager = SessionManager(self.settings, on_state_change=self._on_session_state)
        self.tabs = []
        self._poll_job = None
        self._closing = False
        self._escape_stop = None
        self.multi = MULTI_ACCOUNT_UI or bool(getattr(self.settings, "multi", False))  # rc13.11.49

        geometry, min_w, min_h = MULTI_GEOMETRY if self.multi else SINGLE_GEOMETRY
        self.root.geometry(self._saved_geometry() or geometry)
        self.root.minsize(min_w, min_h)
        self.root.resizable(True, True)
        self.topmost = tk.BooleanVar(value=self.settings.ui.topmost)

        self._build_shell()
        self._build_tabs()
        self.apply_language()

        keyboard.add_hotkey("esc", lambda: self.stop_all(reason="ESC (keyboard hook)"))
        self.root.bind_all("<Escape>", lambda _event: self.stop_all(reason="ESC (tool window)"))
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._start_hp_monitor()
        self._escape_stop = start_escape_threads(
            lambda reason: self.stop_all(reason=reason),
            lambda: self._closing,
            stop_vk=self._stop_vk,
            on_stop=self.stop_everything,
            active=self.manager.hunting,
            remote=lambda: self.manager.input_trusted,  # PLAN 0.28: injected input = TeamViewer = stop
            bot_move_t=self.manager.last_bot_move,  # PLAN 0.30: cursor moved without the bot = stop
            bot_moves=self.manager.bot_moves,  # rc13.11.49: 2 accounts - travel between the bots' moves = a person
        )
        self._poll_state()

    def _drop_duplicate_cursors(self):
        """PLAN 0.13: kinds sharing one cursor are wrong; back the config up, then clear them."""
        cleared = {a.name: CursorProfile(a.cursor_hashes).duplicate_kinds() for a in self.settings.accounts}
        if not any(cleared.values()):
            return
        backup = self.store.backup()
        for account in self.settings.accounts:
            profile = CursorProfile(account.cursor_hashes)
            self.store.removed_cursors.update(t for k in cleared[account.name] for t in profile._token_list(k))
            profile.drop_duplicates()
        self.store.save(self.settings)
        for name, kinds in cleared.items():
            if kinds:
                print(f"[CURSOR] {name}: duplicate cursors {'/'.join(sorted(kinds))} cleared -> register again "
                      f"(backup: {backup})")

    def _build_shell(self):
        top = ttk.Frame(self.root)
        top.pack(fill="x", padx=8, pady=(6, 0))
        ttk.Label(top, text="Lineage Classic", font=("Segoe UI", 11, "bold")).pack(side="left")
        self.btn_lang = ttk.Button(top, text="EN", width=9, command=self.toggle_language)
        self.btn_lang.pack(side="right")
        self.chk_topmost = ttk.Checkbutton(top, text="", variable=self.topmost, command=self._apply_topmost)
        self.chk_topmost.pack(side="right", padx=6)
        self.multi_var = tk.BooleanVar(value=self.multi)  # rc13.11.49: takes effect at the next start of the tool
        self.chk_multi = ttk.Checkbutton(top, text="", variable=self.multi_var, command=self._toggle_multi)
        self.chk_multi.pack(side="right", padx=6)
        Tooltip(self.chk_multi, lambda: self.translator.t("multi_mode_tip"))
        self.lbl_input = ttk.Label(self.root, text="", foreground="gray")  # own line: the window is narrow now
        self.lbl_input.pack(anchor="w", padx=8)
        self._apply_topmost(save=False)

        self.btn_add = None
        self.btn_remove = None
        self.btn_stop_all = None
        self.btn_start_all = None
        self.btn_arrange = None

        if self.multi:
            bar = ttk.Frame(self.root)
            bar.pack(fill="x", padx=10, pady=(6, 0))
            self.btn_add = ttk.Button(bar, text="Add", command=self.add_account)
            self.btn_add.pack(side="left")
            self.btn_remove = ttk.Button(bar, text="Remove", command=self.remove_account)
            self.btn_remove.pack(side="left", padx=6)
            self.btn_stop_all = ttk.Button(bar, text="Stop all", command=lambda: self.stop_all(reason="Stop all button"))
            self.btn_stop_all.pack(side="right")
            self.btn_start_all = ttk.Button(bar, text="Start all", command=self.start_all)
            self.btn_start_all.pack(side="right", padx=6)
            self.btn_arrange = ttk.Button(bar, text="Arrange", command=self.arrange_windows)
            self.btn_arrange.pack(side="left", padx=(12, 0))
            Tooltip(self.btn_arrange, lambda: self.translator.t("arrange_tip"))
            self._build_arrange_row()

            self.container = ttk.Notebook(self.root)
            self.container.pack(fill="both", expand=True, padx=6, pady=6)
        else:
            self.container = ttk.Frame(self.root)
            self.container.pack(fill="both", expand=True)

    def _build_tabs(self):
        accounts = self.settings.accounts
        if not self.multi:
            accounts = accounts[:1]
            hidden = len(self.settings.accounts) - len(accounts)
            if hidden > 0:
                print(
                    f"[UI] single-account mode: showing {accounts[0].name}; "
                    f"{hidden} other account(s) left untouched in the config file"
                )
        for account in accounts:
            self._add_tab(account)

    def _add_tab(self, account):
        tab = AccountTab(self.container, self, account)
        if self.multi:
            self.container.add(tab.frame, text=self.tab_title(account))
        else:
            tab.frame.pack(fill="both", expand=True)
        self.tabs.append(tab)
        return tab

    @property
    def current_tab(self):
        if not self.tabs:
            return None
        if not self.multi:
            return self.tabs[0]
        try:
            index = self.container.index(self.container.select())
        except Exception:
            return self.tabs[0]
        if 0 <= index < len(self.tabs):
            return self.tabs[index]
        return self.tabs[0]

    def add_account(self):
        if not self.multi:
            return
        self.request_save()  # the copy is of what account 1's tab shows now
        account = self.settings.add_account()  # rc13.11.49: a copy of account 1's settings, its own window / e-mail
        self._add_tab(account)
        self.container.select(len(self.tabs) - 1)
        self.request_save()

    def remove_account(self):
        if not self.multi:
            return
        tab = self.current_tab
        if tab is None:
            return
        if len(self.tabs) <= 1:
            messagebox.showwarning(
                self.translator.t("warn_title"),
                self.translator.t("warn_last_account"),
            )
            return
        tab.stop()
        self.manager.forget(tab.account.id)
        self.settings.remove_account(tab.account.id)
        self.container.forget(tab.frame)
        self.tabs.remove(tab)
        self.request_save()

    def window_taken(self, label, exclude=None):
        return self.window_owner(label, exclude) is not None

    def window_owner(self, label, exclude=None):
        """rc13.11.49: the tab whose account already picked this window (same label = same pid), else None."""
        for tab in self.tabs:
            if tab.account.id == exclude:
                continue
            if label and tab.account.window_title == label:
                return tab
        return None

    def tab_title(self, account):
        """rc13.11.49: the account's name, else the login e-mail - which character each tab drives."""
        name = (account.name or "").strip()
        default = name.startswith("Account ") and name[8:].isdigit()
        mail = account.login_email or title_email(account.window_title)
        return (mail or name) if default else name

    def update_tab_title(self, tab):
        if self.multi and tab in self.tabs:
            try:
                self.container.tab(self.tabs.index(tab), text=self.tab_title(tab.account))
            except Exception:
                pass

    def _toggle_multi(self):
        self.settings.multi = bool(self.multi_var.get())
        self.request_save()
        messagebox.showinfo(self.translator.t("warn_title"), self.translator.t("multi_restart"))

    def start_all(self):
        """rc13.11.49: every tab not running starts (each pairs its window by e-mail first)."""
        for tab in self.tabs:
            if not tab.session.running:
                tab.toggle_session()

    def _build_arrange_row(self):
        row = ttk.Frame(self.root)
        row.pack(fill="x", padx=10, pady=(2, 0))
        self.arrange_vars = {}
        self.arrange_labels = []
        for field, key in (("client_w", "arrange_w"), ("client_h", "arrange_h"), ("left", "arrange_left"),
                           ("top", "arrange_top"), ("gap", "arrange_gap")):
            lbl = ttk.Label(row, text="")
            lbl.pack(side="left")
            var = tk.StringVar(value=str(getattr(self.settings.arrange, field)))
            ent = ttk.Entry(row, textvariable=var, width=6)
            ent.pack(side="left", padx=(2, 8))
            for w in (lbl, ent):
                Tooltip(w, lambda key=key: self.translator.t(key + "_tip"))
            self.arrange_vars[field] = var
            self.arrange_labels.append((lbl, key))

    def _store_arrange(self):
        from ..config.models import ArrangeSettings
        data = {k: v.get() for k, v in getattr(self, "arrange_vars", {}).items()}
        if data:
            self.settings.arrange = ArrangeSettings.from_dict(data)

    @staticmethod
    def work_area():
        """The primary screen's work area (x0, y0, x1, y1) without the taskbar."""
        try:
            import ctypes
            from ctypes import wintypes
            r = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):  # SPI_GETWORKAREA
                return r.left, r.top, r.right, r.bottom
        except Exception:
            pass
        return 0, 0, 1920, 1040

    def arrange_windows(self, work=None):
        """rc13.11.49 "Xếp 2 cửa sổ": account 1's client left, account 2's right (ArrangeSettings), the tool in the strip
        under them (minimized when that strip is too low). Returns (clients, tool, errors)."""
        self._store_arrange()
        self.request_save()
        a = self.settings.arrange
        tabs = [t for t in self.tabs if t.session.window.attached][:2]
        if len(tabs) < 2:
            messagebox.showwarning(self.translator.t("warn_title"), self.translator.t("arrange_need_two"))
            return None, None, ["need_two"]
        clients, tool = arrange_layout(a.client_w, a.client_h, a.left, a.top, a.gap, work or self.work_area())
        errors = []
        for tab, (x, y, w, h) in zip(tabs, clients):
            why = tab.session.window.place_client(x, y, w, h)
            tab.session.ctx.log(f"arrange: client -> ({x}, {y}) {w}x{h}" + (f" FAILED: {why}" if why else ""))
            if why:
                errors.append(f"{tab.account.name}: {why}")
        if tool is None:
            self.root.iconify()  # no room under the games: out of the way
        else:
            x, y, w, h = tool
            title = max(0, self.root.winfo_rooty() - self.root.winfo_y())  # the tool's own title bar
            self.root.geometry(f"{w}x{max(1, h - title)}+{x}+{y}")
        for tab in tabs:
            tab.window._update_info()
        if errors:
            messagebox.showerror(self.translator.t("warn_title"), self.translator.t("arrange_fail", why="; ".join(errors)))
        return clients, tool, errors

    def _saved_geometry(self):
        """Saved "WxH+X+Y" if it still lands on a screen (a monitor may have been unplugged)."""
        text = self.settings.ui.geometry
        try:
            size, x, y = text.replace("+-", "+ -").replace("+", " ").split()[:3]
            x, y = int(x), int(y)
            ok = -50 <= x < self.root.winfo_screenwidth() - 50 and 0 <= y < self.root.winfo_screenheight() - 50
            return text if ok and "x" in size else None
        except (ValueError, AttributeError):
            return None

    def _apply_topmost(self, save=True):
        self.settings.ui.topmost = bool(self.topmost.get())
        self.root.attributes("-topmost", self.settings.ui.topmost)
        if save:
            self.request_save()

    def toggle_language(self):
        self.translator.toggle()
        self.settings.lang = self.translator.lang
        self.apply_language()
        self.request_save()

    def apply_language(self):
        self.root.title(self.translator.t("title"))
        self.btn_lang.config(text=self.translator.t("lang_btn"))
        self.chk_topmost.config(text=self.translator.t("topmost"))
        key = "input_ready" if self.manager.input_trusted else "input_fallback"
        self.lbl_input.config(text=self.translator.t(key))

        self.chk_multi.config(text=self.translator.t("multi_mode"))
        if self.multi:
            self.btn_add.config(text=self.translator.t("add_account"))
            self.btn_remove.config(text=self.translator.t("remove_account"))
            self.btn_stop_all.config(text=self.translator.t("stop_all"))
            self.btn_start_all.config(text=self.translator.t("start_all"))
            self.btn_arrange.config(text=self.translator.t("arrange_btn"))
            for lbl, key in self.arrange_labels:
                lbl.config(text=self.translator.t(key))

        for index, tab in enumerate(self.tabs):
            tab.apply_language()
            if self.multi:
                self.container.tab(index, text=self.tab_title(tab.account))

    def request_save(self):
        for tab in self.tabs:
            tab.store()
        self._store_arrange()
        self.settings.lang = self.translator.lang
        self.store.save(self.settings)
        self._saved = self.settings.to_dict()

    def _autosave(self):
        """rc12.3: save as soon as any box changed (typed values never fired a save until Start / close, and
        both game PCs hunted on settings they had not chosen)."""
        for tab in self.tabs:
            tab.store()
        self.settings.lang = self.translator.lang
        data = self.settings.to_dict()
        if data != getattr(self, "_saved", None):
            self.store.save(self.settings)
            self._saved = data

    def _on_session_state(self, _session, _state):
        # Called from session threads; the UI picks state up in _poll_state.
        pass

    def _start_hp_monitor(self):
        def loop():
            while not self._closing:
                tab = self.current_tab
                try:
                    # While idle, keep the HP/MP readout live for the selected tab.
                    if tab and tab.session.window.attached and not tab.session.running:
                        rect = tab.session.ctx.rect()  # rc13.11.44: the virtual frame too
                        hp = tab.session.ctx.read_hp(rect)
                        mp = tab.session.ctx.read_mp(rect)
                        self.root.after(0, tab.show_hp, hp)
                        self.root.after(0, tab.show_mp, mp)
                except Exception:
                    pass
                time.sleep(HP_POLL_SECONDS)

        threading.Thread(target=loop, daemon=True).start()

    def _poll_state(self):
        if self._closing:
            return
        for tab in self.tabs:
            tab.refresh_state()
            if not tab.session.running:
                continue
            hp = tab.session.ctx.state.get("hp")
            if hp is not None:
                tab.show_hp(hp)
            tab.show_mp(tab.session.ctx.state.get("mp"))
        if not any(tab.session.running for tab in self.tabs):  # a hunt saves through refresh_state
            self._autosave()
        self._poll_job = self.root.after(STATE_POLL_MS, self._poll_state)

    def _stop_vk(self):
        """rc13.11.49: the stop key is app-wide - account 1's box (one keyboard stops every account)."""
        tab = self.tabs[0] if self.tabs else None
        return STOP_KEYS.get(tab.account.record.stop_key, 0) if tab else 0

    def stop_everything(self, reason):
        """Second stop key / STOP file (PLAN 0.7): also stops observe-only recording."""
        self.stop_all(include_observe=True, reason=reason)

    def stop_all(self, include_observe=False, reason="Stop all"):
        if self.manager.running_count():  # PLAN 0.28: every stop path names itself in the log
            print(f"[ENGINE] stop: {reason}")
        self.manager.stop_all(include_observe=include_observe)
        if threading.current_thread() is threading.main_thread():
            self._refresh_after_stop()
            return
        try:
            self.root.after(0, self._refresh_after_stop)
        except Exception:
            return

    def _refresh_after_stop(self):
        if self._closing:
            return
        try:
            for tab in self.tabs:
                tab.refresh_state()
        except Exception:
            pass
        print("[ENGINE] stopped")

    def on_close(self):
        self._closing = True
        if self._escape_stop is not None:
            self._escape_stop.set()
            self._escape_stop = None
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except Exception:
                pass
            self._poll_job = None
        # PLAN 0.12: X must end main.exe — observe recordings too, and the cursor hotkeys.
        self.stop_all(include_observe=True)
        for tab in self.tabs:
            try:
                tab.cursor.shutdown()
            except Exception:
                pass
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        try:
            if self.root.state() == "normal":
                self.settings.ui.geometry = self.root.geometry()
        except tk.TclError:
            pass
        self.request_save()
        self.root.destroy()


def run():
    root = tk.Tk()
    MainWindow(root)
    root.mainloop()
    # Worker threads (session loops, hooks) must not keep the process alive after the window closed,
    # or the installer cannot overwrite main.exe (PLAN 0.12).
    time.sleep(0.3)
    from ..runtime import crash_guard

    crash_guard.clean_exit()  # rc13.11.11: os._exit skips atexit
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    os._exit(0)

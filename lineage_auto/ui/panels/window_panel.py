"""Pick which game client this account drives."""
import tkinter as tk
from tkinter import messagebox, ttk

from ...config.models import CAPTURE_MODES, UPSCALES, VIRTUAL_MODES
from ...runtime.session import CLIENT_SIZE
from ...winapi.console import is_admin, relaunch_as_admin
from ...winapi.window import WindowPicker, virtual_on
from .base import Panel, Tooltip

# rc13.11.44: the virtual 1280x960 frame / capture / upscale boxes: (scan field, choices, label key)
FRAME_BOXES = (("virtual_frame", VIRTUAL_MODES, "win_virtual"), ("capture_mode", CAPTURE_MODES, "win_capture"),
               ("virtual_upscale", UPSCALES, "win_upscale"))


def offer_admin(tab, why):
    """rc12.3: SetWindowPos 'Access is denied' (error 5) = the game runs elevated and we do not (G1RN30H).
    Offer a UAC restart; True when the tool restarted (this instance closes)."""
    if not str(why).startswith("(5,") or is_admin():
        return False
    if not messagebox.askyesno(tab.t("warn_title"), tab.t("fit_admin", why=why)):
        return False
    tab.app.request_save()  # the elevated instance reads the config at once
    if not relaunch_as_admin():
        return False
    tab.app.on_close()
    return True


class WindowPanel(Panel):
    def build(self):
        self.selected = tk.StringVar()
        self.windows = {}

        self.frame = ttk.LabelFrame(self.parent, text=" Game ", padding=6)
        self.frame.pack(fill="x", padx=8, pady=3)

        row = ttk.Frame(self.frame)
        row.pack(fill="x")
        self.combo = ttk.Combobox(row, textvariable=self.selected, state="readonly")
        self.combo.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.combo.bind("<<ComboboxSelected>>", self._on_pick)
        self.btn_refresh = ttk.Button(row, text="Refresh", command=self.refresh)
        self.btn_refresh.pack(side="right")
        # rc12.1: resize the game client to 1280x960 (the tool runs elevated like the game; a plain PowerShell can't)
        self.btn_fit = ttk.Button(row, text="1280x960", command=self.fit)
        self.btn_fit.pack(side="right", padx=(0, 4))

        self.lbl_info = ttk.Label(self.frame, text="", foreground="gray")
        self.lbl_info.pack(anchor="w", pady=(2, 0))

        # rc13.11.44: two accounts on one PC = small windows; the bot sees them as 1280x960 virtual px
        row2 = ttk.Frame(self.frame)
        row2.pack(fill="x", pady=(2, 0))
        self.frame_labels, self.frame_combos = {}, {}
        for field, _choices, key in FRAME_BOXES:
            lbl = ttk.Label(row2, text="")
            lbl.pack(side="left")
            combo = ttk.Combobox(row2, state="readonly", width=11)
            combo.pack(side="left", padx=(2, 8))
            combo.bind("<<ComboboxSelected>>", self._on_frame_box)
            Tooltip(lbl, lambda key=key: self.t(key + "_tip"))
            Tooltip(combo, lambda key=key: self.t(key + "_tip"))
            self.frame_labels[field], self.frame_combos[field] = lbl, combo

    def load(self):
        self._frame_texts()
        self.refresh(auto_pick=True)

    def store(self):
        self.account.window_title = self.selected.get()
        for field, choices, _key in FRAME_BOXES:
            i = self.frame_combos[field].current()
            if i >= 0:
                setattr(self.account.scan, field, choices[i])

    def _frame_texts(self):
        for field, choices, key in FRAME_BOXES:
            self.frame_labels[field].config(text=self.t(key))
            combo = self.frame_combos[field]
            combo["values"] = [self.t(f"{key}_{c}") for c in choices]
            combo.current(choices.index(getattr(self.account.scan, field)))

    def _on_frame_box(self, _event=None):
        self.store()
        self._update_info()
        self.tab.request_save()

    def refresh(self, auto_pick=True):
        self.windows = WindowPicker.list_windows()
        games = WindowPicker.guess_game_titles(self.windows)
        # Game clients first so the right window is on top of the list.
        self.combo["values"] = games + [label for label in self.windows if label not in games]

        saved = self.account.window_title
        if saved and saved in self.windows:
            self.selected.set(saved)
            self._attach()
            return

        if auto_pick:
            for label in games:
                if self.tab.window_taken(label):
                    continue
                self.selected.set(label)
                self._attach()
                return
        self._update_info()

    def fit(self):
        window = self.tab.session.window
        if not (window.attached and window.is_alive()):
            return
        before = window.client_rect()
        why = window.resize_client(*CLIENT_SIZE)
        after = window.client_rect()
        self.tab.session.ctx.log(f"game window {int(before.w)}x{int(before.h)} -> {int(after.w)}x{int(after.h)}"
                                 + (f" FAILED: {why}" if why else ""))
        self._update_info()
        if why and not offer_admin(self.tab, why):
            messagebox.showerror(self.t("warn_title"), self.t("fit_fail", why=why))

    def _on_pick(self, _event=None):
        self._attach()

    def _attach(self):
        label = self.selected.get()
        hwnd = self.windows.get(label)
        if hwnd:
            self.tab.session.attach_window(hwnd, label)
        self._update_info()
        self.tab.request_save()

    def _update_info(self):
        window = self.tab.session.window
        if window.attached and window.is_alive():
            rect = window.client_rect()
            text = self.t("win_ok", w=rect.w, h=rect.h)
            if virtual_on(self.account.scan.virtual_frame, rect.w, rect.h):
                text += "  " + self.t("win_virtual_note")  # rc13.11.44: no resize, seen as 1280x960
            self.lbl_info.config(text=text, foreground="green")
        else:
            self.lbl_info.config(text=self.t("win_none"), foreground="gray")

    def apply_language(self):
        self.frame.config(text=f" {self.t('sec_window')} ")
        self.btn_refresh.config(text=self.t("refresh"))
        self.btn_fit.config(text=self.t("fit_1280"))
        self._frame_texts()
        self._update_info()

    def set_busy(self, running):
        state = "disabled" if running else "readonly"
        self.combo.config(state=state)
        self.btn_refresh.config(state="disabled" if running else "normal")
        for combo in self.frame_combos.values():
            combo.config(state=state)
        self.btn_fit.config(state="disabled" if running else "normal")

"""Giai đoạn B/C: the Support tab (AccountSettings.support) - wizard heals / buffs, one row per spell.

Each row: on/off, role, icon (data/support/icons), page, key, target (us / party / both), duration (0 = measured on
our own buff column, the measured seconds shown next to it), up/down = priority."""
import os
import tkinter as tk
from tkinter import ttk

from ...characters.base import HOTKEYS
from ...config.models import HOTBAR_PAGES, SUPPORT_ROLES, SUPPORT_TARGETS, SupportSpell
from ...features.support import ICON_DIR
from .base import Panel


def icon_names():
    try:
        return sorted(os.path.splitext(n)[0] for n in os.listdir(ICON_DIR) if n.endswith(".png"))
    except OSError:
        return []


class SupportPanel(Panel):
    def build(self):
        self.enabled = tk.BooleanVar(value=True)
        self.heal_pct = tk.IntVar(value=70)
        self.mp_low = tk.IntVar(value=30)
        self.attack_idle = tk.BooleanVar(value=False)
        self.frame = ttk.LabelFrame(self.parent, text=" ", padding=6)
        self.frame.pack(fill="x", padx=8, pady=3)
        top = ttk.Frame(self.frame)
        top.pack(fill="x")
        self.chk_enabled = ttk.Checkbutton(top, variable=self.enabled, command=self.tab.request_save)
        self.chk_enabled.pack(side="left")
        self.chk_idle = ttk.Checkbutton(top, variable=self.attack_idle, command=self.tab.request_save)
        self.chk_idle.pack(side="left", padx=(10, 0))
        row = ttk.Frame(self.frame)
        row.pack(fill="x", pady=(3, 0))
        self.lbl_heal = ttk.Label(row)
        self.lbl_heal.pack(side="left")
        ttk.Spinbox(row, from_=5, to=95, increment=5, textvariable=self.heal_pct, width=4,
                    command=self.tab.request_save).pack(side="left", padx=4)
        self.lbl_mp = ttk.Label(row)
        self.lbl_mp.pack(side="left", padx=(8, 0))
        ttk.Spinbox(row, from_=0, to=90, increment=5, textvariable=self.mp_low, width=4,
                    command=self.tab.request_save).pack(side="left", padx=4)
        self.table = ttk.Frame(self.frame)
        self.table.pack(fill="x", pady=(6, 0))
        self.btn_add = ttk.Button(self.frame, command=self.add_row)
        self.btn_add.pack(anchor="w", pady=(4, 0))
        self.lbl_hint = ttk.Label(self.frame, foreground="#555", wraplength=400)
        self.lbl_hint.pack(anchor="w")
        self.rows = []

    def _target_labels(self):
        return [self.t(f"support_target_{t}") for t in SUPPORT_TARGETS]

    def _role_labels(self):
        return [self.t(f"support_role_{r}") for r in SUPPORT_ROLES]

    def _draw(self, spells):
        for child in self.table.winfo_children():
            child.destroy()
        self.rows = []
        for i, spell in enumerate(spells):
            v = {"enabled": tk.BooleanVar(value=spell.enabled), "role": tk.StringVar(),
                 "icon": tk.StringVar(value=spell.icon), "page": tk.StringVar(value=spell.page),
                 "key": tk.StringVar(value=spell.key), "target": tk.StringVar(),
                 "duration": tk.IntVar(value=int(spell.duration)), "learned": spell.learned}
            v["role"].set(self._role_labels()[SUPPORT_ROLES.index(spell.role)])
            v["target"].set(self._target_labels()[SUPPORT_TARGETS.index(spell.target)])
            save = lambda *_a: self.tab.request_save()  # noqa: E731
            ttk.Checkbutton(self.table, variable=v["enabled"], command=save).grid(row=i, column=0)
            for col, (name, values, width) in enumerate((
                    ("role", self._role_labels(), 6), ("icon", icon_names(), 12), ("page", HOTBAR_PAGES, 3),
                    ("key", ("",) + tuple(HOTKEYS), 4), ("target", self._target_labels(), 8)), start=1):
                box = ttk.Combobox(self.table, textvariable=v[name], values=values, width=width, state="readonly")
                box.grid(row=i, column=col, padx=1)
                v[name + "_box"] = box  # current() = the index whatever the language (apply_language redraws)
                box.bind("<<ComboboxSelected>>", save)
            ttk.Spinbox(self.table, from_=0, to=7200, increment=10, textvariable=v["duration"], width=5,
                        command=save).grid(row=i, column=6, padx=1)
            ttk.Label(self.table, text=f"{spell.learned:.0f}s" if spell.learned else "", width=5).grid(row=i, column=7)
            ttk.Button(self.table, text="↑", width=2, command=lambda i=i: self.move(i, -1)).grid(row=i, column=8)
            ttk.Button(self.table, text="↓", width=2, command=lambda i=i: self.move(i, 1)).grid(row=i, column=9)
            self.rows.append(v)

    def _spells(self):
        out = []
        for v in self.rows:
            try:
                duration = float(v["duration"].get())
            except (tk.TclError, ValueError):
                duration = 0.0
            out.append(SupportSpell.from_dict({
                "role": SUPPORT_ROLES[max(0, v["role_box"].current())],
                "icon": v["icon"].get(), "page": v["page"].get(), "key": v["key"].get(),
                "target": SUPPORT_TARGETS[v["target_box"].current()] if v["target_box"].current() >= 0
                else "party", "duration": duration, "learned": v["learned"], "enabled": v["enabled"].get()}))
        return out

    def move(self, i, step):
        spells = self._spells()
        j = i + step
        if 0 <= j < len(spells):
            spells[i], spells[j] = spells[j], spells[i]
            self._draw(spells)
            self.tab.request_save()

    def add_row(self):
        self._draw(self._spells() + [SupportSpell(enabled=False)])

    def load(self):
        s = self.account.support
        self.enabled.set(s.enabled)
        self.heal_pct.set(s.heal_pct)
        self.mp_low.set(s.mp_low_pct)
        self.attack_idle.set(s.attack_idle)
        self._draw(s.spells)

    def store(self):
        s = self.account.support
        s.enabled, s.attack_idle = self.enabled.get(), self.attack_idle.get()
        try:
            s.heal_pct = min(95, max(5, int(self.heal_pct.get())))
            s.mp_low_pct = min(90, max(0, int(self.mp_low.get())))
        except (tk.TclError, ValueError):
            pass  # half-typed box: keep the saved value
        s.spells = self._spells()

    def apply_language(self):
        self.frame.config(text=f" {self.t('sec_support')} ")
        self.chk_enabled.config(text=self.t("support_enabled"))
        self.chk_idle.config(text=self.t("support_attack_idle"))
        self.lbl_heal.config(text=self.t("support_heal_pct"))
        self.lbl_mp.config(text=self.t("support_mp_low"))
        self.btn_add.config(text=self.t("support_add"))
        self.lbl_hint.config(text=self.t("support_hint"))
        self._draw(self._spells() if self.rows else self.account.support.spells)

    def set_busy(self, running):
        for child in self.table.winfo_children():
            try:
                child.config(state="disabled" if running else ("readonly" if isinstance(child, ttk.Combobox)
                                                                else "normal"))
            except tk.TclError:
                pass

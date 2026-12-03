"""Giai đoạn B/C: the Support tab (AccountSettings.support) - wizard heals / buffs, one row per spell.

Each row: on/off, role, icon (data/support/icons), page, key, target (us / party / both), duration (0 = measured on
our own buff column, the measured seconds shown next to it), order (rc13.1: key -> click the name, or click the
name -> key), up/down = priority. rc13.5: target "self" = the key only; "every (s)" = press again exactly that
long after the last press (0 = the duration / measured), per spell and per member.
rc13.1 "per member": a member is known by the picture of its name (party_bars.sig_image, shown here; the user types
a name for it), with its own buff order / on-off and heal %. Members come from "read the party panel" or a hunt."""
import os
import tkinter as tk
from tkinter import ttk

from ...characters.base import HOTKEYS
import cv2

from ...config.models import HOTBAR_PAGES, SUPPORT_ORDERS, SUPPORT_ROLES, SUPPORT_TARGETS, SupportMember, SupportSpell
from ...features.support import ICON_DIR
from ...vision import party_bars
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
        self.frame = ttk.LabelFrame(self.parent, text=" ", padding=6)
        self.frame.pack(fill="x", padx=8, pady=3)
        top = ttk.Frame(self.frame)
        top.pack(fill="x")
        self.chk_enabled = ttk.Checkbutton(top, variable=self.enabled, command=self.tab.request_save)
        self.chk_enabled.pack(side="left")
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
        self._build_members()

    def _target_labels(self):
        return [self.t(f"support_target_{t}") for t in SUPPORT_TARGETS]

    def _role_labels(self):
        return [self.t(f"support_role_{r}") for r in SUPPORT_ROLES]

    def _order_labels(self):
        return [self.t(f"support_order_{o}") for o in SUPPORT_ORDERS]

    def _draw(self, spells):
        for child in self.table.winfo_children():
            child.destroy()
        self.rows = []
        for i, spell in enumerate(spells):
            v = {"enabled": tk.BooleanVar(value=spell.enabled), "role": tk.StringVar(),
                 "icon": tk.StringVar(value=spell.icon), "page": tk.StringVar(value=spell.page),
                 "key": tk.StringVar(value=spell.key), "target": tk.StringVar(),
                 "duration": tk.IntVar(value=int(spell.duration)), "learned": spell.learned, "order": tk.StringVar(),
                 "repeat": tk.IntVar(value=int(spell.repeat_sec)), "mp_need": tk.IntVar(value=int(spell.mp_need))}
            v["role"].set(self._role_labels()[SUPPORT_ROLES.index(spell.role)])
            v["order"].set(self._order_labels()[SUPPORT_ORDERS.index(spell.order)])
            v["target"].set(self._target_labels()[SUPPORT_TARGETS.index(spell.target)])
            save = lambda *_a: self.tab.request_save()  # noqa: E731
            ttk.Checkbutton(self.table, variable=v["enabled"], command=save).grid(row=i, column=0)
            for col, (name, values, width) in enumerate((
                    ("role", self._role_labels(), 6), ("icon", icon_names(), 12), ("page", HOTBAR_PAGES, 3),
                    ("key", ("",) + tuple(HOTKEYS), 4), ("target", self._target_labels(), 8),
                    ("order", self._order_labels(), 11)), start=1):
                box = ttk.Combobox(self.table, textvariable=v[name], values=values, width=width, state="readonly")
                box.grid(row=i, column=col, padx=1)
                v[name + "_box"] = box  # current() = the index whatever the language (apply_language redraws)
                box.bind("<<ComboboxSelected>>", save)
            ttk.Spinbox(self.table, from_=0, to=7200, increment=10, textvariable=v["duration"], width=5,
                        command=save).grid(row=i, column=7, padx=1)
            ttk.Label(self.table, text=f"{spell.learned:.0f}s" if spell.learned else "", width=5).grid(row=i, column=8)
            ttk.Spinbox(self.table, from_=0, to=7200, increment=10, textvariable=v["repeat"], width=5,
                        command=save).grid(row=i, column=9, padx=1)  # rc13.5: every (s)
            ttk.Spinbox(self.table, from_=0, to=999, increment=1, textvariable=v["mp_need"], width=4,
                        command=save).grid(row=i, column=10, padx=1)  # rc13.10: MP cost (0 = learned)
            ttk.Button(self.table, text="↑", width=2, command=lambda i=i: self.move(i, -1)).grid(row=i, column=11)
            ttk.Button(self.table, text="↓", width=2, command=lambda i=i: self.move(i, 1)).grid(row=i, column=12)
            self.rows.append(v)

    def _spells(self):
        out = []
        for v in self.rows:
            try:
                duration = float(v["duration"].get())
            except (tk.TclError, ValueError):
                duration = 0.0
            try:
                repeat = float(v["repeat"].get())
            except (tk.TclError, ValueError):
                repeat = 0.0
            try:
                need = int(v["mp_need"].get())
            except (tk.TclError, ValueError):
                need = 0
            out.append(SupportSpell.from_dict({
                "role": SUPPORT_ROLES[max(0, v["role_box"].current())],
                "icon": v["icon"].get(), "page": v["page"].get(), "key": v["key"].get(),
                "target": SUPPORT_TARGETS[v["target_box"].current()] if v["target_box"].current() >= 0
                else "party", "duration": duration, "learned": v["learned"], "enabled": v["enabled"].get(),
                "order": SUPPORT_ORDERS[max(0, v["order_box"].current())], "repeat_sec": repeat,
                "mp_need": need}))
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
        self._draw(s.spells)
        self._members_pick()

    def store(self):
        s = self.account.support
        s.enabled = self.enabled.get()  # rc13.7: attack_idle gone - a wizard never attacks
        try:
            s.heal_pct = min(95, max(5, int(self.heal_pct.get())))
            s.mp_low_pct = min(90, max(0, int(self.mp_low.get())))
        except (tk.TclError, ValueError):
            pass  # half-typed box: keep the saved value
        s.spells = self._spells()
        self._member_store()

    # ---------------------------------------------------------------- per member (rc13.1)
    def _build_members(self):
        self.mframe = ttk.LabelFrame(self.parent, text=" ", padding=6)
        self.mframe.pack(fill="x", padx=8, pady=3)
        top = ttk.Frame(self.mframe)
        top.pack(fill="x")
        self.member_var = tk.StringVar()
        self.member_box = ttk.Combobox(top, textvariable=self.member_var, width=16, state="readonly")
        self.member_box.pack(side="left")
        self.member_box.bind("<<ComboboxSelected>>", lambda _e: self._member_show())
        self.btn_read = ttk.Button(top, command=self.read_party)
        self.btn_read.pack(side="left", padx=4)
        self.btn_del = ttk.Button(top, command=self.delete_member)
        self.btn_del.pack(side="left")
        row = ttk.Frame(self.mframe)
        row.pack(fill="x", pady=(4, 0))
        self.lbl_pic = ttk.Label(row)
        self.lbl_pic.pack(side="left")
        self.lbl_mname = ttk.Label(row)
        self.lbl_mname.pack(side="left", padx=(6, 0))
        self.mname = tk.StringVar()
        self.ent_mname = ttk.Entry(row, textvariable=self.mname, width=12)
        self.ent_mname.pack(side="left", padx=4)
        self.ent_mname.bind("<FocusOut>", lambda _e: self._member_store())
        self.lbl_mheal = ttk.Label(row)
        self.lbl_mheal.pack(side="left", padx=(6, 0))
        self.mheal = tk.IntVar(value=0)
        ttk.Spinbox(row, from_=0, to=95, increment=5, textvariable=self.mheal, width=4,
                    command=self._member_store).pack(side="left", padx=4)
        self.mtable = ttk.Frame(self.mframe)
        self.mtable.pack(fill="x", pady=(4, 0))
        self.lbl_mhint = ttk.Label(self.mframe, foreground="#555", wraplength=400)
        self.lbl_mhint.pack(anchor="w")
        self._mlist, self._current, self._pic = [], None, None

    def _members(self):
        """us first (created on demand), then the saved members."""
        ms = self.account.support.members
        if not any(m.sig == "self" for m in ms):
            ms.insert(0, SupportMember(sig="self"))
        return sorted(ms, key=lambda m: m.sig != "self")

    def _member_label(self, i, m):
        return self.t("support_member_self") if m.sig == "self" else (m.name or f"#{i}")

    def _members_pick(self):
        self._mlist = self._members()
        labels = [self._member_label(i, m) for i, m in enumerate(self._mlist)]
        self.member_box["values"] = labels
        if self._current not in self._mlist:
            self._current = self._mlist[0]
        self.member_var.set(labels[self._mlist.index(self._current)])
        self._member_show(keep=True)

    def _member_show(self, keep=False):
        if not keep:
            self._member_store()
            i = self.member_box.current()
            self._current = self._mlist[i] if 0 <= i < len(self._mlist) else self._mlist[0]
        m = self._current
        self.mname.set(m.name)
        self.mheal.set(m.heal_pct)
        self._pic = None
        img = party_bars.sig_image(m.sig)
        if img is not None:
            png = cv2.imencode(".png", cv2.resize(img.astype("uint8"), None, fx=2, fy=2,
                                                  interpolation=cv2.INTER_NEAREST))[1]
            try:
                self._pic = tk.PhotoImage(data=png.tobytes(), format="png")
            except tk.TclError:
                self._pic = None
        self.lbl_pic.config(image=self._pic or "", text="" if self._pic else " ")
        self._member_draw()

    def _member_buffs(self, m):
        """[icon, on, every_s] for every buff that can go on this member, in its order (missing ones after, on)."""
        targets = ("self", "both") if m.sig == "self" else ("party", "both")
        icons = [s.icon for s in self.account.support.spells if s.role == "buff" and s.icon and s.target in targets]
        own = [[b[0], b[1], b[2] if len(b) > 2 else 0.0] for b in m.buffs if b[0] in icons]
        return own + [[i, True, 0.0] for i in icons if i not in [b[0] for b in own]]

    def _member_draw(self):
        for child in self.mtable.winfo_children():
            child.destroy()
        m = self._current
        buffs = self._member_buffs(m)
        for i, (icon, on, every) in enumerate(buffs):
            var = tk.BooleanVar(value=on)
            every_var = tk.IntVar(value=int(every))

            def set_every(i=i, every_var=every_var):
                b = self._member_buffs(m)
                try:
                    b[i][2] = max(0.0, float(every_var.get()))
                except (tk.TclError, ValueError):
                    return
                m.buffs = b
                self.tab.request_save()
            spin = ttk.Spinbox(self.mtable, from_=0, to=7200, increment=10, textvariable=every_var, width=5,
                               command=set_every)
            spin.grid(row=i, column=3, padx=(6, 0))  # rc13.5: this member's own every (s), 0 = the spell's
            spin.bind("<FocusOut>", lambda _e, f=set_every: f())

            def toggle(i=i, var=var):
                b = self._member_buffs(m)
                b[i][1] = var.get()
                m.buffs = b
                self.tab.request_save()
            ttk.Checkbutton(self.mtable, text=icon, variable=var, command=toggle).grid(row=i, column=0, sticky="w")
            ttk.Button(self.mtable, text="↑", width=2, command=lambda i=i: self._member_move(i, -1)).grid(
                row=i, column=1)
            ttk.Button(self.mtable, text="↓", width=2, command=lambda i=i: self._member_move(i, 1)).grid(
                row=i, column=2)

    def _member_move(self, i, step):
        b = self._member_buffs(self._current)
        j = i + step
        if 0 <= j < len(b):
            b[i], b[j] = b[j], b[i]
            self._current.buffs = b
            self._member_draw()
            self.tab.request_save()

    def _member_store(self):
        m = self._current
        if m is None:
            return
        name = self.mname.get().strip()
        try:
            heal = min(95, max(0, int(self.mheal.get())))
        except (tk.TclError, ValueError):
            heal = m.heal_pct
        if (name, heal) != (m.name, m.heal_pct):
            m.name, m.heal_pct = name, heal
            self.tab.request_save()
            self.member_box["values"] = [self._member_label(i, x) for i, x in enumerate(self._mlist)]

    def read_party(self):
        """The names of rows 2..7 on the game screen now -> members (a new name is added at once)."""
        session = self.tab.session
        if not session.window.attached:
            return
        try:
            frame = session.ctx.grabber.grab_bgr(session.ctx.rect())
        except Exception as exc:  # window gone / minimised
            session.ctx.log(f"read party panel: {exc}")
            return
        rows = session.support.identify(party_bars.read_panel(frame), register=1)
        known = [r["name_key"] for r in rows if r.get("sig") not in (None, "self")]
        self._member_store()
        self._current = next((m for m in self.account.support.members if known and m.sig == known[0]), self._current)
        self._members_pick()
        self.tab.request_save()

    def delete_member(self):
        m = self._current
        if m is None or m.sig == "self":
            return
        self.account.support.members.remove(m)
        self._current = None
        self._members_pick()
        self.tab.request_save()

    def apply_language(self):
        self.frame.config(text=f" {self.t('sec_support')} ")
        self.chk_enabled.config(text=self.t("support_enabled"))
        self.lbl_heal.config(text=self.t("support_heal_pct"))
        self.lbl_mp.config(text=self.t("support_mp_low"))
        self.btn_add.config(text=self.t("support_add"))
        self.lbl_hint.config(text=self.t("support_hint"))
        self._draw(self._spells() if self.rows else self.account.support.spells)
        self.mframe.config(text=f" {self.t('sec_support_members')} ")
        self.btn_read.config(text=self.t("support_read_party"))
        self.btn_del.config(text=self.t("support_member_del"))
        self.lbl_mname.config(text=self.t("support_member_name"))
        self.lbl_mheal.config(text=self.t("support_member_heal"))
        self.lbl_mhint.config(text=self.t("support_member_hint"))
        self._members_pick()

    def set_busy(self, running):
        if not running:
            self._members_pick()  # a hunt may have met new members
        for child in self.table.winfo_children():
            try:
                child.config(state="disabled" if running else ("readonly" if isinstance(child, ttk.Combobox)
                                                                else "normal"))
            except tk.TclError:
                pass

"""Giai đoạn B/C: the Support tab (AccountSettings.support) - the wizard's skills and who gets them.

rc13.11 (customer: the old table / per-member ticks could not set a time or an HP % per member):
A. "skills" - one row per skill, like the Skills tab: on, name (data/support/icons or typed), page, key (required: a row
   without one is red and never on), for (self / party / both), every (s; 0 = by HP), HP below %, stop under my MP %,
   MP cost (0 = learned), ↑↓ (row order = buff priority), ✕. Top: on/off, danger HP %.
B. "per member" - "read party panel" adds the names of rows 2-7 (known by the picture of the name,
   party_bars.sig_image); each member: name, heal % (0 = the skill's), "+ add buff" (only party / both skills of A),
   each buff with its own every / HP below (0 = the skill's), ↑↓, ✕.
C. one status line per skill from ctx.state["support_status"] (features/support.plan), refreshed on the UI poll.
A green line says when a v1 config was migrated (SupportSettings.migrated)."""
import os
import tkinter as tk
from tkinter import ttk

import cv2

from ...characters.base import HOTKEYS
from ...config.models import HOTBAR_PAGES, SUPPORT_TARGETS, SupportSpell
from ...features.support import ICON_DIR
from ...vision import party_bars
from .base import Panel

COLS = ("on", "name", "page", "key", "target", "every", "hp", "mpstop", "mpneed", "learned")


def icon_names():
    try:
        return sorted(os.path.splitext(n)[0] for n in os.listdir(ICON_DIR) if n.endswith(".png"))
    except OSError:
        return []


def member_skill_choices(spells):
    """rc13.11: the skills a member's "+ add buff" offers - party / both rows of the table that have a name."""
    out = []
    for s in spells:
        if s.target in ("party", "both") and s.icon and s.icon not in out:
            out.append(s.icon)
    return out


def _num(var, default, lo, hi, kind=int):
    try:
        return min(hi, max(lo, kind(var.get())))
    except (tk.TclError, ValueError):
        return default


class SupportPanel(Panel):
    def build(self):
        self.enabled = tk.BooleanVar(value=True)
        self.danger = tk.IntVar(value=50)
        self.frame = ttk.LabelFrame(self.parent, text=" ", padding=6)
        self.frame.pack(fill="x", padx=8, pady=3)
        top = ttk.Frame(self.frame)
        top.pack(fill="x")
        self.chk_enabled = ttk.Checkbutton(top, variable=self.enabled, command=self.tab.request_save)
        self.chk_enabled.pack(side="left")
        self.lbl_danger = ttk.Label(top)
        self.lbl_danger.pack(side="left", padx=(16, 0))
        ttk.Spinbox(top, from_=0, to=95, increment=5, textvariable=self.danger, width=4,
                    command=self.tab.request_save).pack(side="left", padx=4)
        self.lbl_migrated = ttk.Label(self.frame, foreground="#1a7f1a")
        self.lbl_owned = ttk.Label(self.frame, foreground="#c00000", wraplength=760, justify="left")  # rc13.11.1
        self.lbl_owned.pack(anchor="w")
        self.table = ttk.Frame(self.frame)
        self.table.pack(fill="x", pady=(6, 0))
        self.btn_add = ttk.Button(self.frame, command=self.add_row)
        self.btn_add.pack(anchor="w", pady=(4, 0))
        self.lbl_hint = ttk.Label(self.frame, foreground="#555", wraplength=760, justify="left")
        self.lbl_hint.pack(anchor="w")
        self.rows = []
        self.mframe = ttk.LabelFrame(self.parent, text=" ", padding=6)
        self.mframe.pack(fill="x", padx=8, pady=3)
        mtop = ttk.Frame(self.mframe)
        mtop.pack(fill="x")
        self.btn_read = ttk.Button(mtop, command=self.read_party)
        self.btn_read.pack(side="left")
        self.btn_clean = ttk.Button(mtop, command=self.clean_members)  # rc13.11.1
        self.btn_clean.pack(side="left", padx=(8, 0))
        self.lbl_absent = ttk.Label(self.mframe, foreground="#c00000", wraplength=760, justify="left")
        self.lbl_absent.pack(anchor="w")
        self.lbl_mhint = ttk.Label(self.mframe, foreground="#555", wraplength=760, justify="left")
        self.lbl_mhint.pack(anchor="w", pady=(3, 0))
        self.mblocks = ttk.Frame(self.mframe)
        self.mblocks.pack(fill="x", pady=(4, 0))
        self.mvars, self._pics = [], []
        self.sframe = ttk.LabelFrame(self.parent, text=" ", padding=6)
        self.sframe.pack(fill="x", padx=8, pady=3)
        self.lbl_status = ttk.Label(self.sframe, justify="left")
        self.lbl_status.pack(anchor="w")

    # ---------------------------------------------------------------- A. skills
    def _target_labels(self):
        return [self.t(f"support_target_{t}") for t in SUPPORT_TARGETS]

    def _draw(self, spells):
        for child in self.table.winfo_children():
            child.destroy()
        for c, name in enumerate(COLS):
            ttk.Label(self.table, text=self.t(f"support_col_{name}"), foreground="#333").grid(row=0, column=c, padx=1)
        self.rows = []
        save = lambda *_a: self.tab.request_save()  # noqa: E731
        for i, spell in enumerate(spells, start=1):
            v = {"enabled": tk.BooleanVar(value=spell.enabled), "icon": tk.StringVar(value=spell.icon),
                 "page": tk.StringVar(value=spell.page), "key": tk.StringVar(value=spell.key),
                 "target": tk.StringVar(value=self._target_labels()[SUPPORT_TARGETS.index(spell.target)]),
                 "every": tk.IntVar(value=int(spell.repeat_sec or spell.duration)),
                 "hp": tk.IntVar(value=spell.hp_below), "mpstop": tk.IntVar(value=spell.mp_stop_pct),
                 "mpneed": tk.IntVar(value=spell.mp_need), "spell": spell}
            ttk.Checkbutton(self.table, variable=v["enabled"], command=save).grid(row=i, column=0)
            name = ttk.Combobox(self.table, textvariable=v["icon"], values=icon_names(), width=13)  # typed = ok
            name.grid(row=i, column=1, padx=1)
            name.bind("<<ComboboxSelected>>", save)
            name.bind("<FocusOut>", save)
            for col, key, values, width in ((2, "page", HOTBAR_PAGES, 3), (3, "key", ("",) + tuple(HOTKEYS), 4),
                                            (4, "target", self._target_labels(), 17)):
                box = ttk.Combobox(self.table, textvariable=v[key], values=values, width=width, state="readonly")
                box.grid(row=i, column=col, padx=1)
                box.bind("<<ComboboxSelected>>", lambda _e, i=i: (self._mark(i - 1), save()))
                v[key + "_box"] = box
            for col, key, top, step in ((5, "every", 7200, 10), (6, "hp", 100, 5), (7, "mpstop", 95, 5),
                                        (8, "mpneed", 999, 1)):
                spin = ttk.Spinbox(self.table, from_=0, to=top, increment=step, textvariable=v[key], width=5,
                                   command=save)
                spin.grid(row=i, column=col, padx=1)
                spin.bind("<FocusOut>", save)
            # rc13.11.1: the MP cost learned in the hunt for this slot (the typed "MP need" wins) + forget it
            v["learned"] = ttk.Label(self.table, text=self._learned(spell), width=5, anchor="e")
            v["learned"].grid(row=i, column=9, padx=1)
            for col, text, cmd in ((10, "⟲", lambda i=i: self.clear_learned(i - 1)),
                                   (11, "↑", lambda i=i: self.move(i - 1, -1)), (12, "↓", lambda i=i: self.move(i - 1, 1)),
                                   (13, "✕", lambda i=i: self.delete_row(i - 1))):
                ttk.Button(self.table, text=text, width=2, command=cmd).grid(row=i, column=col)
            v["warn"] = ttk.Label(self.table, foreground="#c00000")
            v["warn"].grid(row=i, column=14, sticky="w", padx=(4, 0))
            self.rows.append(v)
            self._mark(i - 1)

    def _learned(self, spell):
        return str((self.account.spell_mp or {}).get(f"{spell.page}:{spell.key}", "-"))

    def clear_learned(self, i):
        """rc13.11.1 "clear learned MP": forget the slot's learned cost (and this hunt's samples / need)."""
        v = self.rows[i]
        slot = f"{v['page'].get()}:{v['key'].get()}"
        self.account.spell_mp.pop(slot, None)
        mana = self.tab.session.ctx.state.get("mana") or {}
        for part in ("need", "samples"):
            (mana.get(part) or {}).pop(slot, None)
        v["learned"].config(text="-")
        self.tab.request_save()

    def _mark(self, i):
        """A row without a key is red ("no key") and cannot be on."""
        v = self.rows[i]
        missing = not v["key"].get()
        v["warn"].config(text=self.t("support_no_key") if missing else "")
        if missing:
            v["enabled"].set(False)

    def _spells(self):
        out = []
        for v in self.rows:
            target = v["target_box"].current()
            out.append(SupportSpell.from_dict({
                "icon": v["icon"].get().strip(), "page": v["page"].get(), "key": v["key"].get(),
                "target": SUPPORT_TARGETS[target] if target >= 0 else "party", "enabled": v["enabled"].get(),
                "repeat_sec": _num(v["every"], 0.0, 0.0, 7200.0, float), "hp_below": _num(v["hp"], 100, 1, 100),
                "mp_stop_pct": _num(v["mpstop"], 0, 0, 95), "mp_need": _num(v["mpneed"], 0, 0, 999),
                "order": v["spell"].order}))
        return out

    def move(self, i, step):
        spells = self._spells()
        j = i + step
        if 0 <= j < len(spells):
            spells[i], spells[j] = spells[j], spells[i]
            self._draw(spells)
            self.tab.request_save()

    def delete_row(self, i):
        spells = self._spells()
        del spells[i]
        self._draw(spells)
        self.tab.request_save()

    def add_row(self):
        self._draw(self._spells() + [SupportSpell(enabled=False, repeat_sec=120.0)])

    # ---------------------------------------------------------------- B. per member
    def _members(self):
        return [m for m in self.account.support.members if m.sig != "self"]

    def _member_draw(self):
        for child in self.mblocks.winfo_children():
            child.destroy()
        self.mvars, self._pics = [], []
        members = self._members()
        if not members:
            ttk.Label(self.mblocks, text=self.t("support_member_none"), foreground="#555").pack(anchor="w")
        choices = member_skill_choices(self.account.support.spells)
        for m in members:
            box = ttk.Frame(self.mblocks, padding=(0, 3))
            box.pack(fill="x", pady=2)
            head = ttk.Frame(box)
            head.pack(fill="x")
            pic = self._picture(m.sig)
            self._pics.append(pic)
            ttk.Label(head, image=pic or "", text="" if pic else "?").pack(side="left")
            v = {"m": m, "name": tk.StringVar(value=m.name), "heal": tk.IntVar(value=m.heal_pct), "buffs": [],
                 "add": tk.StringVar()}
            ttk.Label(head, text=self.t("support_member_name")).pack(side="left", padx=(6, 0))
            ent = ttk.Entry(head, textvariable=v["name"], width=12)
            ent.pack(side="left", padx=4)
            ent.bind("<FocusOut>", lambda _e: self._member_store())
            ttk.Label(head, text=self.t("support_member_heal")).pack(side="left", padx=(6, 0))
            ttk.Spinbox(head, from_=0, to=95, increment=5, textvariable=v["heal"], width=4,
                        command=self._member_store).pack(side="left", padx=4)
            add = ttk.Combobox(head, textvariable=v["add"], values=choices, width=13, state="readonly")
            add.pack(side="left", padx=(12, 2))
            ttk.Button(head, text=self.t("support_member_add_buff"),
                       command=lambda v=v: self.add_buff(v)).pack(side="left")
            ttk.Button(head, text=self.t("support_member_del"),
                       command=lambda m=m: self.delete_member(m)).pack(side="right")
            grid = ttk.Frame(box)
            grid.pack(fill="x", padx=(24, 0))
            for j, (icon, every, hp) in enumerate(m.buffs):
                b = {"icon": icon, "every": tk.IntVar(value=int(every)), "hp": tk.IntVar(value=int(hp))}
                ttk.Label(grid, text=icon, width=14).grid(row=j, column=0, sticky="w")
                for col, key, top, step in ((1, "every", 7200, 10), (3, "hp", 100, 5)):
                    ttk.Label(grid, text=self.t("support_col_every" if key == "every" else "support_col_hp")).grid(
                        row=j, column=col, sticky="e", padx=(8, 0))
                    spin = ttk.Spinbox(grid, from_=0, to=top, increment=step, textvariable=b[key], width=5,
                                       command=self._member_store)
                    spin.grid(row=j, column=col + 1, padx=2)
                    spin.bind("<FocusOut>", lambda _e: self._member_store())
                for col, text, cmd in ((5, "↑", lambda m=m, j=j: self.move_buff(m, j, -1)),
                                       (6, "↓", lambda m=m, j=j: self.move_buff(m, j, 1)),
                                       (7, "✕", lambda m=m, j=j: self.delete_buff(m, j))):
                    ttk.Button(grid, text=text, width=2, command=cmd).grid(row=j, column=col)
                v["buffs"].append(b)
            self.mvars.append(v)

    def _picture(self, sig):
        img = party_bars.sig_image(sig)
        if img is None:
            return None
        png = cv2.imencode(".png", cv2.resize(img.astype("uint8"), None, fx=2, fy=2,
                                              interpolation=cv2.INTER_NEAREST))[1]
        try:
            return tk.PhotoImage(data=png.tobytes(), format="png")
        except tk.TclError:
            return None

    def _member_store(self):
        changed = False
        for v in self.mvars:
            m = v["m"]
            buffs = [[b["icon"], float(_num(b["every"], 0, 0, 7200)), _num(b["hp"], 0, 0, 100)] for b in v["buffs"]]
            new = (v["name"].get().strip(), _num(v["heal"], m.heal_pct, 0, 95), buffs)
            if new != (m.name, m.heal_pct, m.buffs):
                m.name, m.heal_pct, m.buffs = new
                changed = True
        if changed:
            self.tab.request_save()

    def add_buff(self, v):
        icon = v["add"].get()
        self._member_store()
        if icon and not v["m"].entry(icon):
            v["m"].buffs.append([icon, 0.0, 0])  # 0 / 0 = the skill row's every / HP below
            self._member_draw()
            self.tab.request_save()

    def move_buff(self, m, j, step):
        self._member_store()
        k = j + step
        if 0 <= k < len(m.buffs):
            m.buffs[j], m.buffs[k] = m.buffs[k], m.buffs[j]
            self._member_draw()
            self.tab.request_save()

    def delete_buff(self, m, j):
        self._member_store()
        del m.buffs[j]
        self._member_draw()
        self.tab.request_save()

    def delete_member(self, m):
        self._member_store()
        self.account.support.members.remove(m)
        self._member_draw()
        self.tab.request_save()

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
        self._member_store()
        session.support.identify(party_bars.read_panel(frame), register=1)
        self._member_draw()
        self.tab.request_save()

    def clean_members(self):
        """rc13.11.1: drop the members without a typed name and without their own buffs (noise reads)."""
        self._member_store()
        self.tab.session.support.clean_members()
        self._member_draw()
        self.tab.request_save()

    # ---------------------------------------------------------------- C. status
    def status_lines(self, status):
        lines = []
        for page, key, name, state, who, sec in status or ():
            slot, name = f"{page}-{key or '?'}", name or "?"
            if state == "next":
                who = self.t("support_member_self") if who == "self" else who
                lines.append(self.t("support_st_next", slot=slot, name=name, who=who, sec=sec))
            else:
                lines.append(self.t(f"support_st_{state}", slot=slot, name=name))
        return lines

    # ---------------------------------------------------------------- Panel
    def load(self):
        s = self.account.support
        self.enabled.set(s.enabled)
        self.danger.set(s.danger_pct)
        self._draw(s.spells)
        self._member_draw()
        self._migrated()

    def _migrated(self):
        if getattr(self.account.support, "migrated", None):
            self.lbl_migrated.config(text=self.t("support_migrated"))
            self.lbl_migrated.pack(anchor="w", before=self.table)
        else:
            self.lbl_migrated.pack_forget()

    def store(self):
        s = self.account.support
        s.enabled = self.enabled.get()
        s.danger_pct = _num(self.danger, s.danger_pct, 0, 95)
        s.spells = self._spells()
        self._member_store()

    def apply_language(self):
        self.frame.config(text=f" {self.t('sec_support')} ")
        self.chk_enabled.config(text=self.t("support_enabled"))
        self.lbl_danger.config(text=self.t("support_danger"))
        self.btn_add.config(text=self.t("support_add"))
        self.lbl_hint.config(text=self.t("support_hint"))
        self._draw(self._spells() if self.rows else self.account.support.spells)
        self.mframe.config(text=f" {self.t('sec_support_members')} ")
        self.btn_read.config(text=self.t("support_read_party"))
        self.btn_clean.config(text=self.t("support_clean_members"))
        self.lbl_mhint.config(text=self.t("support_member_hint"))
        self._member_store()
        self._member_draw()
        self.sframe.config(text=f" {self.t('sec_support_status')} ")
        self._migrated()

    def set_busy(self, running):
        state = self.tab.session.ctx.state
        self.lbl_status.config(text="\n".join(self.status_lines(state.get("support_status"))))
        absent = state.get("support_absent") or []  # rc13.11.1
        self.lbl_absent.config(text=self.t("support_absent", names=", ".join(absent)) if absent else "")
        owned = self.account.support_keys()
        dup = [f"{self.account.buff(k).page}-{k}" for k in HOTKEYS if self.account.buff(k).enabled
               and self.account.buff(k).skill_id and (self.account.buff(k).page, k) in owned]
        self.lbl_owned.config(text=self.t("support_owns_key", slots=", ".join(dup)) if dup else "")
        if running == getattr(self, "_busy", None):
            return
        self._busy = running
        if not running:
            self._member_draw()  # a hunt may have met new members
        for child in self.table.winfo_children():
            try:
                # the name box (width 13) takes a typed name; the other boxes are pick-only
                child.config(state="disabled" if running else ("readonly" if isinstance(child, ttk.Combobox)
                                                                and child.cget("width") != 13 else "normal"))
            except tk.TclError:
                pass

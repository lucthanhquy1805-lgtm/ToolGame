"""Giai đoạn B/C: the Support tab (AccountSettings.support) - the wizard's skills and who gets them.

rc13.11 (customer: the old table / per-member ticks could not set a time or an HP % per member):
A. "skills" - one row per skill, like the Skills tab: on, name (data/support/icons or typed), page, key (required: a row
   without one is red and never on), for (self / party / both), every (s; 0 = by HP), HP below %, stop under my MP %,
   MP cost (0 = learned), ↑↓ (row order = buff priority), ✕. Top: on/off, danger HP %.
B. "per member" - "read party panel" adds the names of rows 2-7 (known by the picture of the name,
   party_bars.sig_image); each member: name, heal % (0 = the skill's), "+ add buff" (only party / both skills of A),
   each buff with its own every / HP below (0 = the skill's), ↑↓, ✕.
C. one status line per skill from ctx.state["support_status"] (features/support.plan), refreshed on the UI poll.
A green line says when a v1 config was migrated (SupportSettings.migrated).
rc13.11.3 (customer: nothing fixed by name): "name" is free text, "Loại" (heal / self / party / both) says how it is
pressed, "last" = the row's last result (ok / no effect / waiting for MP / members far), "📷" captures the picture
of the buff that shows on our column after the user presses the key by hand (optional proof); a red line when the
migration turned a row off, a yellow one per row whose presses did nothing 3 times, "members in range n/m"."""
import os
import time
import tkinter as tk
from tkinter import messagebox, ttk

import cv2

from ...characters.base import HOTKEYS
from ...config.models import HOTBAR_PAGES, SUPPORT_KINDS, SupportSpell
from ...features.support import CAPTURE_DIR, config_warnings
from ...vision import buff_column, party_bars
from .base import Panel, Tooltip

COLS = ("on", "name", "page", "key", "kind", "every", "hp", "mpstop", "mpneed", "learned", "last")
CAPTURE_SEC = 10.0  # rc13.11.3: "📷" waits this long for the user's key press in the game


PIC_W = 220  # rc13.11.21: px a member's name picture may take on the tab


def member_skill_choices(spells):
    """rc13.11: the skills a member's "+ add buff" offers - party / both buff rows with a key, as "page:key name"
    (rc13.11.3: a member's entry keeps the slot, the name is only shown)."""
    out = []
    for s in spells:
        if s.role == "buff" and s.target in ("party", "both") and s.key and f"{s.slot} {s.label}" not in out:
            out.append(f"{s.slot} {s.label}" if s.label != s.slot else s.slot)
    return out


def spell_from_row(old, name, icon, page, key, kind, **rest):
    """rc13.11.3: one table row -> SupportSpell; "Loại" = role + target (a heal keeps its own target, else both)."""
    role = kind if kind in ("heal", "cure") else "buff"  # rc13.11.8: cure (Giải độc) is pressed like a heal
    target = (old.target if old.role in ("heal", "cure") else "both") if role != "buff" else kind
    return SupportSpell.from_dict(dict(rest, role=role, name=name, icon=icon, page=page, key=key, target=target,
                                       order=old.order, duration=old.duration, learned=old.learned))


def _num(var, default, lo, hi, kind=int):
    try:
        return min(hi, max(lo, kind(var.get())))
    except (tk.TclError, ValueError):
        return default


class SupportPanel(Panel):
    def build(self):
        self.enabled = tk.BooleanVar(value=True)
        self.danger = tk.IntVar(value=50)
        self.between = tk.IntVar(value=5)  # rc13.11.19
        self.miss_warn = tk.DoubleVar(value=3.0)  # rc13.11.32
        self.dead_retry = tk.DoubleVar(value=5.0)
        self.max_wait = tk.DoubleVar(value=8.0)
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
        self.lbl_between = ttk.Label(top)
        self.lbl_between.pack(side="left", padx=(16, 0))
        ttk.Spinbox(top, from_=0, to=600, textvariable=self.between, width=4,
                    command=self.tab.request_save).pack(side="left", padx=4)
        self.lbl_miss = ttk.Label(top)  # rc13.11.32
        self.lbl_miss.pack(side="left", padx=(16, 0))
        ttk.Spinbox(top, from_=0, to=60, increment=1, textvariable=self.miss_warn, width=4,
                    command=self.tab.request_save).pack(side="left", padx=4)
        Tooltip(self.lbl_miss, lambda: self.t("support_heal_miss_tip"))
        top2 = ttk.Frame(self.frame)  # rc13.11.32
        top2.pack(fill="x", pady=(4, 0))
        self.lbl_max_wait, self.lbl_dead_retry = ttk.Label(top2), ttk.Label(top2)
        for lbl, var, top, tip in ((self.lbl_max_wait, self.max_wait, 600, "support_max_wait_tip"),
                                   (self.lbl_dead_retry, self.dead_retry, 120, "support_dead_retry_tip")):
            lbl.pack(side="left", padx=(0 if lbl is self.lbl_max_wait else 16, 0))
            ttk.Spinbox(top2, from_=0, to=top, increment=1, textvariable=var, width=4,
                        command=self.tab.request_save).pack(side="left", padx=4)
            Tooltip(lbl, lambda k=tip: self.t(k))
        self.lbl_migrated = ttk.Label(self.frame, foreground="#1a7f1a")
        self.lbl_owned = ttk.Label(self.frame, foreground="#b8860b", wraplength=760, justify="left")  # rc13.11.1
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
        self.lbl_sync = ttk.Label(self.mframe, foreground="#e65100", wraplength=760, justify="left")  # rc13.11.43
        self.lbl_sync.pack(anchor="w")
        self.lbl_new = ttk.Label(self.mframe, foreground="#b07800", wraplength=760, justify="left")  # rc13.11.43 A2
        self.lbl_new.pack(anchor="w")
        self.confirm = messagebox.askyesno  # rc13.11.43: tests answer for the user
        self.lbl_cfg = ttk.Label(self.mframe, foreground="#e65100", wraplength=760, justify="left")  # rc13.11.32
        self.lbl_cfg.pack(anchor="w")
        self.lbl_hidden = ttk.Label(self.mframe, foreground="#e65100", wraplength=760, justify="left")  # rc13.11.21
        self.lbl_hidden.pack(anchor="w")
        self.lbl_mhint = ttk.Label(self.mframe, foreground="#555", wraplength=760, justify="left")
        self.lbl_mhint.pack(anchor="w", pady=(3, 0))
        self.mblocks = ttk.Frame(self.mframe)
        self.mblocks.pack(fill="x", pady=(4, 0))
        self.mvars, self._pics = [], []
        self.sframe = ttk.LabelFrame(self.parent, text=" ", padding=6)
        self.sframe.pack(fill="x", padx=8, pady=3)
        self.lbl_party = ttk.Label(self.sframe, justify="left")  # rc13.11.3
        self.lbl_party.pack(anchor="w")
        self.lbl_no_effect = ttk.Label(self.sframe, foreground="#b07800", wraplength=760, justify="left")
        self.lbl_needs = ttk.Label(self.sframe, foreground="#b07800", wraplength=760, justify="left")  # rc13.11.4
        self.lbl_needs.pack(anchor="w")
        self.lbl_no_effect.pack(anchor="w")
        self.lbl_status = ttk.Label(self.sframe, justify="left")
        self.lbl_status.pack(anchor="w")
        self.mtable = ttk.Treeview(self.sframe, show="headings", height=7)  # rc13.11.15: member x buff

    def _draw_members(self, rows, match=()):
        """rc13.11.15: state["support_members"] as a table: name, then one column per buff."""
        if not rows or not rows[0][1]:
            self.mtable.pack_forget()
            return
        heads = [self.t("support_member_name"), self.t("support_col_match")] + [c[0] for c in rows[0][1]]
        cols = [str(i) for i in range(len(heads))]
        if list(self.mtable["columns"]) != cols:
            self.mtable["columns"] = cols
        for c, text in zip(cols, heads):
            self.mtable.heading(c, text=text)
            self.mtable.column(c, width=110, anchor="w")
        self.mtable.delete(*self.mtable.get_children())
        for i, (name, cells) in enumerate(rows):
            self.mtable.insert("", "end", values=[name, (match[i] if i < len(match) else "") or "?"] + [
                self.t(f"support_cell_{state}", sec=sec) for _label, state, sec in cells])
        self.mtable.pack(fill="x", pady=(4, 0))

    # ---------------------------------------------------------------- A. skills
    def _kind_labels(self):
        return [self.t(f"support_kind_{k}") for k in SUPPORT_KINDS]

    def _draw(self, spells):
        for child in self.table.winfo_children():
            child.destroy()
        for c, name in enumerate(COLS):
            ttk.Label(self.table, text=self.t(f"support_col_{name}"), foreground="#333").grid(row=0, column=c, padx=1)
        self.rows = []
        save = lambda *_a: self.tab.request_save()  # noqa: E731
        for i, spell in enumerate(spells, start=1):
            v = {"enabled": tk.BooleanVar(value=spell.enabled), "name": tk.StringVar(value=spell.name),
                 "icon": spell.icon, "page": tk.StringVar(value=spell.page), "key": tk.StringVar(value=spell.key),
                 "kind": tk.StringVar(value=self._kind_labels()[SUPPORT_KINDS.index(spell.kind)]),
                 "every": tk.IntVar(value=int(spell.repeat_sec or spell.duration)),
                 "hp": tk.IntVar(value=spell.hp_below), "mpstop": tk.IntVar(value=spell.mp_stop_pct),
                 "mpneed": tk.IntVar(value=spell.mp_need), "spell": spell}
            ttk.Checkbutton(self.table, variable=v["enabled"], command=save).grid(row=i, column=0)
            name = ttk.Entry(self.table, textvariable=v["name"], width=14)  # rc13.11.3: free text, only for the user
            name.grid(row=i, column=1, padx=1)
            name.bind("<FocusOut>", save)
            for col, key, values, width in ((2, "page", HOTBAR_PAGES, 3), (3, "key", ("",) + tuple(HOTKEYS), 4),
                                            (4, "kind", self._kind_labels(), 15)):
                box = ttk.Combobox(self.table, textvariable=v[key], values=values, width=width, state="readonly")
                box.grid(row=i, column=col, padx=1)
                box.bind("<<ComboboxSelected>>", lambda _e, i=i, key=key: (self._picked(i - 1, key), save()))
                v[key + "_box"] = box
            for col, key, top, step in ((5, "every", 7200, 10), (6, "hp", 100, 5), (7, "mpstop", 95, 5),
                                        (8, "mpneed", 999, 1)):
                spin = ttk.Spinbox(self.table, from_=0, to=top, increment=step, textvariable=v[key], width=5,
                                   command=save)
                spin.grid(row=i, column=col, padx=1)
                spin.bind("<FocusOut>", save)
                v[key + "_spin"] = spin
            # rc13.11.1: the MP cost learned in the hunt for this slot (the typed "MP need" wins) + forget it
            v["learned"] = ttk.Label(self.table, text=self._learned(spell), width=5, anchor="e")
            v["learned"].grid(row=i, column=9, padx=1)
            v["last"] = ttk.Label(self.table, text="-")  # rc13.11.3: refreshed on the UI poll
            v["last"].grid(row=i, column=10, padx=1)
            for col, text, cmd in ((11, "⟲", lambda i=i: self.clear_learned(i - 1)),
                                   (12, "📷", lambda i=i: self.capture(i - 1)),
                                   (13, "↑", lambda i=i: self.move(i - 1, -1)), (14, "↓", lambda i=i: self.move(i - 1, 1)),
                                   (15, "✕", lambda i=i: self.delete_row(i - 1))):
                ttk.Button(self.table, text=text, width=2, command=cmd).grid(row=i, column=col)
            v["warn"] = ttk.Label(self.table, foreground="#c00000")
            v["warn"].grid(row=i, column=16, sticky="w", padx=(4, 0))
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

    def _kind(self, v):
        kind = v["kind_box"].current()  # rc13.11.13: a text that is in no list keeps the row's type (was: party buff)
        return SUPPORT_KINDS[kind] if kind >= 0 else v["spell"].kind

    def _picked(self, i, key):
        """rc13.11.13: picking a type clears what it does not use (a heal: no clock, a buff: no HP limit)."""
        v = self.rows[i]
        if key == "kind":
            heal = self._kind(v) in ("heal", "cure")
            v["every" if heal else "hp"].set(0 if heal else 100)
            if heal and self._kind(v) == "heal" and _num(v["hp"], 100, 1, 100) >= 100:
                v["hp"].set(70)
            elif not heal and not _num(v["every"], 0, 0, 7200):
                v["every"].set(120)
        self._mark(i)

    def _mark(self, i):
        """A row without a key is red ("no key") and cannot be on. rc13.11.13: the boxes the type does not use are
        locked; an old timed buff with an HP limit is yellow until its type is picked again."""
        v = self.rows[i]
        missing = not v["key"].get()
        kind = self._kind(v)
        buff = kind not in ("heal", "cure")
        conflict = buff and _num(v["every"], 0, 0, 7200) > 0 and _num(v["hp"], 100, 0, 100) < 100
        v["warn"].config(text=self.t("support_no_key") if missing else self.t("support_conflict") if conflict else "",
                         background="#ffe066" if conflict and not missing else "",
                         foreground="#c00000" if missing else "#5c4400")
        v["every_spin"].config(state="normal" if buff else "disabled")
        v["hp_spin"].config(state="normal" if kind == "heal" else "disabled")
        if missing:
            v["enabled"].set(False)

    def _spells(self):
        out = []
        for v in self.rows:
            out.append(spell_from_row(
                v["spell"], v["name"].get().strip(), v["icon"], v["page"].get(), v["key"].get(),
                self._kind(v), enabled=v["enabled"].get(),
                repeat_sec=_num(v["every"], 0.0, 0.0, 7200.0, float), hp_below=_num(v["hp"], 100, 1, 100),
                mp_stop_pct=_num(v["mpstop"], 0, 0, 95), mp_need=_num(v["mpneed"], 0, 0, 999)))
        return out

    # ---------------------------------------------------------------- 📷 (rc13.11.3)
    def capture(self, i):
        """Read our buff column, then wait up to CAPTURE_SEC for a new icon there (the user presses the key in the
        game) and keep its picture as this row's proof (CAPTURE_DIR/<page>_<key>.png)."""
        session, v = self.tab.session, self.rows[i]
        if not session.window.attached or not v["key"].get():
            v["last"].config(text=self.t("support_capture_fail"))
            return
        try:
            before = buff_column.column(session.ctx.grabber.grab_bgr(session.ctx.rect())).copy()
        except Exception as exc:  # window gone / minimised
            session.ctx.log(f"capture icon: {exc}")
            return
        v["last"].config(text=self.t("support_capture_wait"))
        self._capture_poll(i, before, time.monotonic() + CAPTURE_SEC)

    def _capture_poll(self, i, before, until):
        session, v = self.tab.session, self.rows[i]
        try:
            pic = buff_column.new_icon(before, buff_column.column(session.ctx.grabber.grab_bgr(session.ctx.rect())))
        except Exception as exc:
            session.ctx.log(f"capture icon: {exc}")
            pic = None
            until = 0
        if pic is not None:
            name = f"{v['page'].get()}_{v['key'].get()}"
            os.makedirs(CAPTURE_DIR, exist_ok=True)
            cv2.imwrite(os.path.join(CAPTURE_DIR, f"{name}.png"), pic)
            v["icon"] = name
            session.support._icons.pop(name, None)
            v["last"].config(text=self.t("support_capture_ok"))
            self.tab.request_save()
        elif time.monotonic() < until:
            self.frame.after(250, lambda: self._capture_poll(i, before, until))
        else:
            v["last"].config(text=self.t("support_capture_fail"))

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
            ttk.Label(head, text=f"#{len(self.mvars) + 1}").pack(side="left", padx=(0, 4))  # the table's "taken for"
            seat = ttk.Label(head, text=self._seat_text(m))  # rc13.11.43: which party panel line this is
            seat.pack(side="left", padx=(0, 4))
            pic = self._picture(m.sig)
            self._pics.append(pic)
            ttk.Label(head, image=pic or "", text="" if pic else "?").pack(side="left")
            v = {"m": m, "name": tk.StringVar(value=m.name), "heal": tk.IntVar(value=m.heal_pct), "buffs": [],
                 "add": tk.StringVar(), "only": tk.BooleanVar(value=m.no_shared), "seat": seat}
            only = ttk.Checkbutton(head, text=self.t("support_member_only"), variable=v["only"],
                                   command=self._member_store)
            only.pack(side="left", padx=(8, 0))
            Tooltip(only, lambda: self.t("support_member_only_tip"))  # rc13.11.32
            ttk.Label(head, text=self.t("support_member_name")).pack(side="left", padx=(6, 0))
            ent = ttk.Entry(head, textvariable=v["name"], width=12)
            ent.pack(side="left", padx=4)
            ent.bind("<FocusOut>", lambda _e: self._member_store())
            heal_lbl = ttk.Label(head, text=self.t("support_member_heal"))
            heal_lbl.pack(side="left", padx=(6, 0))
            Tooltip(heal_lbl, lambda: self.t("support_member_heal_tip"))  # rc13.11.32: only raises the row's limit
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
                shown = next((f"{s.slot} {s.label}" for s in self.account.support.spells if icon in s.refs()), icon)
                ttk.Label(grid, text=shown, width=20).grid(row=j, column=0, sticky="w")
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

    def _seat_text(self, m):
        line = self.tab.session.support.seats().get(m.sig)
        return self.t("support_line", n=line) if line else self.t("support_line_absent")

    def _seats_draw(self):
        """rc13.11.43: "line N" / "absent" per member, yellow for a lit line without own buffs that gets none (A2)."""
        bare = self.tab.session.ctx.state.get("support_new_member") or []
        for v in self.mvars:
            text = self._seat_text(v["m"])
            line = self.tab.session.support.seats().get(v["m"].sig)
            v["seat"].config(text=text, background="#ffe066" if line in bare else "")
        self.lbl_new.config(text="\n".join(self.t("support_new_member", n=n) for n in bare))

    def _picture(self, sig):
        img = party_bars.sig_image(sig)
        if img is None:
            return None
        # rc13.11.21: only the name's own width (the box is 250 px now), x2 for a short one, shrunk to fit PIC_W
        img = img[:, :max(1, party_bars.sig_width(sig) + 2)].astype("uint8")
        k = min(2.0, PIC_W / img.shape[1])
        png = cv2.imencode(".png", cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST if k >= 1
                                              else cv2.INTER_AREA))[1]
        try:
            return tk.PhotoImage(data=png.tobytes(), format="png")
        except tk.TclError:
            return None

    def _member_store(self):
        changed = False
        for v in self.mvars:
            m = v["m"]
            buffs = [[b["icon"], float(_num(b["every"], 0, 0, 7200)), _num(b["hp"], 0, 0, 100)] for b in v["buffs"]]
            new = (v["name"].get().strip(), _num(v["heal"], m.heal_pct, 0, 95), buffs, v["only"].get())
            if new != (m.name, m.heal_pct, m.buffs, m.no_shared):
                m.name, m.heal_pct, m.buffs, m.no_shared = new
                changed = True
        if changed:
            self.tab.request_save()

    def add_buff(self, v):
        icon = v["add"].get()
        self._member_store()
        icon = icon.split(" ", 1)[0]  # rc13.11.3: "page:key name" -> the slot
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

    def read_party(self, clean=False):
        """The names on the party panel now -> members (a new name is added at once). rc13.11.43: then the list = the
        party: the saved members no row shows leave it once the user says yes (nothing when the panel was not read).
        ``clean`` ("clean members"): duplicates merged first."""
        session = self.tab.session
        self._member_store()
        if clean:
            session.support.clean_members()
        rows = None
        if session.window.attached:
            try:
                rows = party_bars.read_panel(session.ctx.grabber.grab_bgr(session.ctx.rect()))
            except Exception as exc:  # window gone / minimised
                session.ctx.log(f"read party panel: {exc}")
        gone, why = session.support.absent_members(rows or [])
        self.lbl_sync.config(text="" if gone is not None else self.t(f"support_sync_{why}"))
        if gone and self.confirm(self.t("support_sync_title"), self._sync_question(gone)):
            session.support.drop_members(gone)
        self._member_draw()
        self.tab.request_save()

    def _sync_question(self, gone):
        s = self.account.support
        lines = []
        for m in gone:
            own = ", ".join(b[0] for b in m.buffs)
            lines.append(f"• {s.member_label(m)}" + (f" ({own})" if own else "") + (" ✓" if m.no_shared else ""))
        return self.t("support_sync_ask", n=len(gone)) + "\n\n" + "\n".join(lines)

    def clean_members(self):
        """rc13.11.43: "clean members" = duplicates merged + the sync of "read party panel"."""
        self.read_party(clean=True)

    # ---------------------------------------------------------------- C. status
    def member_buff_lines(self, items):
        """rc13.11.32: one line per skill of a member's own list - why it does (not) go out."""
        return [self.t(f"support_mb_{st}", skill=skill, who=who, v=v) for skill, who, st, v in items or ()]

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
        self.between.set(s.buff_between_sec)
        self.miss_warn.set(s.heal_miss_warn_sec)
        self.dead_retry.set(s.buff_dead_retry_sec)
        self.max_wait.set(s.buff_max_wait_sec)
        self._draw(s.spells)
        self._member_draw()
        self._migrated()

    def _migrated(self):
        notes = getattr(self.account.support, "migrated", None)
        if notes:
            unsure = [n for n in notes if "OFF" in n]  # rc13.11.3: a row with no time of the user's: turned off
            self.lbl_migrated.config(text=self.t("support_migrated") + "".join(
                "\n" + self.t("support_migrate_unsure", row=n) for n in unsure),
                                     foreground="#c00000" if unsure else "#1a7f1a")
            self.lbl_migrated.pack(anchor="w", before=self.table)
        else:
            self.lbl_migrated.pack_forget()

    def store(self):
        s = self.account.support
        s.enabled = self.enabled.get()
        s.danger_pct = _num(self.danger, s.danger_pct, 0, 95)
        s.buff_between_sec = _num(self.between, s.buff_between_sec, 0, 600)
        s.heal_miss_warn_sec = _num(self.miss_warn, s.heal_miss_warn_sec, 0, 60, float)
        s.buff_dead_retry_sec = _num(self.dead_retry, s.buff_dead_retry_sec, 1, 120, float)
        s.buff_max_wait_sec = _num(self.max_wait, s.buff_max_wait_sec, 0, 600, float)
        s.spells = self._spells()
        self._member_store()

    def apply_language(self):
        self.frame.config(text=f" {self.t('sec_support')} ")
        self.chk_enabled.config(text=self.t("support_enabled"))
        self.lbl_danger.config(text=self.t("support_danger"))
        self.lbl_between.config(text=self.t("support_between"))
        self.lbl_miss.config(text=self.t("support_heal_miss"))
        self.lbl_max_wait.config(text=self.t("support_max_wait"))
        self.lbl_dead_retry.config(text=self.t("support_dead_retry"))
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
        self.lbl_status.config(text="\n".join(self.status_lines(state.get("support_status"))
                                              + self.member_buff_lines(state.get("support_member_buffs"))))
        self._draw_members(state.get("support_members"), state.get("support_match") or ())
        low, hp = config_warnings(self.account.support)  # rc13.11.32
        self.lbl_cfg.config(text="\n".join(([self.t("support_warn_heal_low", names=", ".join(low))] if low else [])
                                           + [self.t("support_warn_buff_hp", member=m, skill=k, pct=p) for m, k, p in hp]))
        if [id(v["m"]) for v in self.mvars] != [id(m) for m in self._members()]:
            self._member_store()
            self._member_draw()  # the hunt met a new member or merged two
        self._seats_draw()
        party = state.get("support_party")  # rc13.11.3
        self.lbl_party.config(text=self.t("support_party_in", n=party[0], m=party[1]) if party else "")
        bad = state.get("support_no_effect") or []
        self.lbl_no_effect.config(text="\n".join(self.t("support_no_effect", row=r) for r in bad))
        self.lbl_needs.config(text="\n".join(self.t("support_needs_target", row=r)
                                             for r in state.get("support_needs_target") or []))
        last, rounds = state.get("support_last") or {}, state.get("support_round") or {}
        for v in self.rows:
            slot = f"{v['page'].get()}:{v['key'].get()}"
            what = last.get(slot)
            if v["last"].cget("text") == self.t("support_capture_wait"):
                continue
            if slot in rounds and v["kind_box"].current() >= SUPPORT_KINDS.index("party"):
                v["last"].config(text=self.round_text(rounds[slot]))
            elif what:
                v["last"].config(text=self.t(f"support_last_{what}"))
        hidden = state.get("party_rows_hidden")  # rc13.11.21: the panel ran out of screen
        self.lbl_hidden.config(text=self.t("support_rows_hidden", n=hidden) if hidden else "")
        absent = state.get("support_absent") or []  # rc13.11.1
        self.lbl_absent.config(text=self.t("support_absent", names=", ".join(absent)) if absent else "")
        owned = self.account.support_keys()
        dup = [f"{self.account.buff(k).page}-{k}" for k in HOTKEYS if self.account.buff(k).active
               and (self.account.buff(k).page, k) in owned]
        self.lbl_owned.config(text=self.t("support_owns_key", slots=", ".join(dup)) if dup else "")
        if running == getattr(self, "_busy", None):
            return
        self._busy = running
        if not running:
            self._member_draw()  # a hunt may have met new members
        for child in self.table.winfo_children():
            try:
                # the name box is an Entry (typed); every Combobox is pick-only
                child.config(state="disabled" if running else ("readonly" if isinstance(child, ttk.Combobox)
                                                                else "normal"))
            except tk.TclError:
                pass
        if not running:
            for i in range(len(self.rows)):
                self._mark(i)  # rc13.11.13: the locked boxes stay locked

    def owed_text(self, who, why, tries=0):
        """rc13.11.5: "row2 (failed, try 3)"."""
        why = self.t("support_owed_" + why)
        return f"{who} ({self.t('support_owed_try', why=why, k=tries) if tries else why})"

    def round_text(self, rd):
        """rc13.11.4: "round 23:47: 3/3 ok · next 24:12" (+ " · owed: row4 (grey)")."""
        hm = lambda t: time.strftime("%H:%M", time.localtime(t))  # noqa: E731
        text = self.t("support_round", at=hm(rd["t"]), ok=rd["ok"], n=rd["n"], next=hm(rd["next"]))
        if rd["owed"]:
            text += self.t("support_round_owed", who=", ".join(self.owed_text(*o) for o in rd["owed"]))
        return text

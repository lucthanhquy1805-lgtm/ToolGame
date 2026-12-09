"""Visual Attack/Buff/Utility skill assignment modal.

rc13.11.12: the Buff tab is a table of the user's own rows (like the Support tab): on, free name (the class skills are
only suggestions - picking one keeps its icon for the proof), page, key, kind, every (s), when, stop under MP %, MP
cost, MP learned (⟲ forgets it), last press, ✕. One row per F-key (``AccountSettings.buff_skills`` is keyed by it)."""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import messagebox, ttk

from ..characters.base import HOTKEYS
from ..config.models import (BUFF_KINDS, BUFF_MP_STOP_HAND, BUFF_WHEN, CAST_ORDERS, HOTBAR_PAGES, AttackSkillSetting,
                             BuffSkillSetting, hotbar_page)
from ..skills.catalog import get_catalog
from ..skills.policy import HEAL_SKILL_ID, is_modal_assignable
from .skill_icons import load_photo_icon
from .skill_summary import BUFF_MAX_SEC, BUFF_MIN_SEC, BUFF_STEP_SEC, validate_skill_draft


class SkillSetupModal:
    """Edit an account's catalog-backed hotkey assignments."""

    def __init__(self, parent, tab):
        self.parent = parent
        self.tab = tab
        self.account = tab.account
        self.catalog = get_catalog()
        self.window = None
        self._rows = {"buff": [], "attack": [], "utility": []}
        # Tk drops images that are not referenced from Python.
        self._photos = []

    def show(self):
        """Create and show the modal window."""
        if self.window is not None and self.window.winfo_exists():
            self.window.lift()
            self.window.focus_set()
            return self

        self.account.ensure_skill_maps()
        self.window = tk.Toplevel(self.parent)
        self.window.title(
            f"{self.tab.t('sec_skill_setup')} - {self._class_display_name()}"
        )
        self.window.geometry("1000x560")
        self.window.minsize(560, 400)
        self.window.transient(self.parent.winfo_toplevel())
        self.window.protocol("WM_DELETE_WINDOW", self._cancel)

        notebook = ttk.Notebook(self.window)
        notebook.pack(fill="both", expand=True, padx=10, pady=(10, 4))
        for role, title_key in (
            ("buff", "tab_buff_skills"),
            ("attack", "tab_attack_skills"),
            ("utility", "tab_utility_skills"),
        ):
            page = ttk.Frame(notebook)
            notebook.add(page, text=self.tab.t(title_key))
            self._build_scrollable_page(page, role)

        buttons = ttk.Frame(self.window)
        buttons.pack(fill="x", padx=10, pady=(4, 10))
        ttk.Button(
            buttons, text=self.tab.t("modal_cancel"), command=self._cancel
        ).pack(side="right", padx=(6, 0))
        ttk.Button(
            buttons, text=self.tab.t("modal_ok"), command=self._apply
        ).pack(side="right")

        self.window.grab_set()
        self.window.focus_set()
        return self

    def _class_display_name(self):
        translator = getattr(self.tab, "translator", None)
        if translator is not None and hasattr(translator, "class_name"):
            return translator.class_name(self.account.character)
        return self.account.character.display_name("en")

    def _build_attack_header(self, page):
        """PLAN 1.6: which click order the client wants for a targeted spell, and what the numbers mean.

        The three orders exist because we cannot test them here: the game PC switches without a rebuild."""
        head = ttk.Frame(page, padding=(6, 4))
        head.pack(fill="x")
        ttk.Label(head, text=f"{self.tab.t('cast_order')}:").pack(side="left")
        labels = {self.tab.t(f"cast_order_{name}"): name for name in CAST_ORDERS}
        self._order_labels = labels
        self._order_var = tk.StringVar(
            master=self.window, value=self.tab.t(f"cast_order_{self.account.cast_order}"))
        ttk.Combobox(head, textvariable=self._order_var, values=list(labels), state="readonly",
                     width=24).pack(side="left", padx=(4, 0))
        # PLAN 0.35: the game PC measured the aiming ellipse arriving a good second after the slot key.
        ttk.Label(head, text=f"{self.tab.t('aim_wait')}:").pack(side="left", padx=(12, 0))
        self._aim_var = tk.StringVar(master=self.window, value=f"{self.account.aim_wait_sec:g}")
        ttk.Entry(head, textvariable=self._aim_var, width=5).pack(side="left", padx=(4, 0))
        ttk.Label(page, text=self.tab.t("attack_page_hint"), foreground="#e65100",
                  padding=(6, 0), wraplength=640).pack(fill="x")
        ttk.Label(page, text=self.tab.t("attack_skills_hint"), foreground="gray",
                  padding=(6, 0), wraplength=640).pack(fill="x")

    def _build_scrollable_page(self, page, role):
        if role == "attack":
            self._build_attack_header(page)
        if role == "buff":
            ttk.Button(page, text=self.tab.t("support_add"), command=lambda: self._add_buff_row()).pack(
                anchor="w", padx=6, pady=(4, 0))
            ttk.Label(page, text=self.tab.t("buff_table_hint"), foreground="gray", padding=(6, 0),
                      wraplength=860).pack(fill="x")
        canvas = tk.Canvas(page, highlightthickness=0)
        scrollbar = ttk.Scrollbar(page, orient="vertical", command=canvas.yview)
        rows = ttk.Frame(canvas)
        window_id = canvas.create_window((0, 0), window=rows, anchor="nw")

        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        rows.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(window_id, width=event.width),
        )

        if role == "buff":
            self._buff_frame = rows
            self._buff_head()
            for key in HOTKEYS:
                b = self.account.buff(key)
                if b.skill_id or b.name:
                    self._add_buff_row(key, b)
            return
        for skill in self._skills_for_role(role):
            self._build_skill_row(rows, role, skill)

    # ---------------------------------------------------------------- rc13.11.12 buff table
    BUFF_COLS = ("on", "name", "page", "key", "kind", "every", "when", "mpstop", "mpneed", "learned", "last")

    def _suggest(self):
        """{shown name: skill id} of the class's buff skills - suggestions for the name box only."""
        if not hasattr(self, "_suggestions"):
            self._suggestions = {(s.get("name_vi") or s["id"]): str(s["id"]) for s in self._skills_for_role("buff")}
        return self._suggestions

    def _buff_head(self):
        for c, name in enumerate(self.BUFF_COLS):
            key = "buff_col_when" if name == "when" else f"support_col_{name}"
            ttk.Label(self._buff_frame, text=self.tab.t(key), foreground="#333").grid(row=0, column=c, padx=1)

    def _add_buff_row(self, key="", b=None):
        new = b is None
        if new:
            stop = 0 if self.account.character_class == "wizard" else BUFF_MP_STOP_HAND
            b = BuffSkillSetting(enabled=True, repeat_sec=600.0, mp_stop_pct=stop)
        rows = self._rows["buff"]
        i = len(rows) + 1
        kinds = [self.tab.t(f"support_kind_{k}") for k in BUFF_KINDS]
        whens = [self.tab.t(f"buff_when_{w}") for w in BUFF_WHEN]
        v = {"enabled": tk.BooleanVar(master=self.window, value=b.enabled),
             "name": tk.StringVar(master=self.window, value=b.label(self.catalog)),
             "skill_id": b.skill_id, "duration": b.duration_sec,
             "f_page": tk.StringVar(master=self.window, value=b.page),
             "f_key": tk.StringVar(master=self.window, value=key),
             "kind": tk.StringVar(master=self.window, value=kinds[BUFF_KINDS.index(b.kind)]),
             "every": tk.IntVar(master=self.window, value=int(b.period())),
             "when": tk.StringVar(master=self.window, value=whens[BUFF_WHEN.index(b.when)]),
             "mpstop": tk.IntVar(master=self.window, value=b.mp_stop_pct),
             "mp_need": tk.IntVar(master=self.window, value=b.mp_need), "widgets": [], "kinds": kinds,
             "whens": whens}
        f = self._buff_frame
        w = [ttk.Checkbutton(f, variable=v["enabled"]),
             ttk.Combobox(f, textvariable=v["name"], values=list(self._suggest()), width=18),
             ttk.Combobox(f, textvariable=v["f_page"], values=list(HOTBAR_PAGES), state="readonly", width=3),
             ttk.Combobox(f, textvariable=v["f_key"], values=("", *HOTKEYS), state="readonly", width=4),
             ttk.Combobox(f, textvariable=v["kind"], values=kinds, state="readonly", width=17),
             ttk.Spinbox(f, from_=BUFF_MIN_SEC, to=BUFF_MAX_SEC, increment=BUFF_STEP_SEC, textvariable=v["every"],
                         width=6),
             ttk.Combobox(f, textvariable=v["when"], values=whens, state="readonly", width=12),
             ttk.Spinbox(f, from_=0, to=95, increment=5, textvariable=v["mpstop"], width=4),
             ttk.Spinbox(f, from_=0, to=999, increment=1, textvariable=v["mp_need"], width=4)]
        v["learned"] = ttk.Label(f, text=self._buff_learned(v), width=5, anchor="e")
        last = ((self._session_state().get("buff_last") or {}).get(key) if key else None)
        w += [v["learned"], ttk.Label(f, text=time.strftime("%H:%M:%S", time.localtime(last)) if last else "-")]
        w += [ttk.Button(f, text="⟲", width=2, command=lambda: self._forget_learned(v)),
              ttk.Button(f, text="✕", width=2, command=lambda: self._delete_buff_row(v))]
        for c, widget in enumerate(w):
            widget.grid(row=i, column=c, padx=1, pady=1)
        v["widgets"] = w
        rows.append(v)
        return v

    def _session_state(self):
        session = getattr(self.tab, "session", None)
        return getattr(getattr(session, "ctx", None), "state", None) or {}

    def _buff_learned(self, v):
        return str((self.account.spell_mp or {}).get(f"{v['f_page'].get()}:{v['f_key'].get()}", "-"))

    def _forget_learned(self, v):
        """The MP cost learned for this slot is forgotten (the Support tab's ⟲)."""
        slot = f"{v['f_page'].get()}:{v['f_key'].get()}"
        self.account.spell_mp.pop(slot, None)
        mana = self._session_state().get("mana") or {}
        for part in ("need", "samples"):
            (mana.get(part) or {}).pop(slot, None)
        v["learned"].config(text="-")

    def _delete_buff_row(self, v):
        for widget in v["widgets"]:
            widget.destroy()
        self._rows["buff"].remove(v)

    def _buff_drafts(self):
        """rc13.11.12: the table's rows -> ({row #: BuffSkillSetting with f_key}, name of an enabled row without a key,
        F-keys used by two rows)."""
        drafts, missing, used, twice = {}, None, set(), set()
        for n, v in enumerate(self._rows["buff"]):
            name = v["name"].get().strip()
            sid = self._suggest().get(name, "")
            if not sid and v["skill_id"] and name == BuffSkillSetting(skill_id=v["skill_id"]).label(self.catalog):
                sid = v["skill_id"]  # an old row whose skill is not in the suggestions of this class
            f_key = v["f_key"].get()
            if not name and not sid:
                if f_key not in HOTKEYS:
                    continue  # an untouched new row: nothing to keep
                # rc13.11.23 (user video, elf: 3 rows F9 / F10 / F11 with the name left empty vanished on Apply and were
                # never pressed): the slot itself names a row without a name
                name = f"{v['f_page'].get()}:{f_key}"
            setting = BuffSkillSetting(enabled=bool(v["enabled"].get()), skill_id=sid,
                                       name="" if sid and name == BuffSkillSetting(skill_id=sid).label(self.catalog)
                                       else name, page=hotbar_page(v["f_page"].get()), duration_sec=v["duration"])
            for field, var, lo, hi in (("repeat_sec", "every", BUFF_MIN_SEC, BUFF_MAX_SEC), ("mp_stop_pct", "mpstop", 0, 95),
                                       ("mp_need", "mp_need", 0, 999)):
                try:
                    setattr(setting, field, type(getattr(setting, field))(max(lo, min(hi, float(v[var].get())))))
                except (tk.TclError, TypeError, ValueError):
                    pass  # half-typed box: keep the default
            setting.kind = BUFF_KINDS[v["kinds"].index(v["kind"].get())] if v["kind"].get() in v["kinds"] else "self"
            setting.when = BUFF_WHEN[v["whens"].index(v["when"].get())] if v["when"].get() in v["whens"] else "always"
            if setting.enabled and f_key not in HOTKEYS:
                missing = missing or name or sid
            if f_key in used:
                twice.add(f_key)
            used.add(f_key)
            setting.f_key = f_key
            drafts[n] = setting
        return drafts, missing, twice - {""}

    def _skills_for_role(self, role):
        skills = list(self.catalog.skills_for(self.account.character_class, role))
        # Basic Heal is driven by the HP panel, never by a hotkey slot here.
        skills = [s for s in skills if str(s.get("id")) != HEAL_SKILL_ID]
        skills.sort(
            key=lambda s: (
                0 if is_modal_assignable(s["id"]) else 1,
                s.get("name_vi") or s["id"],
            )
        )
        return skills

    def _build_skill_row(self, parent, role, skill):
        skill_id = str(skill["id"])
        assignable = is_modal_assignable(skill_id)
        current_key, current = self._current_assignment(role, skill_id)
        if not assignable:
            current_key, current = "", None

        row = ttk.Frame(parent, padding=(6, 5))
        row.pack(fill="x")

        photo = load_photo_icon(self.catalog.icon_path(skill_id), size=32)
        if photo is not None:
            self._photos.append(photo)
        ttk.Label(row, image=photo, width=5).pack(side="left")

        names = skill.get("name_vi") or skill_id
        if skill.get("name_kr"):
            names = f"{names}\n{skill['name_kr']}"
        ttk.Label(row, text=names, width=28).pack(
            side="left", fill="x", expand=True, padx=(4, 8)
        )

        if not assignable:
            # Catalogued but not automated yet: show it, but offer no controls.
            ttk.Label(
                row, text=self.tab.t("skill_under_development"), foreground="gray"
            ).pack(side="left", padx=(8, 0))
            self._rows[role].append({"skill": skill, "assignable": False})
            ttk.Separator(parent).pack(fill="x", padx=6)
            return

        f_page = tk.StringVar(master=self.window,
                              value=current.page if current is not None else HOTBAR_PAGES[0])
        ttk.Combobox(row, textvariable=f_page, values=list(HOTBAR_PAGES), state="readonly",
                     width=4).pack(side="left", padx=(4, 0))
        f_key = tk.StringVar(master=self.window, value=current_key)
        enabled = tk.BooleanVar(
            master=self.window,
            value=bool(current is not None and current.enabled),
        )
        ttk.Combobox(
            row,
            textvariable=f_key,
            values=("", *HOTKEYS),
            state="readonly",
            width=6,
        ).pack(side="left", padx=4)
        ttk.Checkbutton(row, variable=enabled, text=self.tab.t("use_key")).pack(side="left", padx=4)

        row_state = {
            "skill": skill,
            "f_key": f_key,
            "f_page": f_page,
            "enabled": enabled,
            "assignable": True,
        }
        if role == "attack":
            # PLAN 1.6: this slot's own gates. 0 = no limit; cooldown 0 = the class default beat.
            extra = ttk.Frame(parent, padding=(48, 0, 6, 4))
            extra.pack(fill="x")
            for field, label_key, lo, hi, step in (("min_mp", "skill_min_mp", 0, 100, 5),
                                                   ("range_px", "skill_range", 0, 2000, 10),
                                                   ("cooldown", "skill_cooldown", 0.0, 600.0, 0.5),
                                                   ("mp_need", "skill_mp_need", 0, 999, 1)):
                ttk.Label(extra, text=self.tab.t(label_key), foreground="gray").pack(side="left")
                var = tk.DoubleVar(master=self.window,
                                   value=getattr(current, field) if current is not None else 0)
                ttk.Spinbox(extra, from_=lo, to=hi, increment=step, textvariable=var,
                            width=6).pack(side="left", padx=(2, 10))
                row_state[field] = var

        self._rows[role].append(row_state)
        ttk.Separator(parent).pack(fill="x", padx=6)

    def _current_assignment(self, role, skill_id):
        if role == "buff":
            getter = self.account.buff
        elif role == "utility":
            getter = self.account.utility
        else:
            getter = self.account.attack
        for key in HOTKEYS:
            setting = getter(key)
            if setting.skill_id == skill_id:
                return key, setting
        return "", None

    def _build_drafts(self):
        drafts = {"attack": {}, "buff": {}, "utility": {}}
        missing_key_name = None
        drafts["buff"], missing_key_name, self._buff_twice = self._buff_drafts()
        for role in ("attack", "utility"):
            for row in self._rows[role]:
                if not row.get("assignable", True):
                    continue
                skill_id = str(row["skill"]["id"])
                enabled = bool(row["enabled"].get())
                f_key = row["f_key"].get()
                if enabled and f_key not in HOTKEYS:
                    missing_key_name = missing_key_name or row["skill"].get("name_vi") or skill_id
                setting = AttackSkillSetting(enabled=enabled, skill_id=skill_id,
                                             page=hotbar_page(row["f_page"].get()))
                for field, cast in (("min_mp", int), ("range_px", int), ("cooldown", float), ("mp_need", int)):
                    if field in row:
                        try:
                            setattr(setting, field, max(cast(0), cast(row[field].get())))
                        except (tk.TclError, TypeError, ValueError):
                            pass  # half-typed box: keep the default
                setting.f_key = f_key
                drafts[role][skill_id] = setting
        return drafts["attack"], drafts["buff"], drafts["utility"], missing_key_name

    def _apply(self):
        attack_draft, buff_draft, utility_draft, missing_key_name = self._build_drafts()

        if missing_key_name is not None:
            messagebox.showwarning(
                self.tab.t("warn_title"),
                self.tab.t("warn_skill_required", key=missing_key_name),
                parent=self.window,
            )
            return

        conflict_slots = self._conflict_slots(attack_draft, buff_draft, utility_draft)
        if conflict_slots:
            # PLAN 0.45: name the slots and let the user fix them. Clearing the rows here is what lost work:
            # the dialog decided which assignment to throw away, and the warning named a different skill.
            messagebox.showwarning(
                self.tab.t("warn_title"),
                f"{self.tab.t('warn_duplicate_fkey')} ({self._slot_list(conflict_slots)})",
                parent=self.window,
            )
            return

        if self._buff_twice:
            # shortcut: buff_skills is keyed by F-key - one buff row per F-key (any page); a list would lift it
            messagebox.showwarning(self.tab.t("warn_title"),
                                   self.tab.t("warn_buff_same_fkey", keys=", ".join(sorted(self._buff_twice))),
                                   parent=self.window)
            return
        reserved = self._hp_reserved_keys()
        hp_overlap = {
            (setting.page, setting.f_key)
            for draft in (attack_draft, buff_draft, utility_draft)
            for setting in draft.values()
            if setting.enabled and (setting.page, setting.f_key) in reserved
        }
        if hp_overlap:
            # PLAN 0.45: the HP panel owns these slots - say so and change nothing. v21rc5 dropped the skill
            # slot itself, which is how the attack spell disappeared without the user ever deciding.
            messagebox.showwarning(
                self.tab.t("warn_title"),
                " ".join(self._hp_overlap_messages(hp_overlap)
                         or [f"{self.tab.t('warn_duplicate_fkey')} ({self._slot_list(hp_overlap)})"]),
                parent=self.window,
            )
            return

        attack_map = {key: AttackSkillSetting() for key in HOTKEYS}
        buff_map = {key: BuffSkillSetting() for key in HOTKEYS}
        utility_map = {key: AttackSkillSetting() for key in HOTKEYS}
        # PLAN 0.45: Apply rebuilds the maps from the rows, so a slot holding a skill this modal does NOT show
        # (another class's list, a catalog entry that moved) would be wiped without anybody seeing it. Keep those
        # as they are; a row the user did edit overwrites them below.
        for role, getter, target in (("attack", self.account.attack, attack_map),
                                     ("utility", self.account.utility, utility_map)):
            shown = {str(row["skill"]["id"]) for row in self._rows[role]}
            for key in HOTKEYS:
                current = getter(key)
                if current.enabled and current.skill_id and current.skill_id not in shown:
                    target[key] = current
        for setting in attack_draft.values():
            if setting.enabled and setting.f_key in HOTKEYS:
                attack_map[setting.f_key] = AttackSkillSetting(
                    enabled=True, skill_id=setting.skill_id, page=setting.page, min_mp=setting.min_mp,
                    range_px=setting.range_px, cooldown=setting.cooldown, mp_need=setting.mp_need)
        for setting in buff_draft.values():
            if setting.f_key in HOTKEYS:  # rc13.11.12: every row of the table, an off one too (it stays listed)
                buff_map[setting.f_key] = BuffSkillSetting(
                    enabled=setting.enabled, skill_id=setting.skill_id, duration_sec=setting.duration_sec,
                    page=setting.page, repeat_sec=setting.repeat_sec, mp_need=setting.mp_need, name=setting.name,
                    kind=setting.kind, when=setting.when, mp_stop_pct=setting.mp_stop_pct)
        for setting in utility_draft.values():
            if setting.enabled and setting.f_key in HOTKEYS:
                utility_map[setting.f_key] = AttackSkillSetting(enabled=True, skill_id=setting.skill_id,
                                                                 page=setting.page)

        order = getattr(self, "_order_var", None)
        if order is not None:
            self.account.cast_order = self._order_labels.get(order.get(), self.account.cast_order)
        aim = getattr(self, "_aim_var", None)
        if aim is not None:
            try:
                self.account.aim_wait_sec = max(0.0, min(5.0, float(aim.get().replace(",", "."))))
            except ValueError:
                pass
        self.account.attack_skills = attack_map
        self.account.buff_skills = buff_map
        self.account.utility_skills = utility_map
        self.account.enforce_skill_exclusivity()

        self.tab.request_save()
        refresh = getattr(self.tab, "refresh_skill_summary", None)
        if refresh is not None:
            refresh()
        self._destroy()

    def _conflict_slots(self, attack_draft, buff_draft, utility_draft):
        """Hotbar SLOTS (page, key) that appear more than once across enabled drafts."""
        validation = validate_skill_draft(attack_draft, buff_draft, utility_draft)
        if validation is None:
            return set()
        counts = {}
        for draft in (attack_draft, buff_draft, utility_draft):
            for setting in draft.values():
                if not setting.enabled:
                    continue
                key = getattr(setting, "f_key", "")
                if key in HOTKEYS:
                    # PLAN 0.34: F5 on page F1 and F5 on page F2 are two different slots.
                    slot = (setting.page, key)
                    counts[slot] = counts.get(slot, 0) + 1
        # PLAN 0.45: the slot, not the bare key. Returning "F5" cleared the spell on page F2 as well, which is
        # how 27/11 lost the attack spell on the game PC while the buffs on page F1 survived.
        return {slot for slot, count in counts.items() if count > 1}

    def _hp_reserved_keys(self):
        """Hotbar slots the HP panel owns, as (page, key) - PLAN 0.34."""
        health = self.account.health
        slots = set()
        if health.use_skill and health.skill_key in HOTKEYS:
            slots.add((health.skill_page, health.skill_key))
        if health.use_potion and health.potion_key in HOTKEYS:
            slots.add((health.potion_page, health.potion_key))
        return slots

    @staticmethod
    def _slot_list(slots):
        """Slots as the user reads them on the rows: "F2+F5, F1+F7"."""
        return ", ".join(f"{page}+{key}" for page, key in sorted(slots))

    def _hp_overlap_messages(self, overlap_slots):
        health = self.account.health
        messages = []
        checks = (
            (health.use_skill, health.skill_page, health.skill_key, "use_heal_skill"),
            (health.use_potion, health.potion_page, health.potion_key, "use_potion"),
        )
        for active, page, key, kind_key in checks:
            if active and (page, key) in overlap_slots:
                messages.append(
                    self.tab.t(
                        "warn_hp_key_overlap",
                        key=key,
                        kind=self.tab.t(kind_key),
                    )
                )
        return messages

    def _hp_overlap_warnings(self):
        reserved = self._hp_reserved_keys()
        enabled_slots = {
            (getter(key).page, key)
            for key in HOTKEYS
            for getter in (self.account.attack, self.account.buff, self.account.utility)
            if getter(key).enabled
        }
        return self._hp_overlap_messages(reserved & enabled_slots)

    def _cancel(self):
        self._destroy()

    def _destroy(self):
        if self.window is not None:
            try:
                self.window.grab_release()
            except tk.TclError:
                pass
            self.window.destroy()
            self.window = None

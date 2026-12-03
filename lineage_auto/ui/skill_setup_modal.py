"""Visual Attack/Buff/Utility skill assignment modal."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from ..characters.base import HOTKEYS
from ..config.models import CAST_ORDERS, HOTBAR_PAGES, AttackSkillSetting, BuffSkillSetting, hotbar_page
from ..skills.catalog import get_catalog
from ..skills.policy import HEAL_SKILL_ID, is_modal_assignable
from .skill_icons import load_photo_icon
from .skill_summary import (BUFF_MAX_SEC, BUFF_MIN_SEC, BUFF_STEP_SEC, buff_duration_sec, buff_seconds,
                            validate_skill_draft)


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
        self.window.geometry("700x560")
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

        for skill in self._skills_for_role(role):
            self._build_skill_row(rows, role, skill)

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
        default_duration = self.catalog.default_duration_min(skill_id) or 20.0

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
        if role == "buff":
            duration = tk.IntVar(
                master=self.window,
                value=buff_seconds(current.duration_sec if current is not None else default_duration * 60),
            )
            ttk.Spinbox(
                row,
                from_=BUFF_MIN_SEC,
                to=BUFF_MAX_SEC,
                increment=BUFF_STEP_SEC,
                textvariable=duration,
                width=7,
            ).pack(side="left", padx=(4, 1))
            ttk.Label(row, text=self.tab.t("unit_sec")).pack(side="left")
            row_state["duration"] = duration
            # rc13.5: press again exactly this often (0 = by the duration)
            repeat = tk.IntVar(master=self.window, value=int(current.repeat_sec) if current is not None else 0)
            ttk.Label(row, text=self.tab.t("buff_repeat"), foreground="gray").pack(side="left", padx=(6, 1))
            ttk.Spinbox(row, from_=0, to=BUFF_MAX_SEC, increment=BUFF_STEP_SEC, textvariable=repeat,
                        width=6).pack(side="left")
            row_state["repeat"] = repeat
            # rc13.10: the MP this buff costs (empty / 0 = learned in the hunt)
            need = tk.IntVar(master=self.window, value=int(current.mp_need) if current is not None else 0)
            ttk.Label(row, text=self.tab.t("skill_mp_need"), foreground="gray").pack(side="left", padx=(6, 1))
            ttk.Spinbox(row, from_=0, to=999, increment=1, textvariable=need, width=4).pack(side="left")
            row_state["mp_need"] = need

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
        for role in ("attack", "buff", "utility"):
            for row in self._rows[role]:
                if not row.get("assignable", True):
                    continue
                skill_id = str(row["skill"]["id"])
                enabled = bool(row["enabled"].get())
                f_key = row["f_key"].get()
                if enabled and f_key not in HOTKEYS:
                    missing_key_name = row["skill"].get("name_vi") or skill_id
                if role == "buff":
                    try:
                        duration = buff_duration_sec(row["duration"].get())
                    except (tk.TclError, TypeError, ValueError):
                        duration = 1200.0
                    try:
                        repeat = max(0.0, min(BUFF_MAX_SEC, float(row["repeat"].get())))
                    except (tk.TclError, TypeError, ValueError, KeyError):
                        repeat = 0.0
                    setting = BuffSkillSetting(
                        enabled=enabled,
                        skill_id=skill_id,
                        duration_sec=duration,
                        page=hotbar_page(row["f_page"].get()),
                        repeat_sec=repeat,
                    )
                    try:
                        setting.mp_need = max(0, int(row["mp_need"].get()))
                    except (tk.TclError, TypeError, ValueError, KeyError):
                        pass
                else:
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
                                     ("buff", self.account.buff, buff_map),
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
            if setting.enabled and setting.f_key in HOTKEYS:
                buff_map[setting.f_key] = BuffSkillSetting(
                    enabled=True,
                    skill_id=setting.skill_id,
                    duration_sec=setting.duration_sec,
                    page=setting.page,
                    repeat_sec=setting.repeat_sec,
                    mp_need=setting.mp_need,
                )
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

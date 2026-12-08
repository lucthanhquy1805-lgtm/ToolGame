"""HP threshold, heal skill and potion."""
import tkinter as tk
from tkinter import ttk

from ...characters.base import HOTKEYS
from ...config.models import EXTRA_POTION_SLOTS, HOTBAR_PAGES, PotionSetting, hotbar_page
from ...skills import HEAL_SKILL_ID, get_catalog
from ..skill_icons import load_photo_icon
from .base import Panel

COOLDOWN_MAX = PotionSetting.COOLDOWN_MAX


class HealthPanel(Panel):
    def build(self):
        self.threshold = tk.IntVar(value=50)
        self.use_skill = tk.BooleanVar(value=True)
        self.skill_key = tk.StringVar(value="F5")
        self.skill_page = tk.StringVar(value=HOTBAR_PAGES[0])
        self.use_potion = tk.BooleanVar(value=True)
        self.potion_key = tk.StringVar(value="F6")
        self.potion_page = tk.StringVar(value=HOTBAR_PAGES[0])
        self.read_hud = tk.BooleanVar(value=True)
        self.return_town = tk.BooleanVar(value=False)
        self.return_pct = tk.IntVar(value=35)
        self.return_early = tk.BooleanVar(value=True)
        self.return_key = tk.StringVar(value="F8")
        self.return_page = tk.StringVar(value=HOTBAR_PAGES[0])
        self._heal_photo = None

        self.frame = ttk.LabelFrame(self.parent, text=" HP ", padding=6)
        self.frame.pack(fill="x", padx=8, pady=3)

        top = ttk.Frame(self.frame)
        top.pack(fill="x")
        self.lbl_under = ttk.Label(top, text="")
        self.lbl_under.pack(side="left")
        ttk.Spinbox(
            top, from_=10, to=90, increment=5, textvariable=self.threshold,
            width=5, command=self.tab.request_save,
        ).pack(side="left", padx=6)
        ttk.Label(top, text="%").pack(side="left")
        self.chk_hud = ttk.Checkbutton(top, text="", variable=self.read_hud, command=self.tab.request_save)
        self.chk_hud.pack(side="left", padx=(12, 0))  # live HP/MP moved to the bottom bar (UI v7)

        bottom = ttk.Frame(self.frame)
        bottom.pack(fill="x", pady=(4, 0))
        self.chk_skill = ttk.Checkbutton(
            bottom, text="", variable=self.use_skill, command=self.tab.request_save
        )
        self.chk_skill.pack(side="left")
        self.lbl_heal_icon = ttk.Label(bottom)
        self.lbl_heal_icon.pack(side="left", padx=(4, 2))
        self.lbl_heal_name = ttk.Label(bottom, foreground="gray")
        self.lbl_heal_name.pack(side="left", padx=(0, 4))
        ttk.Combobox(
            bottom, textvariable=self.skill_page, values=list(HOTBAR_PAGES), width=3, state="readonly"
        ).pack(side="left", padx=(4, 0))
        ttk.Combobox(
            bottom, textvariable=self.skill_key, values=list(HOTKEYS), width=5, state="readonly"
        ).pack(side="left", padx=4)
        potion = ttk.Frame(self.frame)  # own row: the tool is ~440 px wide now
        potion.pack(fill="x", pady=(4, 0))
        self.chk_potion = ttk.Checkbutton(
            potion, text="", variable=self.use_potion, command=self.tab.request_save
        )
        self.chk_potion.pack(side="left")
        ttk.Combobox(
            potion, textvariable=self.potion_page, values=list(HOTBAR_PAGES), width=3, state="readonly"
        ).pack(side="left", padx=(6, 0))
        ttk.Combobox(
            potion, textvariable=self.potion_key, values=list(HOTKEYS), width=5, state="readonly"
        ).pack(side="left", padx=4)

        town = ttk.Frame(self.frame)
        town.pack(fill="x", pady=(4, 0))
        self.chk_town = ttk.Checkbutton(town, text="", variable=self.return_town, command=self.tab.request_save)
        self.chk_town.pack(side="left")
        ttk.Spinbox(
            town, from_=5, to=90, increment=5, textvariable=self.return_pct,
            width=5, command=self.tab.request_save,
        ).pack(side="left", padx=6)
        ttk.Label(town, text="%").pack(side="left")
        # PLAN 0.34: the page picker does not fit beside the long "return when HP below" label -> own row.
        town_slot = ttk.Frame(self.frame)
        town_slot.pack(fill="x")
        ttk.Label(town_slot, text="", width=3).pack(side="left")
        ttk.Combobox(
            town_slot, textvariable=self.return_page, values=list(HOTBAR_PAGES), width=3, state="readonly"
        ).pack(side="left", padx=(6, 0))
        ttk.Combobox(
            town_slot, textvariable=self.return_key, values=list(HOTKEYS), width=5, state="readonly"
        ).pack(side="left", padx=(2, 0))

        self.chk_early = ttk.Checkbutton(self.frame, text="", variable=self.return_early,
                                         command=self.tab.request_save)
        self.chk_early.pack(anchor="w", padx=(24, 0))

        # PLAN 1.4: extra potion slots: [on] HP/MP < pct% key cooldown s
        self.potion_rows = []
        for _ in range(EXTRA_POTION_SLOTS):
            row = ttk.Frame(self.frame)
            row.pack(fill="x", pady=(4, 0))
            v = {
                "enabled": tk.BooleanVar(value=False), "stat": tk.StringVar(value="HP"),
                "pct": tk.IntVar(value=50), "key": tk.StringVar(value="F7"),
                "page": tk.StringVar(value=HOTBAR_PAGES[0]),
                "cooldown": tk.DoubleVar(value=1.5),
            }
            v["chk"] = ttk.Checkbutton(row, text="", variable=v["enabled"], command=self.tab.request_save)
            v["chk"].pack(side="left")
            ttk.Combobox(row, textvariable=v["stat"], values=("HP", "MP"), width=4, state="readonly").pack(
                side="left", padx=4)
            ttk.Label(row, text="<").pack(side="left")
            ttk.Spinbox(row, from_=5, to=95, increment=5, textvariable=v["pct"], width=5,
                        command=self.tab.request_save).pack(side="left", padx=4)
            ttk.Label(row, text="%").pack(side="left")
            ttk.Combobox(row, textvariable=v["page"], values=list(HOTBAR_PAGES), width=3,
                         state="readonly").pack(side="left", padx=(6, 0))
            ttk.Combobox(row, textvariable=v["key"], values=list(HOTKEYS), width=5, state="readonly").pack(
                side="left", padx=4)
            # PLAN 1.4b: a mana potion is drunk every 10 min (it costs money) -> seconds or minutes, up to 1 h.
            v["lbl_wait"] = ttk.Label(row, text=self.t("potion_wait"))
            v["lbl_wait"].pack(side="left", padx=(4, 2))
            ttk.Spinbox(row, from_=0.1, to=COOLDOWN_MAX, increment=0.5, textvariable=v["cooldown"], width=6,
                        command=self.tab.request_save).pack(side="left")
            v["unit"] = ttk.Combobox(row, values=self._units(), width=6, state="readonly")
            v["unit"].current(0)
            v["unit"].pack(side="left", padx=(2, 0))
            self.potion_rows.append(v)

        self._refresh_heal_skill_badge()

    def _refresh_heal_skill_badge(self):
        """Show pack icon + name for basic Heal (383) beside the F-key picker."""
        catalog = get_catalog()
        skill = catalog.get(HEAL_SKILL_ID) or {}
        name = skill.get("name_vi") or skill.get("name_kr") or HEAL_SKILL_ID
        self.lbl_heal_name.config(text=name)

        path = catalog.icon_path(HEAL_SKILL_ID)
        photo = load_photo_icon(path, size=24) if path else None
        self._heal_photo = photo
        if photo is not None:
            self.lbl_heal_icon.config(image=photo, text="")
        else:
            self.lbl_heal_icon.config(image="", text="")

    def load(self):
        settings = self.account.health
        self.threshold.set(settings.threshold_pct)
        self.use_skill.set(settings.use_skill)
        self.skill_key.set(settings.skill_key)
        self.skill_page.set(settings.skill_page)
        self.use_potion.set(settings.use_potion)
        self.potion_key.set(settings.potion_key)
        self.potion_page.set(settings.potion_page)
        self.read_hud.set(settings.read_hud_numbers)
        self.return_town.set(settings.return_town)
        self.return_pct.set(settings.return_pct)
        self.return_early.set(settings.return_early)
        self.return_key.set(settings.return_key)
        self.return_page.set(settings.return_page)
        for v, potion in zip(self.potion_rows, settings.potions):
            v["enabled"].set(potion.enabled)
            v["stat"].set(potion.stat.upper())
            v["pct"].set(potion.pct)
            v["key"].set(potion.key)
            v["page"].set(potion.page)
            minutes = potion.cooldown >= 60
            v["cooldown"].set(round(potion.cooldown / 60, 2) if minutes else potion.cooldown)
            v["unit"].current(1 if minutes else 0)
        self._refresh_heal_skill_badge()

    def store(self):
        settings = self.account.health
        settings.threshold_pct = int(self.threshold.get())
        settings.use_skill = bool(self.use_skill.get())
        settings.skill_key = self.skill_key.get()
        settings.skill_page = hotbar_page(self.skill_page.get())
        settings.use_potion = bool(self.use_potion.get())
        settings.potion_key = self.potion_key.get()
        settings.potion_page = hotbar_page(self.potion_page.get())
        settings.read_hud_numbers = bool(self.read_hud.get())
        settings.return_town = bool(self.return_town.get())
        settings.return_pct = min(90, max(5, int(self.return_pct.get())))
        settings.return_early = bool(self.return_early.get())
        settings.return_key = self.return_key.get()
        settings.return_page = hotbar_page(self.return_page.get())
        settings.potions = [
            PotionSetting.from_dict({
                "enabled": v["enabled"].get(), "stat": v["stat"].get().lower(), "pct": v["pct"].get(),
                "key": v["key"].get(), "page": v["page"].get(), "cooldown": self._seconds(v),
            })
            for v in self.potion_rows
        ]

    def _units(self):
        return self.t("unit_sec"), self.t("unit_min")

    @staticmethod
    def _seconds(v):
        """The wait typed in a potion row, in seconds (the unit box says seconds or minutes)."""
        try:
            value = float(v["cooldown"].get())
        except (tk.TclError, ValueError):
            value = 1.5
        return value * 60 if v["unit"].current() == 1 else value

    def apply_language(self):
        self.frame.config(text=f" {self.t('sec_hp')} ")
        self.lbl_under.config(text=self.t("hp_under"))
        self.chk_skill.config(text=self.t("use_heal_skill"))
        self.chk_potion.config(text=self.t("use_potion"))
        self.chk_hud.config(text=self.t("read_hud_numbers"))
        self.chk_town.config(text=self.t("return_town"))
        self.chk_early.config(text=self.t("return_early"))
        for i, v in enumerate(self.potion_rows, 1):
            v["chk"].config(text=self.t("extra_potion", n=i))
            v["lbl_wait"].config(text=self.t("potion_wait"))
            unit = v["unit"].current()
            v["unit"].config(values=self._units())
            v["unit"].current(max(0, unit))
        self._refresh_heal_skill_badge()

"""Bottom bar, always visible outside the tabs (UI v7): big Start/Stop for the mode chosen on the Main tab,
a separate Observe button, live HP/MP, short state, stop-key hint."""
import time
import tkinter as tk
from tkinter import ttk

from ... import hunt_maps, monsters
from ...characters.base import CombatStyle
from ...config.models import ScanSettings
from ...runtime import crash_guard
from ...runtime.hard_cases import MAX_MB, MAX_N
from ...runtime.session import SessionState
from .base import Panel

STATE_LABELS = {
    SessionState.STOPPED: ("state_stopped", "gray"),
    SessionState.RUNNING: ("state_running", "green"),
    SessionState.OBSERVING: ("state_observing", "#1565c0"),
    SessionState.DEAD: ("state_dead", "#c62828"),
    SessionState.HUD_LOST: ("state_hud_lost", "#f9a825"),
    SessionState.RETURNED: ("state_returned", "#e65100"),
    SessionState.ERROR: ("state_error", "#c62828"),
}


class ControlPanel(Panel):
    def build(self):
        self.frame = ttk.Frame(self.parent, padding=(8, 4, 8, 6))
        self.frame.pack(side="bottom", fill="x")
        ttk.Separator(self.frame).pack(fill="x", pady=(0, 4))

        buttons = ttk.Frame(self.frame)
        buttons.pack(fill="x")
        self.button = tk.Button(
            buttons, text="Start", bg="#4CAF50", fg="white",
            font=("Segoe UI", 12, "bold"), height=1, command=self.tab.run_selected,
        )
        self.button.pack(side="left", fill="x", expand=True)
        self.btn_observe = tk.Button(buttons, text="Observe", bg="#1565c0", fg="white",
                                     font=("Segoe UI", 10, "bold"), width=12, command=self.tab.toggle_observe)
        self.btn_observe.pack(side="left", fill="y", padx=(6, 0))

        live = ttk.Frame(self.frame)
        live.pack(fill="x", pady=(4, 0))
        self.lbl_live = ttk.Label(live, text="", foreground="#c62828", font=("Segoe UI", 10, "bold"))
        self.lbl_live.pack(side="left")
        self.lbl_mp_live = ttk.Label(live, text="", foreground="#1565c0", font=("Segoe UI", 10, "bold"))
        self.lbl_mp_live.pack(side="left", padx=(12, 0))
        self.lbl_state = ttk.Label(live, text="", foreground="gray")
        self.lbl_state.pack(side="right")
        self.lbl_esc = ttk.Label(self.frame, text="", foreground="gray", wraplength=420)
        self.lbl_esc.pack(anchor="w")
        # PLAN 0.32: without the game minimap the bot cannot score directions; say so while it hunts.
        self.lbl_warn = ttk.Label(self.frame, text="", foreground="#e65100", wraplength=420)
        self.lbl_warn.pack(anchor="w")

    def show_hp(self, percent, value=None):
        if percent is None:
            self.lbl_live.config(text=self.t("hp_idle"))
        elif value:  # PLAN 0.15: "HP 156/190 (82%)" when the HUD text was read
            self.lbl_live.config(text=f"HP {value[0]}/{value[1]} ({percent}%)")
        else:
            self.lbl_live.config(text=self.t("hp_live", hp=percent))

    def show_mp(self, percent, value=None):
        if percent is None:
            self.lbl_mp_live.config(text=self.t("mp_idle"))
        elif value:
            self.lbl_mp_live.config(text=f"MP {value[0]}/{value[1]} ({percent}%)")
        else:
            self.lbl_mp_live.config(text=self.t("mp_live", mp=percent))

    def show_state(self, state, running):
        try:
            # The widget may already be destroyed while the app is closing.
            observing = running and state == SessionState.OBSERVING
            if running:
                self.button.config(text=self.t("stop"), bg="#F44336")
            else:
                mode = self.tab.app.settings.ui.mode
                self.button.config(text=self.t("start_observe" if mode == "observe" else "start_hunt"), bg="#4CAF50")
            self.btn_observe.config(text=self.t("bar_observe_stop" if observing else "bar_observe"),
                                    state="disabled" if running and not observing else "normal")
            key, colour = STATE_LABELS.get(state, ("state_stopped", "gray"))
            self.lbl_state.config(text=self.t(key), foreground=colour)
            warnings = []
            if running and self.tab.session.ctx.state.get("minimap") is False:
                # PLAN 1.7: the hunt range no longer needs the minimap (the walk offset carries the position),
                # but walls / routing still do.
                warnings.append(self.t("warn_no_minimap"))
                if self.account.scan.home_mode == "leader":
                    warnings.append(self.t("warn_minimap_leader"))  # rc13.8: the crown on screen still works
            # PLAN 0.40: on an MP-hungry ground the heal spell empties the MP bar (20261126_101941: 84 -> 2 %).
            if hunt_maps.get(self.account.hunt_map).mp_hungry and not any(
                    p.enabled and p.stat == "mp" for p in self.account.health.potions):
                warnings.append(self.t("warn_no_mp_potion"))
            hc = getattr(self.tab.session.ctx, "hard_cases", None)
            if hc is not None and hc.nearly_full():  # Giai đoạn A: export before the oldest cases are deleted
                n, mb = hc.usage
                warnings.append(self.t("warn_hard_full", n=n, mb=round(mb), max_n=MAX_N, max_mb=MAX_MB))
            # rc12.1: what the hand attack learned this hunt (kept after a stop, cleared by the next start)
            st = self.tab.session.ctx.state
            red = [self.t(k) for k in ("warn_out_of_arrows", "warn_no_damage",
                                       "warn_wizard_suspect", "warn_mp_out") if st.get(k[5:])]
            if st.get("weapon_mismatch"):  # rc13.11.2: the cursor's weapon vs the Main tab weapon, both ways
                red.append(self.t("warn_weapon_mismatch", weapon=self.t(f"weapon_{st['weapon_mismatch']}")))
            if st.get("class_suspect"):  # rc13.5: 034542 - crown (prince) icon on our row, class knight
                red.append(self.t("warn_class_suspect", seen=self.t(f"class_{st['class_suspect']}"),
                                  cls=self.t(f"class_{self.account.character_class}")))
            if getattr(self.account, "map_blocked", None):  # rc13.6: orc_v1 on the purple orcs
                red.append(self.t("warn_map_blocked", model=hunt_maps.BLOCKED.get(self.account.map_blocked,
                                                                           self.account.map_blocked)))
            if self.account.weapon_kind() == "bow" and not self.account.scan.attack_range_px:
                red.append(self.t("warn_need_range"))  # rc13.6: Start refuses a bow without a measured reach
            elif self.account.weapon_kind() == "bow" and not self.account.scan.attack_range_dxy:
                warnings.append(self.t("warn_measure_hand"))  # rc13.11.2: no hand measure = the iso circle only
            for sp in self.account.support_conflicts():  # rc13.11.13
                warnings.append(self.t("warn_support_conflict", slot=sp.slot, kind=self.t(f"support_kind_{sp.kind}"),
                                       every=round(sp.repeat_sec or sp.duration), hp=sp.hp_below))
            if state == SessionState.RETURNED and st.get("town_reason"):  # rc13.11.18
                town = st["town_reason"]
                warnings.insert(0, self.t(f"town_{town['reason']}", **{k: "?" if v is None else v for k, v in town.items()}))
            if running and st.get("no_heal"):
                warnings.append(self.t("warn_no_heal"))
            if st.get("town_failed"):  # rc13.11.17
                red.append(self.t("warn_town_failed", slot=st["town_failed"]))
            if st.get("self_trapped_stop"):  # rc13.11.42: melee_guard stopped the hunt, the knight is shut in
                red.append(self.t("warn_self_trapped", s=st["self_trapped_stop"]))
            if st.get("town_slot_empty"):
                warnings.append(self.t("warn_town_slot_empty", slot=st["town_slot_empty"]))
            if running and st.get("idle_warn"):  # rc13.11.30 (7): standing with monsters on screen
                iw = st["idle_warn"]
                why = iw.get("why") or "other"
                key = f"idle_why_{why}"
                red.append(self.t("warn_idle_boxes", s=iw.get("s"), boxes=iw.get("boxes"),
                                  why=self.t(key) if self.t(key) != key else why))
            if running and (st.get("lure_paused_until") or 0) > time.time():  # rc13.11.35: melee_guard's pull pause
                warnings.append(self.t("warn_lure_paused"))
            if st.get("pull_ineffective"):  # rc13.11.33 E4: 10 lure trips in a row brought nothing - the pause doubled
                warnings.append(self.t("warn_pull_ineffective", s=st["pull_ineffective"]))
            if st.get("mana_wait"):  # rc13.10: spells held back until the MP pays for them (features/mana.py)
                red.append(self.t("warn_mana_wait", keys=", ".join(st["mana_wait"])))
            if st.get("buff_needs_target"):  # rc13.11.12: a key-only Buff tab row that brought up the target picker
                warnings.append(self.t("support_needs_target", row=", ".join(st["buff_needs_target"])))
            if st.get("support_paused"):
                red.append(self.t("warn_support_paused", spells=", ".join(st["support_paused"])))
            if st.get("support_chat_text"):  # rc13.11.7: a typed line in the chat input - never Enter on it
                red.append(self.t("warn_chat_text"))
            if st.get("support_chat_stuck"):  # rc13.11.6: step c's Enter did not close the chat input
                red.append(self.t("warn_chat_stuck"))
            if st.get("support_input_lost"):  # rc13.11.5: wall time the game stopped taking spell keys
                red.append(self.t("warn_input_lost", at=time.strftime("%H:%M", time.localtime(st["support_input_lost"]))))
            scan = self.account.scan
            if st.get("detector_cpu"):  # rc13.11.11 A1: 2 detector crashes in 10 min
                warnings.append(self.t("warn_detector_cpu"))
            if scan.detect_provider != "cpu":  # rc13.11.11 A2 / A3 (runtime/crash_guard)
                if crash_guard.STATE["previous_crash"] and not running:
                    warnings.append(self.t("warn_previous_crash"))
                if crash_guard.STATE["old_driver"]:
                    warnings.append(self.t("warn_gpu_driver", year=crash_guard.STATE["old_driver"]["date"][:4]))
            if (not scan.melee_pull and self.account.character_class in ("knight", "prince")
                    and self.tab.scan.pull_box.winfo_manager()):  # rc13.11.22: only when the box is there to turn on
                warnings.append(self.t("warn_pull_off"))
            if scan.pull_mode and scan.home_mode == "leader":  # rc13.5: off by default, on only by hand
                warnings.append(self.t("warn_pull_leader"))
            if scan.input_size < 416 and hunt_maps.base_key(self.account.hunt_map) in ("blessed_orc", "fallen_blessed"):
                warnings.append(self.t("warn_input_small", size=scan.input_size))  # rc13.5: night 320 lost ~25 %
            low = ScanSettings()  # rc13.11.15 (101410 ran 416 / 1 from its saved config)
            if scan.input_size < low.input_size or scan.detect_fps < low.detect_fps:
                warnings.append(self.t("warn_detect_low", size=scan.input_size, fps=scan.detect_fps,
                                       size0=low.input_size, fps0=low.detect_fps))
            if st.get("map_hud_wrong"):  # the HUD map name is not the zone picked on the Main tab
                warnings.append(self.t("warn_map_hud", seen=st["map_hud_wrong"], picked=self.account.record.real_map))
            ground = self._ground_of_map()
            if ground:  # rc13.3: several 01/12 hunts ran the blessed_orc model on 타락한 축복의 땅
                red.append(self.t("warn_wrong_map", map=self.account.record.real_map,
                                  ground=hunt_maps.get(ground).name_ko))
            empty = self.tab.session.ctx.state.get("potion_empty") if running else None
            if empty:  # PLAN 1.4b
                warnings.append(self.t("warn_potion_empty", slots=", ".join(empty)))
            # PLAN 0.44: a caster standing still with no attack spell cannot do anything (20261127_101929:
            # 68 fights, 0 spells). Warn before the hunt, not only in the log.
            if self.account.weapon_kind() is None and self.account.character.style != CombatStyle.MELEE and not any(
                    self.account.attack(k).enabled and self.account.attack(k).skill_id
                    for k in self.account.attack_skills):
                warnings.append(self.t("warn_in_place_no_skill"))
            # PLAN 0.34: without the aiming cursor the bot cannot tell an armed spell from a dead key press.
            if self.account.cast_order != "click_key" and any(
                    self.account.attack(k).enabled for k in self.account.attack_skills
            ) and not self.tab.session.ctx.cursors.is_registered("cast"):
                warnings.append(self.t("warn_no_cast_cursor"))
            self.lbl_warn.config(text="  ".join(red + warnings), foreground="#d32f2f" if red else "#e65100")
        except tk.TclError:
            return

    def _ground_of_map(self):
        """rc13.3: the hunt map that fits the real map (record.real_map, set from the screen at a hunt start)
        when it is not the one selected, else None. Cached: the catalogs are files."""
        key = (self.account.record.real_map, hunt_maps.base_key(self.account.hunt_map))
        if getattr(self, "_map_check", (None,))[0] != key:
            cat = monsters.for_real_map(key[0])
            self._map_check = (key, cat.hunt_map if cat is not None and cat.hunt_map and cat.hunt_map != key[1]
                               else None)
        return self._map_check[1]

    def apply_language(self):
        self.lbl_esc.config(text=self.t("bar_hint"))
        self.show_hp(self.tab.last_hp, self.tab.session.ctx.state.get("hp_abs") if self.tab.last_hp is not None else None)
        self.show_mp(self.tab.last_mp, self.tab.session.ctx.state.get("mp_abs") if self.tab.last_mp is not None else None)
        self.show_state(self.tab.session.state, self.tab.session.running)

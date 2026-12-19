"""Target scan tuning (AccountSettings.scan, PLAN 0.1)."""
import math
import os
import threading
import time
import tkinter as tk
import traceback
from tkinter import ttk

from ... import hunt_maps
from ...config.models import (ATTACK_RANGE_MAX, CHAT_X, CHAT_Y, GUARD_PX_MAX, GUARD_PX_MIN, INPUT_SIZES,
                              MAX_PROBE_POINTS, MELEE_APPROACHES, MOVE_RANGES, PULL_ROLES, SEARCH_RANGE_MAX)
from ...features.combat import MELEE_NO_DAMAGE_SEC
from .base import Tooltip
from ...features import pull_trip, range_probe
from ...features.targeting import REMEASURE_PX, SWORD_MAX_PX, hand_reach_px, set_reach_px
from ...vision import drift
from ...vision import minimap
from .base import Panel

# (settings field, i18n key, from, to, step, ui scale). Timings in ms, conf in 1/100;
# a tuple instead of a step = the only allowed values.
FIELDS = (
    # Giai đoạn A: the three ranges first
    ("search_range", "scan_search_range", 0, SEARCH_RANGE_MAX, 1, 1),
    ("move_range", "scan_range", 0, MOVE_RANGES[-1], MOVE_RANGES, 1),
    ("leader_stop_px", "scan_leader_stop", 40, 300, 10, 1),  # rc13.11.23: stand this close to the leader
    ("step_hunt", "scan_step_hunt", 0, 1, 1, 1),  # rc13.11.25: bow and sword
    ("step_hunt_steps", "scan_step_hunt_steps", 1, 60, 1, 1),
    ("attack_range", "scan_attack_range", 1, ATTACK_RANGE_MAX, 1, 1),  # PLAN 1.9: 0 saved = the class default
    ("misses_before_wander", "scan_misses", 1, 10, 1, 1),
    ("max_probe_points", "scan_points", 1, MAX_PROBE_POINTS, 1, 1),
    ("roam", "scan_roam", 0, 1, 1, 1),  # the old free hunt
    ("learn_reach", "scan_learn_reach", 0, 1, 1, 1),  # 3.0-L v2 learned reach, off
    # rc13.11.20 "Kéo quái (cận chiến)" box (PULL_FIELDS, sword only); the lure / tank pull rows are gone from the UI
    ("melee_pull", "scan_melee_pull", 0, 1, 1, 1),
    ("pull_zone_px", "scan_pull_zone", 100, 1000, 25, 1),  # rc13.11.27: monsters this close to the leader are fought
    # rc13.11.30: pull_back_px is gone from the UI (a lure trip counts followers); the rows below are new
    ("pull_mobs", "scan_pull_mobs", 1, 10, 1, 1),  # back once this many follow
    ("pull_view_pct", "scan_pull_view", 40, 100, 5, 1),
    ("pull_min_gap_px", "scan_pull_gap", 0, 400, 10, 1),
    ("pull_cluster_px", "scan_pull_cluster", 0, 400, 10, 1),
    ("pull_follow_wait_sec", "scan_pull_follow_wait", 0.0, 10.0, 0.5, 1),
    ("pull_empty_stop", "scan_pull_empty", 1, 20, 1, 1),
    ("pull_pause_sec", "scan_pull_pause", 5.0, 600.0, 5.0, 1),
    ("pull_role", "scan_pull_role", 0, 2, 1, 1),  # index of config.PULL_ROLES (rotate / always / guard)
    ("pull_wait_sec", "scan_pull_wait", 1.0, 60.0, 1.0, 1),
    ("pull_steps", "scan_pull_steps", 0, 60, 1, 1),  # rc13.11.22: 0 = the whole screen
    ("pull_abort_hp", "scan_pull_abort_hp", 10, 90, 5, 1),
    ("pull_burst_pct", "scan_pull_burst", 5, 90, 5, 1),  # rc13.11.26 C2
    ("pull_min_hp", "scan_pull_min_hp", 0, 100, 5, 1),  # rc13.11.26 C3
    ("pull_clean_sec", "scan_pull_clean", 0.0, 30.0, 0.5, 1),  # rc13.11.35 features/melee_guard
    ("pull_clean_max_sec", "scan_pull_clean_max", 0.0, 60.0, 0.5, 1),  # rc13.11.47 (B)
    ("pull_party_hp", "scan_pull_party_hp", 0, 100, 5, 1),
    ("pull_leash_px", "scan_pull_leash", 0, 2000, 50, 1),  # rc13.11.26 C5: 0 = the crown's screen
    ("rescue_hp_pct", "scan_rescue_hp", 0, 100, 5, 1),  # rc13.11.29 F1
    ("guard_side", "scan_guard_side", 0, 4, 1, 1),  # rc13.11.29 F6: 0 auto 1 left 2 right 3 up 4 down
    ("lure_max_sec", "scan_lure_max", 10, 600, 10, 1),
    ("spell_min_mp_pct", "scan_spell_mp", 0, 100, 5, 1),  # PLAN 1.9
    ("lock_keep", "scan_lock_keep", 0, 1, 1, 1),  # rc13.2: -1 saved = the class default
    ("lock_keep_hp", "scan_lock_keep_hp", 10, 90, 5, 1),
    ("guard_px", "scan_guard_px", GUARD_PX_MIN, GUARD_PX_MAX, 25, 1),  # rc13.5: zone around the leader
    ("tank_guard_steps", "scan_tank_guard", 3, 40, 1, 1),  # rc13.10 knight only (TANK_FIELDS)
    ("drag_fast", "scan_drag_fast", 0, 1, 1, 1),  # rc13.11.8 B5: 0 = the rc13.7 drag (370 ms)
    ("miss_ttl", "scan_miss_ttl", 0, 30, 1, 1),
    ("hover_settle", "scan_settle_ms", 0, 300, 10, 1000),
    ("hover_retry", "scan_retry_ms", 0, 300, 10, 1000),
    ("hover_reads", "scan_reads", 1, 6, 1, 1),
    ("detect_conf", "scan_conf", 0, 50, 1, 100),
    ("near_conf", "scan_near_conf", 0, 50, 1, 100),  # PLAN 0.46 B2.1: 0 = the near crop pass is off
    ("detect_fps", "scan_fps", 1, 15, 1, 1),  # PLAN 0.31
    ("input_size", "scan_input", INPUT_SIZES[0], INPUT_SIZES[-1], INPUT_SIZES, 1),
    ("detect_roi", "scan_roi", 0, 1, 1, 1),
    ("detect_threads", "scan_threads", 1, 8, 1, 1),  # PLAN 0.33: onnxruntime intra_op threads
    ("search_threads", "scan_search_threads", 1, 8, 1, 1),  # PLAN 0.34
    ("adaptive_detect", "scan_adaptive", 0, 1, 1, 1),
    ("melee_max_sec", "scan_melee_max", 3, 120, 1, 1),  # rc13.11.30: seconds WITHOUT damage (0 saved = 8)
    ("melee_hard_cap_sec", "scan_melee_hard", 10.0, 300.0, 5.0, 1),
    ("stop_cancel_walk", "scan_stop_cancel", 0, 1, 1, 1),
    ("follow_lead_sec", "scan_follow_lead", 0.0, 3.0, 0.1, 1),
    ("walk_reaim_sec", "scan_walk_reaim", 0.2, 1.5, 0.1, 1),
    ("walk_wall_penalty", "scan_wall_penalty", 0.0, 30.0, 1.0, 1),
    ("idle_warn_sec", "scan_idle_warn", 3.0, 120.0, 1.0, 1),
    ("detect_fps_min", "scan_fps_min", 1, 15, 1, 1),
    ("detect_fps_max", "scan_fps_max", 1, 15, 1, 1),
    # rc13.11.31: the leader follow (every class) and the target rules
    ("leader_smooth_reads", "scan_leader_smooth", 1, 9, 1, 1),
    ("follow_hyst_px", "scan_follow_hyst", 0, 200, 5, 1),
    ("follow_reclick_px", "scan_follow_reclick", 0, 300, 10, 1),
    ("leader_move_px", "scan_leader_move_px", 10, 400, 10, 1),
    ("leader_move_sec", "scan_leader_move_sec", 0.3, 5.0, 0.1, 1),
    ("wall_ban_sec", "scan_wall_ban", 0.0, 60.0, 1.0, 1),
    ("rehover_max_sec", "scan_rehover_max", 0.2, 10.0, 0.1, 1),
    # rc13.11.31: the melee pull box
    ("guard_idle_release_sec", "scan_guard_release", 0.5, 30.0, 0.5, 1),
    ("band_wait_sec", "scan_band_wait", 0.0, 30.0, 0.5, 1),
    # rc13.11.32: never leave a living lock next to us; a monster in the zone stays in it this long
    ("lock_keep_near_px", "scan_lock_keep_near", 0, 600, 10, 1),
    ("zone_hold_sec", "scan_zone_hold", 0.0, 10.0, 0.5, 1),
    ("pull_abort_leader_steps", "scan_pull_abort_leader", 1.0, 30.0, 0.5, 1),
    # rc13.11.33: the zone's ellipse / exit margin, the lure's leader rules and success measure (pull box) ...
    ("iso_y_factor", "scan_iso_y", 1.0, 3.0, 0.1, 1),
    ("zone_exit_margin_px", "scan_zone_exit", 0, 200, 5, 1),
    ("pull_abort_on_zone_mob", "scan_pull_abort_zone", 0, 1, 1, 1),
    ("pull_abort_leader_hp", "scan_pull_abort_lhp", 0, 100, 5, 1),
    ("lure_aggro_px", "scan_lure_aggro", 20, 300, 10, 1),
    ("lure_show_sec", "scan_lure_show", 0.0, 5.0, 0.1, 1),
    ("follow_track_px", "scan_follow_track", 5, 200, 5, 1),
    ("pull_success_sec", "scan_pull_success", 1.0, 60.0, 1.0, 1),
    ("pull_follow_min_pct", "scan_pull_follow_min", 0, 100, 5, 1),
    # ... and the fight speed (Advanced)
    ("approach_stuck_sec", "scan_approach_stuck", 0.2, 10.0, 0.1, 1),
    ("next_box_fresh_ms", "scan_next_fresh", 0, 2000, 50, 1),
    ("lock_track_px", "scan_lock_track", 10, 300, 5, 1),
    ("lock_lost_sec", "scan_lock_lost", 0.1, 5.0, 0.1, 1),
    # rc13.11.34: melee approach (walk by ground clicks / drag from afar), nearest first, the fight loop's slow checks
    ("melee_approach", "scan_melee_approach", 0, 1, 1, 1),  # index of config.MELEE_APPROACHES (walk / drag)
    ("melee_engage_px", "scan_melee_engage", 30, 200, 5, 1),
    ("drag_direct_px", "scan_drag_direct", 40, 600, 10, 1),  # rc13.11.37
    ("redrag_drift_px", "scan_redrag_drift", 0, 300, 10, 1),  # rc13.11.38
    ("redrag_no_hit_sec", "scan_redrag_no_hit", 0.0, 30.0, 0.5, 1),
    ("hover_tries", "scan_hover_tries", 1, 5, 1, 1),
    ("leader_memory_sec", "scan_leader_memory", 0.5, 15.0, 0.5, 1),
    ("zone_stuck_ban_sec", "scan_zone_stuck_ban", 0.0, 30.0, 0.5, 1),  # rc13.11.39
    ("pull_out_stuck_sec", "scan_pull_out_stuck", 0.5, 30.0, 0.5, 1),  # rc13.11.39 H
    ("leader_feet_dy", "scan_leader_feet_dy", 40, 250, 5, 1),  # rc13.11.40
    ("guard_miss_ban_max_sec", "scan_guard_miss_ban_max", 0.5, 30.0, 0.5, 1),  # rc13.11.40
    ("guard_hover_settle_ms", "scan_guard_hover_settle", 0, 300, 10, 1),  # rc13.11.40
    ("swing_false_pct", "scan_swing_false_pct", 10, 100, 5, 1),  # rc13.11.40
    ("leader_avoid_px", "scan_leader_avoid", 0, 200, 5, 1),
    ("leader_ring_px", "scan_leader_ring", 0, 400, 10, 1),
    ("pet_skip_sec", "scan_pet_skip", 0.0, 120.0, 1.0, 1),
    ("mark_n", "scan_mark_n", 0, 5, 1, 1),
    ("mark_sec", "scan_mark_sec", 0.1, 2.0, 0.1, 1),
    ("melee_stop_short_px", "scan_melee_stop_short", 0, 100, 5, 1),
    ("walk_reclick_sec", "scan_walk_reclick", 0.1, 2.0, 0.05, 1),
    ("near_switch_px", "scan_near_switch", 0, 300, 10, 1),
    ("leader_switch_px", "scan_leader_switch", 0, 300, 10, 1),  # rc13.11.36
    ("leader_switch_max", "scan_leader_switch_max", 0, 5, 1, 1),  # rc13.11.41 O
    ("detour_r_px", "scan_detour_r", 0, 400, 10, 1),  # rc13.11.41 R
    ("trap_stuck_n", "scan_trap_stuck_n", 2, 20, 1, 1),  # rc13.11.42
    ("trap_trail_sec", "scan_trap_trail", 0.0, 300.0, 5.0, 1),
    ("trap_probe_px", "scan_trap_probe", 20, 400, 10, 1),
    ("trap_escape_max_sec", "scan_trap_escape_max", 5.0, 600.0, 5.0, 1),
    ("body_hold_sec", "scan_body_hold", 0.0, 60.0, 0.5, 1),  # rc13.11.42 bosung
    ("no_hit_redrag_max", "scan_no_hit_max", 0, 10, 1, 1),  # rc13.11.42 bosung2
    ("no_hit_ban_sec", "scan_no_hit_ban", 0.0, 30.0, 0.5, 1),
    ("body_margin_px", "scan_body_margin", 1, 40, 1, 1),
    ("hud_top_px", "scan_hud_top", 400, 960, 10, 1),  # rc13.11.43
    ("ground_skip_sec", "scan_ground_skip", 0.0, 60.0, 0.5, 1),
    ("ground_skip_px", "scan_ground_skip_px", 5, 200, 5, 1),
    ("melee_reach_px", "scan_melee_reach", 40, 400, 10, 1),
    ("near_tie_px", "scan_near_tie", 0, 200, 5, 1),
    ("fight_slow_every", "scan_fight_slow_every", 1, 10, 1, 1),
    ("pull_room_min_px", "scan_pull_room_min", 0, 300, 10, 1),
    ("bad_spot_sec", "scan_bad_spot", 0.5, 60.0, 0.5, 1),  # rc13.11.45 C (sword only: SWORD_ONLY)
    ("bad_spot_max_sec", "scan_bad_spot_max", 0.5, 300.0, 5.0, 1),
    ("bad_spot_px", "scan_bad_spot_px", 5, 200, 5, 1),
    ("head_mark_px", "scan_head_mark", 0, 200, 5, 1),  # rc13.11.46 Fix 1 (sword only)
    ("home_px", "scan_home_px", 5, 200, 5, 1),  # rc13.11.48 (sword only)
    ("home_settle_sec", "scan_home_settle", 0.0, 30.0, 0.5, 1),
    ("home_settle_px", "scan_home_settle_px", 0, 300, 10, 1),
)


# Shown at once; the rest (timings, threshold) sits in the collapsed "Advanced" box (UI v7).
# Giai đoạn A: the gather trip (pull_mode, lure_*, guard_steps) is Advanced and off.
BASIC = ("search_range", "move_range", "leader_stop_px", "step_hunt", "step_hunt_steps", "attack_range", "misses_before_wander", "max_probe_points",
         "spell_min_mp_pct", "lock_keep", "lock_keep_hp", "guard_px", "tank_guard_steps", "drag_fast",
         "stop_cancel_walk", "follow_lead_sec")  # rc13.11.30
TANK_FIELDS = ("tank_guard_steps",)  # rc13.10: shown for a knight only
def pull_shown(account):
    """The pull box shows for a sword fighter that is no wizard (targeting.tank())."""
    return account.weapon_kind() == "sword" and account.character_class != "wizard"


STOP_WARN_PX = 220  # rc13.11.28: a stop distance past this loses the crown over the top edge (leader above us)
# rc13.11.33 (7): what a sword sees of the leader's zone from its stand spot - client px from the character (char_anchor
# (640, 380) at 1280x960) to the party panel (party_screen.PANEL_X 130), the right edge, the top, the HUD (770)
VIEW_FROM_US = {"left": 640 - 130, "right": 1280 - 640, "up": 380, "down": 770 - 380}


def pull_room_short(view_pct, zone, ky, margin, need):
    """rc13.11.34 (3): [] while some side of the pull frame reaches ``need`` px past the zone + margin, else the sides
    short of it ("h" / "up" / "down", pull_trip.pull_room)."""
    room = pull_trip.pull_room(view_pct, zone, ky, margin)
    return [] if max(room.values()) >= need else [side for side, px in room.items() if px < need]


def blind_spots(stop, zone, ky):
    """rc13.11.33 (7): [(side, px missing)] where the leader standing ``stop`` px that way + its zone (``zone`` across,
    zone / ky up-down: the ellipse) reaches past what our screen shows - monsters there are never seen."""
    out = []
    for side, room in VIEW_FROM_US.items():
        need = stop + (zone if side in ("left", "right") else zone / max(1.0, ky))
        if need > room:
            out.append((side, int(round(need - room))))
    return out
PULL_FIELDS = ("melee_pull", "pull_clean_sec", "pull_clean_max_sec", "pull_zone_px", "pull_mobs", "pull_view_pct", "pull_min_gap_px", "pull_cluster_px",
               "pull_follow_wait_sec", "pull_empty_stop", "pull_pause_sec", "pull_role", "pull_wait_sec", "pull_steps", "pull_abort_hp", "pull_burst_pct", "pull_min_hp", "pull_party_hp", "pull_leash_px",
               "rescue_hp_pct", "guard_side", "guard_idle_release_sec", "band_wait_sec", "lock_keep_near_px", "zone_hold_sec",
               "pull_abort_leader_steps", "iso_y_factor", "zone_exit_margin_px", "pull_abort_on_zone_mob",
               "pull_abort_leader_hp", "lure_aggro_px", "lure_show_sec", "follow_track_px", "pull_success_sec",
               "pull_follow_min_pct", "pull_room_min_px",
               "lure_max_sec")  # rc13.11.20: their own box, shown while the weapon is a sword

# rc13.11.35 (user: "nothing that makes it complicated"): rows features/melee_guard does not read - kept in the config
# (an old file still loads), never shown
HIDDEN = ("iso_y_factor", "pull_role", "guard_side", "band_wait_sec", "guard_idle_release_sec", "pull_min_gap_px",
          "pull_follow_min_pct", "pull_success_sec", "follow_track_px", "pull_abort_leader_steps", "pull_mobs",
          "pull_cluster_px", "pull_follow_wait_sec", "pull_wait_sec", "pull_steps", "pull_abort_hp", "pull_burst_pct",
          "pull_party_hp", "pull_leash_px", "pull_abort_on_zone_mob", "pull_room_min_px",
          "lock_keep_near_px", "zone_hold_sec", "zone_exit_margin_px")  # rc13.11.45: the pull box keeps the A list
# rc13.11.45 (user: "make the knight simple"): Advanced rows only a sword reads - hidden while the weapon is a sword (their
# defaults run, old values still load); a bow / a wizard sees the tab as before. SWORD_ONLY: shown for a sword only.
SWORD_HIDDEN = ("melee_hard_cap_sec", "melee_reach_px", "lock_track_px", "lock_lost_sec", "melee_approach",
                "melee_engage_px", "drag_direct_px", "melee_stop_short_px", "walk_reclick_sec", "leader_avoid_px",
                "leader_memory_sec", "hover_tries", "fight_slow_every", "hud_top_px", "wall_ban_sec", "approach_stuck_sec",
                "zone_stuck_ban_sec", "pull_out_stuck_sec", "guard_miss_ban_max_sec", "ground_skip_sec", "ground_skip_px",
                "body_hold_sec", "swing_false_pct", "redrag_drift_px", "no_hit_redrag_max", "no_hit_ban_sec",
                "body_margin_px", "leader_ring_px", "near_tie_px", "mark_n", "mark_sec", "near_switch_px",
                "leader_switch_px", "leader_switch_max", "pet_skip_sec", "detour_r_px", "trap_stuck_n", "trap_trail_sec",
                "trap_probe_px", "trap_escape_max_sec")
SWORD_ONLY = ("bad_spot_sec", "bad_spot_max_sec", "bad_spot_px", "head_mark_px", "home_px", "home_settle_sec",
              "home_settle_px")

# PLAN 1.2 step calibration: the player walks this many steps between the two presses while the tool
# follows the minimap. Auto-walking cannot do it: a walk click is given in px, which is what we measure.
MEASURE_STEPS = 10
CLICK_STEPS = 2  # one walk click in the game = 2 steps (game PC 26/11)
MEASURE_TICK = 0.3  # s between minimap reads (the odometry needs a continuous track)
MEASURE_MAX_SEC = 180.0


class ScanPanel(Panel):
    def build(self):
        self.vars = {}
        self.labels = {}
        self.spins = []
        self.frame = ttk.LabelFrame(self.parent, text=" Scan ", padding=6)
        self.frame.pack(fill="x", padx=8, pady=3)
        basic = ttk.Frame(self.frame)
        basic.pack(fill="x")
        # PLAN 1.9: measure the hand attack reach on live monsters
        self._range_stop = None
        reach = ttk.Frame(self.frame)
        reach.pack(fill="x", pady=(2, 0))
        self.btn_range = ttk.Button(reach, text="", command=self.toggle_range)
        self.btn_range.pack(side="left")
        # rc13.6: measured by hand - the tool only watches the player's own clicks (features/range_probe.watch_clicks)
        self._manual_stop, self._manual_rows = None, []
        self.btn_manual = ttk.Button(reach, text="", command=self.toggle_manual)
        self.btn_manual.pack(side="left", padx=(4, 0))
        # rc13.6: the reach typed in px (0 = steps x 20 px)
        self.lbl_px = ttk.Label(reach, text="")
        self.lbl_px.pack(side="left", padx=(8, 2))
        self.var_px = tk.IntVar()
        self.spin_px = ttk.Spinbox(reach, width=5, from_=0, to=800, increment=10, textvariable=self.var_px,
                                   command=self.tab.request_save)
        self.spin_px.pack(side="left")
        self.spins.append(self.spin_px)
        self.lbl_range = ttk.Label(reach, text="")
        self.lbl_range.pack(side="left", padx=6)
        # rc13.7: where the attack drag lets go (chat text), px at 1280x960; "pick" = the mouse 3 s later
        drop = ttk.Frame(self.frame)
        drop.pack(fill="x", pady=(2, 0))
        self.lbl_drop = ttk.Label(drop, text="")
        self.lbl_drop.pack(side="left", padx=(0, 4))
        self.var_drop = (tk.IntVar(), tk.IntVar())
        for var, (lo, hi) in zip(self.var_drop, (CHAT_X, CHAT_Y)):
            spin = ttk.Spinbox(drop, width=5, from_=lo, to=hi, increment=5, textvariable=var,
                               command=self.tab.request_save)
            spin.pack(side="left", padx=(0, 2))
            self.spins.append(spin)
        self.btn_drop = ttk.Button(drop, text="", command=self.pick_drop)
        self.btn_drop.pack(side="left", padx=(4, 0))
        self.lbl_drop_wait = ttk.Label(drop, text="")
        self.lbl_drop_wait.pack(side="left", padx=6)
        self.lbl_manual = ttk.Label(self.frame, text="", font=("Consolas", 9), justify="left")
        self.lbl_manual.pack(anchor="w")
        self.btn_adv = ttk.Button(self.frame, text="", command=self.toggle_advanced)
        self.btn_adv.pack(anchor="w", pady=(4, 0))
        self.advanced = ttk.Frame(self.frame)
        self._adv_open = False
        rows = {"basic": 0, "adv": 0, "pull": 0}
        self._basic = basic
        self.pull_box = ttk.LabelFrame(self.frame, text="", padding=4)
        self.pull_box.pack(fill="x", pady=(4, 0), after=basic)
        for name, key, lo, hi, step, _scale in FIELDS:
            where = "pull" if name in PULL_FIELDS else "basic" if name in BASIC else "adv"
            parent = {"basic": basic, "adv": self.advanced, "pull": self.pull_box}[where]
            row = rows[where]
            rows[where] += 1
            self.vars[name] = tk.DoubleVar() if isinstance(lo, float) else tk.IntVar()
            self.labels[key] = ttk.Label(parent, text="")
            self.labels[key].grid(row=row, column=0, sticky="w", padx=(0, 6))
            span = (dict(values=step) if isinstance(step, tuple)
                    else dict(from_=lo, to=hi, increment=step))
            spin = ttk.Spinbox(parent, width=5, textvariable=self.vars[name], command=self.tab.request_save, **span)
            spin.grid(row=row, column=1, sticky="w", pady=1)
            self.spins.append(spin)
            if name == "pull_steps":  # rc13.11.21: S in px and what the screen lets through, next to the box
                self.lbl_pull_px = ttk.Label(parent, text="", foreground="#555")
                self.lbl_pull_px.grid(row=row, column=2, sticky="w", padx=(6, 0))
            if name == "pull_zone_px":  # rc13.11.29: the radius round the leader + the stop distance
                self.lbl_pull_zone = ttk.Label(parent, text="", foreground="#555")
                self.lbl_pull_zone.grid(row=row, column=2, sticky="w", padx=(6, 0))
            if name == "guard_side":  # rc13.11.29 F6: the number's name next to it
                self.lbl_guard_side = ttk.Label(parent, text="", foreground="#555")
                self.lbl_guard_side.grid(row=row, column=2, sticky="w", padx=(6, 0))
            if name == "pull_role":  # rc13.11.30 (11)
                self.lbl_pull_role = ttk.Label(parent, text="", foreground="#555")
                self.lbl_pull_role.grid(row=row, column=2, sticky="w", padx=(6, 0))
            tip = f"{key}_tip"  # rc13.11.30: a tooltip for every row that has one (vi / en / ko)
            if self.t(tip) != tip:
                Tooltip(self.labels[key], lambda tip=tip: self.t(tip))
                Tooltip(spin, lambda tip=tip: self.t(tip))
            if name in ("pull_steps", "pull_zone_px", "leader_stop_px", "guard_side", "pull_role", "iso_y_factor",
                        "pull_view_pct", "zone_exit_margin_px", "pull_room_min_px"):
                spin.config(command=lambda: (self.tab.request_save(), self.pull_label()))
                spin.bind("<KeyRelease>", lambda _e: self.pull_label())
            if name in HIDDEN:
                for w in (self.labels[key], spin, getattr(self, "lbl_pull_px", None) if name == "pull_steps" else None,
                          getattr(self, "lbl_guard_side", None) if name == "guard_side" else None,
                          getattr(self, "lbl_pull_role", None) if name == "pull_role" else None):
                    if w is not None:
                        w.grid_remove()
            if name in TANK_FIELDS:
                self._tank_widgets = getattr(self, "_tank_widgets", []) + [self.labels[key], spin]
            if name in SWORD_HIDDEN or name in SWORD_ONLY:
                self._sword_rows = getattr(self, "_sword_rows", []) + [(name in SWORD_ONLY, self.labels[key], spin)]
        # rc13.11.26 C4: the pull's direction memory (pull_dirs.json next to the config) - forget it
        self.btn_pull_mem = ttk.Button(self.pull_box, text="", command=self.clear_pull_mem)
        self.btn_pull_mem.grid(row=rows["pull"], column=0, columnspan=3, sticky="w", pady=(4, 0))
        self.btn_pull_mem.grid_remove()  # rc13.11.35: no side memory any more
        # PLAN 0.36: which model of this ground (orc_v1 / orc_v2), switchable without a new build
        self.model = tk.StringVar()
        self.labels["scan_model"] = ttk.Label(self.advanced, text="")
        self.labels["scan_model"].grid(row=rows["adv"], column=0, sticky="w", padx=(0, 6))
        self.combo_model = ttk.Combobox(self.advanced, textvariable=self.model, state="readonly", width=8)
        self.combo_model.grid(row=rows["adv"], column=1, sticky="w", pady=1)
        self.combo_model.bind("<<ComboboxSelected>>", self._on_model)
        # PLAN 1.2 / 1.12: measure one step against the minimap (Advanced: a wrong value skews range / go_home)
        self._odo = self._measure = self._scale = None
        step = ttk.Frame(self.advanced)
        step.grid(row=rows["adv"] + 2, column=0, columnspan=2, sticky="w", pady=(2, 0))
        self.btn_step = ttk.Button(step, text="", command=self.toggle_measure)
        self.btn_step.pack(side="left")
        self.btn_step_default = ttk.Button(step, text="", command=self.default_step)
        self.btn_step_default.pack(side="left", padx=(4, 0))
        self.lbl_step = ttk.Label(step, text="")
        self.lbl_step.pack(side="left", padx=6)
        # PLAN 1.10: the G1RN30H config had hover_reads 6 / hover_settle 50 ms (250 ms a hover against the
        # shipped 160 ms) with no way back short of editing the JSON.
        self.btn_reset = ttk.Button(self.advanced, text="", command=self.reset_defaults)
        self.btn_reset.grid(row=rows["adv"] + 2, column=0, columnspan=2, sticky="w", pady=(4, 0))

    def clear_pull_mem(self):
        from ...app_paths import data_path
        try:
            os.remove(data_path(pull_trip.DIRS_FILE))
        except OSError:
            pass
        sess = getattr(self.tab, "session", None)
        if sess is not None:
            sess._pull_mems = None  # a running hunt reloads it (empty) on the next trip

    def reset_defaults(self):
        """PLAN 1.10: every tuning value back to the shipped default. The hunting ground, the real zone and
        everything outside ScanSettings are left alone."""
        fresh = type(self.account.scan)()
        for name, _key, _lo, _hi, _step, _scale in FIELDS:
            setattr(self.account.scan, name, getattr(fresh, name))
        self.account.scan.conf_map = ""
        if self.account.character.style.name != "MELEE":
            self.account.scan.move_range = 0  # Giai đoạn A: an elf / wizard stands
        self.load()
        self.tab.request_save()

    def load_model(self):
        options = hunt_maps.variants(self.account.hunt_map)
        self.combo_model["values"] = [m.variant or m.key for m in options]
        hunt = hunt_maps.get(self.account.hunt_map)
        self.model.set(hunt.variant or hunt.key)
        self.combo_model.config(state="readonly" if len(options) > 1 else "disabled")

    def _on_model(self, _event=None):
        for m in hunt_maps.variants(self.account.hunt_map):
            if (m.variant or m.key) == self.model.get():
                self.account.hunt_map = m.key
        self.load()
        self.tab.request_save()

    def toggle_measure(self):
        """Arm the step measurement, or finish it (PLAN 1.2)."""
        if self._measure is not None:
            self._finish_measure()
            return
        if self.tab.session.running or not self.tab.session.window.attached:
            self.lbl_step.config(text=self.t("warn_window"))
            return
        self._odo, self._measure, self._scale = minimap.Odometry(), threading.Event(), None
        threading.Thread(target=self._measure_loop, args=(self._measure,), daemon=True).start()
        self.btn_step.config(text=self.t("step_done"))
        self.lbl_step.config(text=self.t("step_walk", clicks=MEASURE_STEPS // CLICK_STEPS))

    def _measure_loop(self, stop):
        """Follow the character on the minimap until the player presses Done."""
        ctx = self.tab.session.ctx
        end = time.monotonic() + MEASURE_MAX_SEC
        while not stop.is_set() and time.monotonic() < end and not self.tab.session.running:
            try:
                mm = minimap.read(ctx.grabber.grab_bgr(ctx.rect()))  # rc13.11.44: 1280x960 virtual too
            except Exception as exc:
                print(f"[STEP] minimap read failed: {exc}")
                return
            if mm is not None:
                self._scale = mm.scale
            self._odo.update(mm)
            time.sleep(MEASURE_TICK)

    def _finish_measure(self):
        """Save minimap px per step from what the odometry followed, or say why it was not saved."""
        stop, self._measure = self._measure, None
        if stop is not None:
            stop.set()
        self.btn_step.config(text=self.t("step_measure"))
        pos, scale = (self._odo.pos if self._odo is not None else None), self._scale
        if pos is None or not scale:
            self.lbl_step.config(text=self.t("step_no_minimap"))
            print("[STEP] no minimap while measuring: nothing saved")
            return
        dist = math.hypot(pos[0], pos[1])  # minimap px walked between the two presses
        px = dist / MEASURE_STEPS
        lo, hi = minimap.STEP_MM_RANGE
        if not lo <= px <= hi:
            self.lbl_step.config(text=self.t("step_bad", px=f"{px:.1f}"))
            print(f"[STEP] {dist:.1f} minimap px over {MEASURE_STEPS} steps = {px:.1f} px/step, "
                  f"outside {lo}-{hi}: nothing saved")
            return
        self.account.scan.step_mm = round(px, 1)
        self.tab.request_save()
        self.lbl_step.config(text=self.t("step_value", px=f"{px:.1f}"))
        print(f"[STEP] {dist:.1f} minimap px over {MEASURE_STEPS} steps = {px:.1f} minimap px per step, "
              f"saved to the config")

    def default_step(self):
        """PLAN 1.12: forget a measured step, back to minimap.STEP_MM."""
        self.account.scan.step_mm = 0.0
        self.tab.request_save()
        self.lbl_step.config(text=self.t("step_value", px=f"{minimap.STEP_MM:.1f}"))
        print(f"[STEP] back to the default {minimap.STEP_MM} minimap px per step")

    def toggle_range(self):
        """PLAN 1.9: start the attack range measurement (features/range_probe), or cancel it."""
        if self._range_stop is not None:
            self._range_stop.set()
            return
        if self.tab.session.running or not self.tab.session.window.attached:
            self.lbl_range.config(text=self.t("warn_window"))
            return
        self._range_stop = threading.Event()
        self.lbl_range.config(text=self.t("range_measuring"))
        threading.Thread(target=self._range_run, args=(self._range_stop,), daemon=True).start()

    def _range_run(self, stop):
        ctx = self.tab.session.ctx
        try:
            ctx.window.activate()
            steps, px, why, rows = range_probe.measure(ctx, stop)
        except Exception as exc:
            steps, px, why, rows = None, None, f"error {exc}", []
        finally:
            ctx.input.release_all()
        print(f"[RANGE] result {steps} steps / {px} px ({why}) {rows}")
        self.frame.after(0, self._range_done, steps, px, why)

    def toggle_manual(self):
        """rc13.6: start watching the player's clicks in the game, or finish (ESC in the game finishes too)."""
        if self._manual_stop is not None:
            self._manual_stop.set()
            return
        if self.tab.session.running or not self.tab.session.window.attached:
            self.lbl_range.config(text=self.t("warn_window"))
            return
        self._manual_stop, self._manual_rows = threading.Event(), []
        self.btn_manual.config(text=self.t("range_manual_done"))
        self.lbl_manual.config(text=self.t("range_manual_help"))
        threading.Thread(target=self._manual_run, args=(self._manual_stop,), daemon=True).start()

    def _manual_run(self, stop):
        ctx = self.tab.session.ctx
        try:
            rows = range_probe.watch_clicks(ctx, stop, on_row=lambda r: self.frame.after(0, self._manual_row, r))
        except Exception as exc:
            print(f"[RANGE] manual error {exc}")
            rows = []
        print(f"[RANGE] manual {rows}")
        self.frame.after(0, self._manual_done, rows)

    def _manual_table(self, rows):
        yes, no = self.t("yes"), self.t("no")
        lines = [self.t("range_manual_head")] + [
            f"{r['px']:>5} | {yes if r['walked'] else no:^7} | {yes if r['attack'] and not r['walked'] else no}"
            for r in rows]
        return "\n".join(lines)

    def _manual_row(self, row):
        self._manual_rows.append(row)
        self.lbl_manual.config(text=self._manual_table(self._manual_rows))

    def _manual_done(self, rows):
        self._manual_stop = None
        self.btn_manual.config(text=self.t("range_manual"))
        px, nearer = range_probe.manual_result(rows)
        text = self._manual_table(rows)
        if px is None:
            self.lbl_manual.config(text=text + "\n" + self.t("range_fail", why="no_hit"))
            return
        if nearer:
            text += "\n" + self.t("range_manual_warn", px=", ".join(map(str, nearer)))
        self.lbl_manual.config(text=text, foreground="#d32f2f" if nearer else "")
        row = next((r for r in rows if r["px"] == px and r["attack"] and not r["walked"]), {})
        self._set_px(px, [row["dx"], row["dy"]] if "dx" in row else [])

    def _set_px(self, px, dxy=()):
        """rc13.6: a reach in px (measured or typed) -> scan.attack_range_px + the matching steps (rc13.10: + the
        [dx, dy] of a hand measure)."""
        scan = self.account.scan
        scan.attack_range_px, scan.attack_range_dxy = int(px), list(dxy)
        scan.attack_range = max(1, round(px / drift.reach_px(1)))
        scan.attack_range_px_learned = 0
        self.var_px.set(int(px))
        self.vars["attack_range"].set(scan.attack_range)
        self.tab.request_save()
        self.range_label()

    def _range_done(self, steps, px, why):
        self._range_stop = None
        if steps is None:
            self.lbl_range.config(text=self.t("range_fail", why=why))
            return
        self._set_px(px or drift.reach_px(steps))  # PLAN 1.11: keep what was really measured (learned dropped)

    def range_label(self):
        """PLAN 1.11 (user 28/11): the step count means nothing without px - one step is 20 px on screen, so
        the elf's 17 steps are 340 px. Shows what the measure button last measured too, when there is one."""
        steps = self.account.attack_steps()
        width = self.tab.session.ctx.rect().w if self.tab.session.window.attached else None
        text = self.t("range_value", steps=steps, px=f"{round(drift.reach_px(steps, width))} px")
        if self.account.scan.attack_range_px:
            text += "  ·  " + self.t("range_measured", px=self.account.scan.attack_range_px)
        if self.account.scan.learn_reach and self.account.scan.attack_range_px_learned:
            text += "  ·  " + self.t("range_learned", px=self.account.scan.attack_range_px_learned)
        # rc12.3: the one number the targeting really uses
        bow = self.account.weapon_kind() == "bow"
        in_use = round(hand_reach_px(steps, width or drift.BASE_W, self.account.scan, bow=bow))
        set_px = round(set_reach_px(steps, width or drift.BASE_W, self.account.scan, bow=bow))
        src = ("range_src_learned" if in_use != set_px else  # rc13.10.1: say where the number comes from
               "range_src_hand" if self.account.scan.attack_range_px and steps > 1 else "range_src_default")
        text += "  ·  " + self.t("range_in_use", px=in_use, src=self.t(src))
        # rc13.2: yellow when the hunt uses less than the set reach (a learned drop)
        short = in_use < round(hand_reach_px(steps, width or drift.BASE_W, type(self.account.scan)(), bow=bow))
        # rc13.8: the steps are only a label - the measured px decide. Orange when they disagree.
        steps_px = round(drift.reach_px(steps, width))
        over = self.account.scan.attack_range_px and steps_px > self.account.scan.attack_range_px
        if over:
            text += "  ·  " + self.t("warn_range_steps", steps_px=steps_px, px=self.account.scan.attack_range_px)
        if not bow and self.account.scan.attack_range_px > SWORD_MAX_PX:
            # rc13.10: a sword walks to its monster - the reach only says "next to it" (used as at most 120 px)
            over = True
            text += "  ·  " + self.t("warn_sword_reach", px=self.account.scan.attack_range_px, max=SWORD_MAX_PX)
        if self.account.scan.attack_range_px > REMEASURE_PX:  # rc13.10: only an absurd measure asks again
            over = True
            text += "  ·  " + self.t("warn_range_remeasure", px=self.account.scan.attack_range_px)
        self.lbl_range.config(text=text, foreground="#e65100" if over else "#b8860b" if short else "")

    def pick_drop(self, n=3):
        """rc13.7: count down ``n`` s, then the mouse position inside the game client = the chat drop point."""
        if n > 0:
            self.lbl_drop_wait.config(text=self.t("chat_drop_wait", n=n))
            self.frame.after(1000, self.pick_drop, n - 1)
            return
        self.lbl_drop_wait.config(text="")
        from ...winapi.hotkeys import cursor_pos
        pos = cursor_pos()
        if pos is None or not self.tab.session.window.attached:
            return
        rect = self.tab.session.ctx.rect()
        lx, ly = rect.to_local(*pos)  # rc13.11.44: the virtual frame's px
        x = round(lx * 1280 / rect.w)
        y = round(ly * 960 / rect.h)
        if CHAT_X[0] <= x <= CHAT_X[1] and CHAT_Y[0] <= y <= CHAT_Y[1]:
            self.var_drop[0].set(x)
            self.var_drop[1].set(y)
            self.tab.request_save()

    def toggle_advanced(self):
        self._adv_open = not self._adv_open
        if self._adv_open:
            self.advanced.pack(fill="x", pady=(2, 0), after=self.btn_adv)
        else:
            self.advanced.pack_forget()
        self.btn_adv.config(text=("▾ " if self._adv_open else "▸ ") + self.t("scan_advanced"))

    def load(self):
        """rc13.11.22: an error in one part is logged (session_log.txt) and never keeps the pull box hidden."""
        try:
            self._load()
        except Exception:  # noqa: BLE001 - the panel must stay usable
            print("[UI] scan_panel.load failed: " + traceback.format_exc(), flush=True)
        finally:
            self.show_pull()

    def _load(self):
        scan = self.account.scan
        self._was_pull = scan.melee_pull
        self._was_step = scan.step_hunt
        for name, _key, _lo, _hi, _step, scale in FIELDS:
            value = scan.conf_for(self.account.hunt_map) if name == "detect_conf" else getattr(scan, name)
            if name == "attack_range":
                value = value or self.account.character.attack_range  # PLAN 1.9: what the bot will use
            elif name == "melee_max_sec":
                value = value or MELEE_NO_DAMAGE_SEC  # rc13.11.30: what the bot will use (no damage for N s)
            elif name == "pull_role":
                value = PULL_ROLES.index(value) if value in PULL_ROLES else 0
            elif name == "melee_approach":
                value = MELEE_APPROACHES.index(value) if value in MELEE_APPROACHES else 0
            elif name == "lock_keep":
                value = int(self.account.lock_keep_on())  # rc13.2: what the bot will use
            self.vars[name].set(round(value, 2) if isinstance(_lo, float) else int(round(value * scale)))
        self.var_px.set(scan.attack_range_px)
        self.var_drop[0].set(scan.chat_drop_x)
        self.var_drop[1].set(scan.chat_drop_y)
        if self._measure is None:  # PLAN 1.2: the step in use (measured or the default)
            self.lbl_step.config(text=self.t("step_value", px=f"{scan.step_mm or minimap.STEP_MM:.1f}"))
        if self._range_stop is None:  # PLAN 1.11: the reach in use, in steps AND px
            self.range_label()
        self.load_model()
        knight = self.account.character_class == "knight"
        for w in getattr(self, "_tank_widgets", ()):
            w.grid() if knight else w.grid_remove()

    def show_pull(self):
        """rc13.11.22 (G1RN30H: saved bow -> sword on the Main tab, the box never came back): the "Kéo quái (cận
        chiến)" box follows the class + weapon NOW; called by load() and by every class / weapon change."""
        sword = pull_shown(self.account)
        if sword:
            self.pull_box.pack(fill="x", pady=(4, 0), after=self._basic)
        else:
            self.pull_box.pack_forget()  # rc13.11.20: a bow / a wizard never pulls
        for only, *ws in getattr(self, "_sword_rows", ()):  # rc13.11.45
            for w in ws:
                w.grid() if only == sword else w.grid_remove()
        try:
            self.pull_label()
        except Exception:  # noqa: BLE001
            print("[UI] scan_panel.pull_label failed: " + traceback.format_exc(), flush=True)

    def store(self):
        scan = self.account.scan
        for name, _key, lo, hi, step, scale in FIELDS:
            try:
                value = min(hi, max(lo, round(float(self.vars[name].get()), 2) if isinstance(lo, float)
                                    else int(self.vars[name].get())))
            except (tk.TclError, ValueError):
                continue  # half-typed box: keep the saved value
            if isinstance(step, tuple):
                value = min(step, key=lambda v: abs(v - value))  # typed by hand: nearest allowed value
            value = value / scale if scale != 1 else type(getattr(scan, name))(value)
            if name == "detect_conf":
                if value == scan.conf_for(self.account.hunt_map):
                    continue  # untouched: keep following the zone's threshold
                scan.conf_map = self.account.hunt_map  # PLAN 0.27: typed for this hunting ground only
            if name == "attack_range" and not scan.attack_range and value == self.account.character.attack_range:
                continue  # PLAN 1.9: untouched class default stays 0, so a class change still follows it
            if name == "melee_max_sec" and not scan.melee_max_sec and value == MELEE_NO_DAMAGE_SEC:
                continue  # PLAN 1.10: same, for the fight cap
            if name == "pull_role":
                value = PULL_ROLES[min(len(PULL_ROLES) - 1, max(0, int(value)))]
            if name == "melee_approach":
                value = MELEE_APPROACHES[min(len(MELEE_APPROACHES) - 1, max(0, int(value)))]
            if name == "lock_keep" and scan.lock_keep < 0 and value == int(self.account.lock_keep_on()):
                continue  # rc13.2: untouched class default stays -1
            setattr(scan, name, value)
        if scan.step_hunt and (scan.roam or scan.melee_pull):  # rc13.11.25: the step hunt walks alone - the box
            if getattr(self, "_was_step", False):  # ticked last wins
                scan.step_hunt = False
                self.vars["step_hunt"].set(0)
            else:
                scan.roam = scan.melee_pull = False
                self.vars["roam"].set(0)
                self.vars["melee_pull"].set(0)
        self._was_step = scan.step_hunt
        if scan.roam and scan.melee_pull:  # rc13.11.23: never both - the box ticked last wins
            if getattr(self, "_was_pull", False):
                scan.melee_pull = False
                self.vars["melee_pull"].set(0)
            else:
                scan.roam = False
                self.vars["roam"].set(0)
        self._was_pull = scan.melee_pull
        try:
            scan.chat_drop_x = min(CHAT_X[1], max(CHAT_X[0], int(self.var_drop[0].get())))
            scan.chat_drop_y = min(CHAT_Y[1], max(CHAT_Y[0], int(self.var_drop[1].get())))
        except (tk.TclError, ValueError):
            pass  # half-typed box: keep the saved point
        try:
            px = max(0, min(800, int(self.var_px.get())))
        except (tk.TclError, ValueError):
            px = scan.attack_range_px
        if px != scan.attack_range_px:  # rc13.6: typed in px
            scan.attack_range_px, scan.attack_range_px_learned, scan.attack_range_dxy = px, 0, []
            if px:
                scan.attack_range = max(1, round(px / drift.reach_px(1)))
                self.vars["attack_range"].set(scan.attack_range)

    def apply_language(self):
        self.frame.config(text=f" {self.t('sec_scan')} ")
        self.pull_box.config(text=f" {self.t('sec_pull')} ")
        self.btn_pull_mem.config(text=self.t("pull_mem_clear"))
        for _name, key, *_ in FIELDS:
            self.labels[key].config(text=self.t(key))
        self.labels["scan_model"].config(text=self.t("scan_model"))
        self.btn_reset.config(text=self.t("scan_reset"))
        self.btn_step.config(text=self.t("step_done" if self._measure is not None else "step_measure"))
        self.btn_step_default.config(text=self.t("step_default", px=f"{minimap.STEP_MM:.1f}"))
        if self._measure is None:
            self.lbl_step.config(
                text=self.t("step_value", px=f"{self.account.scan.step_mm or minimap.STEP_MM:.1f}"))
        self.btn_adv.config(text=("▾ " if self._adv_open else "▸ ") + self.t("scan_advanced"))
        self.btn_range.config(text=self.t("range_measure"))
        self.btn_manual.config(text=self.t("range_manual_done" if self._manual_stop is not None else "range_manual"))
        self.lbl_px.config(text=self.t("range_px"))
        self.lbl_drop.config(text=self.t("chat_drop"))
        self.btn_drop.config(text=self.t("chat_drop_pick"))

    def pull_label(self):
        """rc13.11.21: "S ~ X px across / Y px up-down" (drift.steps_px, the trip's own unit) and the cut the screen
        makes (pull_trip.max_steps_vec: the leader's view / its crown on ours). rc13.11.28: the zone's line."""
        self.zone_label()
        try:
            s = int(self.vars["pull_steps"].get())
        except (tk.TclError, ValueError):
            return
        if s <= 0:  # rc13.11.22: no step limit, only the screen (the leader's crown on ours)
            self.lbl_pull_px.config(text=self.t("pull_screen"), foreground="#555")
            return
        lim = {d: pull_trip.max_steps_vec(*v) for d, v in (("h", (1, 0)), ("down", (0, 1)), ("up", (0, -1)))}
        text = self.t("pull_px", h=round(drift.steps_px(s, 1, 0)), v=round(drift.steps_px(s, 0, 1)))
        cut = min(lim.values())
        if s > cut:
            text += "  " + self.t("pull_clamped", s=s, n=cut, dirs=", ".join(
                self.t(f"pull_dir_{d}") for d, n in lim.items() if s > n))
        self.lbl_pull_px.config(text=text, foreground="#e65100" if s > cut else "#555")

    def zone_label(self):
        """rc13.11.28: "round your stand spot (X px from the leader)"; orange past STOP_WARN_PX (000827: stop 300, the
        crown over the screen's top edge when the leader stood above us)."""
        lbl = getattr(self, "lbl_pull_zone", None)
        if lbl is None:
            return
        try:
            stop = int(self.vars["leader_stop_px"].get()) if "leader_stop_px" in self.vars else                 self.account.scan.leader_stop_px
        except (tk.TclError, ValueError):
            return
        try:
            zone = int(self.vars["pull_zone_px"].get())
        except (tk.TclError, ValueError, KeyError):
            zone = self.account.scan.pull_zone_px
        text = self.t("pull_zone_hint", stop=stop, zone=zone)
        side = getattr(self, "lbl_guard_side", None)
        if side is not None:
            try:
                n = min(4, max(0, int(self.vars["guard_side"].get())))
            except (tk.TclError, ValueError):
                n = 0
            side.config(text=self.t("guard_sides").split("|")[n])
        role = getattr(self, "lbl_pull_role", None)
        if role is not None:
            try:
                n = min(2, max(0, int(self.vars["pull_role"].get())))
            except (tk.TclError, ValueError):
                n = 0
            role.config(text=self.t("pull_roles").split("|")[n])
        if stop > STOP_WARN_PX:
            text += "  " + self.t("warn_stop_far", px=STOP_WARN_PX)
        try:
            ky = float(self.vars["iso_y_factor"].get())
        except (tk.TclError, ValueError, KeyError):
            ky = self.account.scan.iso_y_factor
        blind = blind_spots(stop, zone, ky)  # rc13.11.33 (7): the zone past our own screen
        if blind:
            text += "\n" + self.t("warn_blind_spot", sides=", ".join(
                f"{self.t('blind_' + side)} {px} px" for side, px in blind))
        room = self._pull_room(zone, ky)  # rc13.11.34 (3): no side of the pull frame left past the zone
        if room:
            text += "\n" + self.t("warn_pull_room", sides=", ".join(self.t("blind_" + side) for side in room))
        lbl.config(text=text, foreground="#e65100" if stop > STOP_WARN_PX or blind or room else "#555")

    def _pull_room(self, zone, ky):
        """rc13.11.34 (3): the sides short of scan.pull_room_min_px when NO side has that much (pull_trip.pull_room)."""
        def num(name, cast):
            try:
                return cast(self.vars[name].get())
            except (tk.TclError, ValueError, KeyError):
                return getattr(self.account.scan, name)
        return pull_room_short(num("pull_view_pct", int), zone, ky, num("zone_exit_margin_px", int),
                               num("pull_room_min_px", int))

    def set_busy(self, running):
        for spin in self.spins:
            spin.config(state="disabled" if running else "normal")
        self.btn_step.config(state="disabled" if running else "normal")
        self.btn_step_default.config(state="disabled" if running else "normal")
        self.btn_range.config(state="disabled" if running else "normal")
        self.btn_manual.config(state="disabled" if running else "normal")
        self.btn_drop.config(state="disabled" if running else "normal")
        if running:
            self.combo_model.config(state="disabled")
        else:
            self.load_model()

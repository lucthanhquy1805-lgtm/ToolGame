"""One account's bot loop, running on its own thread."""
import json
import math
import os
import threading
import time
import traceback
import types
from dataclasses import asdict

from .. import app_paths, hunt_maps, monsters
from ..characters.base import HOTKEYS
from ..logging_setup import rss_mb
from ..features import combat, exploration
from ..features.buff import BuffFeature
from ..features import pull_trip
from ..features.combat import CombatFeature
from ..features.cure_poison import CurePoisonFeature
from ..features.exploration import ExplorationFeature
from ..features.grid_scan import GridScanFeature
from ..features.ring_probe import RingProbeFeature
from ..features.loot import LootFeature
from ..features import leader as leader_mod
from ..features.leader import ARRIVE_STEPS, FIGHT_SLACK, standing
from ..features.lure import LureFeature
from ..features.melee_guard import MeleeGuard
from ..features.support import SupportFeature
from ..features.survival import HealthFeature
from ..features.targeting import TargetingFeature, in_self, iso_dist, reach_toward
from ..vision.geometry import play_max_radius, walk_point
from ..vision.party_bars import icon_fits, own_class, read_panel
from ..vision.hud_numbers import percent
from ..vision.map_name import MapNameReader
from ..vision.name_reader import KillWatcher, NameReader, save_crop
from ..control.arbiter import bind_thread
from ..vision import capture, drift, minimap, party_bars, yolox_mobs
from ..vision.yolox_mobs import detect_centers, ensure_session, session_device
from ..winapi.cursor import CursorProbe, save_png
from ..winapi.hotkeys import poll_escape
from ..winapi.window import virtual_on
from .context import BotContext
from . import detect_proc
from .detector import DetectorThread
from .recorder import SUMMARY_SEC, Recorder, prune_light, prune_records

# Seconds a session waits for the shared mouse before skipping its turn.
MOUSE_WAIT = 8.0
# prompt_train_pirate_orcv5 A.5: the map name on the HUD is read every MAP_HUD_SEC (hunt and observe); the same other
# map MAP_HUD_READS reads in a row = state["map_hud_wrong"] (orange UI line, event map_hud)
MAP_HUD_SEC = 10.0
MAP_HUD_READS = 2
IDLE_PAUSE = 0.05
# PLAN 0.35: the attack spells live on page F2 and a fight used to hand the hotbar back to F1 the moment it
# ended, which the next fight undid (101 of 145650's 202 page switches). Stay on whatever page the last fight
# left open and only go home - the page with heal / potions / return scroll - once nothing has been engaged
# for this long. Heal, potion, buff and cure still switch to their own page whenever they fire.
HOME_IDLE_SEC = 3.0
# PLAN 1.7: longest walk back to the hunt start after a fight (a fence may be in the way).
GO_HOME_MAX_SEC = 20.0
# PLAN 1.11: steps off the hunt start after a fight that are walked back before the next target.
HOME_AFTER_FIGHT = exploration.GO_HOME_START  # rc11.1: 4 steps (was 2: clicks of 2 steps overshoot)
DRIFT_WARN_STEPS = 2.0  # rc12.3: move_range 0, this far off the start = a warning (never a walk)
HOME_MAX_CLICKS = 5  # rc11: a ranged class's walk back to the leader, then it shoots again
BLOCK_SCAN_PX = 200  # rc12.4: boxes this close are read when a walk home is stuck (home_walk.BLOCK_PX 150)
# The tool window taking focus stops the bot (PLAN 0.7) once the game had this long to come forward.
FOCUS_GRACE = 2.0
# Observe mode reads the player's cursor this often, so corpse / HP 0 frames are caught between regular frames.
OBSERVE_TICK = 0.25
RAW_EVERY = 100  # observe: one lossless PNG per this many saved frames (PLAN 0.21)
HP0_FRAME_GAP = 1.0  # while HUD HP is 0: one frame per second (to catch the restart window)
# PLAN 0.38 (24/7): a bad beat restarts the loop; this many errors within LOOP_ERRORS_WINDOW s = really broken.
LOOP_ERRORS_MAX = 20
LOOP_ERRORS_WINDOW = 300.0
# The HUD text HP:x/y was readable and then is not for this long = disconnected / logged out -> safe stop.
HUD_LOST_SEC = 60.0
MEM_EVERY = 600.0  # RSS to the log every 10 min
MEM_GROW_WARN = 6  # warn when it grew this many checks in a row (an hour)
MEM_GROW_MB = 5.0  # smaller rises are noise
# PLAN 0.39 / 6: no click / hold / key this long while a monster is this close or HP is falling = an idle gap
# (event idle_gap). Falling HP + a box within DEFEND_PX and no confirmed target = hit back at once.
IDLE_GAP_SEC = 1.5
IDLE_NEAR_PX = 150
# PLAN 0.46 B2.3: no target for this long (standing around, "stay put" included) = sweep one cursor ring.
RING_IDLE_SEC = 5.0
# PLAN 0.46 B2.3: HP falling and no box within this -> the ring, not _defend (which needs a box).
RING_DEFEND_PX = 100
# rc12.7: a beat step slower than this = event loop_stall (engage = a fight, walk_home / wander = walking)
STALL_SEC = 2.0
# rc13.7: no box within the pick reach for REACH_STEP_IDLE s while boxes are seen farther -> up to REACH_STEP_STEPS
# steps toward the nearest, only when the leader (minimap crown) stays within move_range steps after it (triangle
# bound: leader steps now + the step); move_range 0 / no crown = stand. Event reach_step.
# rc13.10.4 (003436: 4-16 s standing with boxes just past the reach, move_range 1): REACH_STEP_IDLE 2 s, and the leader
# may end up to move_range + REACH_STEP_LEASH steps away.
REACH_STEP_IDLE = 2.0
REACH_STEP_STEPS = 2
REACH_STEP_LEASH = 3
# rc13.8 (055832: 20 reach_steps toward boxes 441-625 px away): a step is only worth it when the box is nearly in
# reach - rc13.10.4: isometric, within the reach toward it (targeting.reach_toward) + REACH_STEP_SLACK_PX.
REACH_STEP_SLACK_PX = 60
IDLE_REASON_SEC = 5.0  # rc13.5: event idle_reason this often while waiting with boxes on screen
PULL_ROLE_LOG_SEC = 30.0  # rc13.11.32: pull_role_fallback at most this often
PULL_HOLD_LOG_SEC = 10.0  # rc13.11.26 C3: one pull_hold event this often while the group heals
PULL_CELL_PX = 40  # rc13.11.26 C4: the direction memory's minimap grid (odometry px)
LOST_SEARCH_CLICKS = 3  # rc13.11.28: the crown lost = this many clicks toward its last read, then stand
LOST_SEARCH_GAP_SEC = 0.8
LOST_SEARCH_PX = 150
LOST_EDGE_PX = 120  # ... only when its last read was this close to the screen's edge (it walked off the screen)
HUD_TOP_PX = 770  # no click on the HUD (px at 1280x960)
LURE_SKIP_SEC = 60.0  # rc13.11.27: a monster lured once is not lured again this long (it stays put if passive) ...
PULL_BLOCKED_LOG_SEC = 5.0  # rc13.11.31: event pull_blocked {why, s} at most this often per reason (hằng số nội bộ)
LURE_SKIP_PX = 60  # ... while its box stands within this of where it stood
# rc13.11.33 (11) / E4 (hằng số nội bộ from the prompt): a trip's kills are counted this long after it came home (kills_10s),
# a zone entry / kill within PULL_SIDE_DEG of the trip's way is "from that way", the last PULL_RESULT_N verdicts all
# failed = pull pause x 2 (at most PULL_PAUSE_MAX_SEC), a kind is judged after PULL_TYPE_MIN_N lures
PULL_KILLS_SEC = 10.0
PULL_SIDE_DEG = 60.0
PULL_RESULT_N = 10
PULL_PAUSE_MAX_SEC = 600.0
PULL_TYPE_MIN_N = 5
LURE_NAME_RETRY_SEC = 0.12  # rc13.11.34 (5, hằng số nội bộ): a lure target's name read again this much later
PULL_MOBS_FILE = "pull_mobs.json"  # {hunt map: {monster: [lures, followed]}} next to the config
NEXT_HOLD_SEC = 1.0  # rc13.11.33 (9): a fight ended this recently with a next target queued = no follow click first
PULL_KILL_AFTER_SEC = 30.0  # a kill this soon after a trip came home = a pulled monster (else one seen on screen)
INTERCEPT_CLICK_SEC = 0.5  # rc13.11.30 F2: one walk click toward the meeting spot this often ...
INTERCEPT_STOP_PX = 30  # ... none once we stand this close to it
INTERCEPT_NEW_SEC = 3.0  # an intercept click this long after the last one = a new monster met (summary intercepts)
SIDE_SAVE_SEC = 60.0  # rc13.11.30 F3: the guard side memory written to pull_dirs.json at most this often
STEP_HUNT_WAIT_SEC = 2.0  # rc13.11.25: the screen empty this long (not one detection gap) = a step-hunt walk
SUPPORT_LOOK_SEC = 0.5  # rc13.11.25: 1 s lagged the follow 3 s, 0.25 s cost the buff queue (e2e h3 22.9 s late)  # rc13.11.15
CLASS_CHECK_SEC = 30.0  # rc13.1: party panel row 1 = MP + crown while the class is not wizard -> red UI line
STOP_JOIN_SEC = 3.0  # rc13.11.30: stop() waits this long for the loop thread to end
STALL_FREE = ("guard", "engage", "walk_home", "wander", "support", "tank_pull", "step_hunt")  # support waits the shared countdown; a pull walks
HP_DROP_SEC = 2.0  # HP lower than a read this recent = being hit
# rc13.10.1 (20261204_031912 / 052106: 126k leader_return a run, 1 frame, 0 kills): a follow decision always clicks
# or sleeps FOLLOW_IDLE_SEC; a monster in reach is fought first while the leader is within leash + FOLLOW_FIGHT_SLACK;
# FOLLOW_BLOCK_CLICKS clicks without FOLLOW_PROGRESS steps of progress = turn +-45 deg, still none = follow_blocked
# (follow paused FOLLOW_PAUSE_SEC, hunt in place); leader events at most every FOLLOW_LOG_SEC unless the state changes.
FOLLOW_IDLE_SEC = 0.3
FOLLOW_FIGHT_SLACK = FIGHT_SLACK
FOLLOW_BLOCK_CLICKS = 3
FOLLOW_PROGRESS = 0.5
FOLLOW_PAUSE_SEC = 5.0
FOLLOW_LOG_SEC = 2.0
# after follow_blocked the same fence is not tried again until the leader's distance changed FOLLOW_MOVED_STEPS or
# FOLLOW_HOLD_SEC passed (e2e b: 4 blocks in 120 s at the same 3.8 steps)
FOLLOW_MOVED_STEPS = 2.0
FOLLOW_HOLD_SEC = 60.0
# rc13.11.23 follow walk (_follow_walk): one click every FOLLOW_CLICK_SEC, the crown read every FOLLOW_READ_SEC in
# between (no click once within leader_stop_px); a click goes at most FOLLOW_MAX_PX and never past half the stop
# distance short of the crown; no FOLLOW_PROGRESS_PX nearer for FOLLOW_TURN_SEC = turn (+-45 deg, only to points
# nearer the leader than we stand), for FOLLOW_STUCK_SEC = stand (follow_blocked). The beat gets the loop back every
# FOLLOW_SLICE_SEC (heal / buff first), the follow goes on next beat.
# rc13.11.24: a click every FOLLOW_CLICK_SEC 0.5 (the target follows a walking leader); "no progress" = the
# picture did not move FOLLOW_MOVE_PX between two reads (drift.screen_shift) AND we got no nearer - a leader that walks
# away as fast as we do is no fence (the old distance-only rule turned +-45 deg then = the zigzag the user saw).
FOLLOW_CLICK_SEC = 0.5
FOLLOW_MOVE_PX = 3
FOLLOW_READ_SEC = 0.25
FOLLOW_MAX_PX = 300
FOLLOW_MIN_PX = 20
FOLLOW_PROGRESS_PX = 20
FOLLOW_TURN_SEC = 2.0
FOLLOW_STUCK_SEC = 6.0
FOLLOW_SLICE_SEC = 3.0
FOLLOW_TURNS = (0, 45, -45)
# rc13.10.1 watchdog: a beat never runs faster than MIN_BEAT_SEC (<= 50 loops/s); the same event more than
# recorder.STORM_RATE times in a second = loop_stall {event, rate}, sleep STORM_SLEEP_SEC, that branch off STORM_LOCK_SEC.
MIN_BEAT_SEC = 0.02
STORM_SLEEP_SEC = 1.0
STORM_LOCK_SEC = 5.0
STORM_BRANCH = {"leader_return": "leader", "leader_follow": "leader", "follow_blocked": "leader",
                "reach_step": "reach_step", "pull_start": "tank_pull", "pull_abort": "tank_pull"}
DEFEND_PX = 70
MISSED_NEAR_PX = 150  # rc13.9: HP falling, no box this close = a monster the model misses (hard case)
MISSED_NEAR_SEC = 10.0


# rc11.1: the minimap / crown / party panel / HUD positions are measured at 1280x960. mG1RN30H r023112 ran at
# 1343x1007: 0 leader_seen, drift 13-20 steps. A hunt does not start on any other client size.
CLIENT_SIZE = (1280, 960)
CLIENT_TOL = 2


def wrong_client_size(rect):
    """(w, h) when the game client is not CLIENT_SIZE (+-CLIENT_TOL), else None."""
    w, h = int(rect.w), int(rect.h)
    ok = abs(w - CLIENT_SIZE[0]) <= CLIENT_TOL and abs(h - CLIENT_SIZE[1]) <= CLIENT_TOL
    return None if ok else (w, h)


def fit_client(window, log, virtual="off"):
    """rc12.1: a client off CLIENT_SIZE is resized to it (SKCU724 ran 1324x993, G1RN30H 1343x1007).
    None when it fits (now), else (w, h, why) of what is still wrong. rc13.11.44: never while the virtual 1280x960
    frame is on for this client (scan.virtual_frame) - the game scales its whole picture with the window."""
    real = window.client_rect()
    bad = wrong_client_size(real)
    if not bad or virtual_on(virtual, real.w, real.h):
        return None
    why = window.resize_client(*CLIENT_SIZE) or "the game kept its size"
    still = wrong_client_size(window.client_rect())
    log(f"game window {bad[0]}x{bad[1]} -> {CLIENT_SIZE[0]}x{CLIENT_SIZE[1]}" + (f" FAILED: {why}" if still else ""))
    return (*still, why) if still else None


class SessionState:
    STOPPED = "stopped"
    RUNNING = "running"
    OBSERVING = "observing"
    DEAD = "dead"
    HUD_LOST = "hud_lost"  # HUD HP numbers gone - safe stop, not a death (PLAN 0.3)
    RETURNED = "returned"  # return scroll used on low HP (PLAN 1.3)
    ERROR = "error"


class AccountSession:
    """Owns the thread, context and features for a single game client."""

    def __init__(self, account, backend, grabber, arbiter, on_state_change=None):
        self.account = account
        self.accounts = 1  # rc13.11.49: accounts the manager runs (2+ = folder names / meta / summary input_wait)
        self.ctx = BotContext(account, backend, grabber, arbiter)
        self.health = HealthFeature(self.ctx)
        self.targeting = TargetingFeature(self.ctx)
        self.buff = BuffFeature(self.ctx, health=self.health)
        self.cure = CurePoisonFeature(self.ctx)
        self.combat = CombatFeature(
            self.ctx,
            health=self.health,
            targeting=self.targeting,
            buff=self.buff,
            cure=self.cure,
        )
        self.exploration = ExplorationFeature(self.ctx, health=self.health, targeting=self.targeting)
        self.loot = LootFeature(self.ctx, targeting=self.targeting)
        # PLAN 0.50: a melee class with pull_mode gathers monsters and walks them home to the group
        self.lure = LureFeature(self.ctx, exploration=self.exploration)
        self.combat.lure = self.targeting.lure = self.lure
        self.grid = GridScanFeature(self.ctx)
        self.support = SupportFeature(self.ctx)  # Giai đoạn B/C: a wizard heals / buffs the party, never walks
        # PLAN 0.46 B2.3: the cursor ring - the only sensor that sees a monster the model has no box for.
        self.ring = RingProbeFeature(self.ctx)
        self.ring.targeting = self.targeting
        self.guard = MeleeGuard(self)  # rc13.11.35: a sword with a leader on screen - CLEAR / PULL / FOLLOW only
        self.on_state_change = on_state_change
        self.state = SessionState.STOPPED
        self.yolox_device = None
        self._thread = None
        self._deadline = None
        self.started_at = None  # monotonic start of the current run (UI run time)
        self._mem_next, self._mem_last, self._mem_rises = 0.0, None, 0
        self._hud_seen = None
        self._hp_prev = None  # (hp, monotonic) of an earlier HUD read (PLAN 0.39)
        self._idle_open = None  # last_action_t when an idle gap started
        self._busy_end = 0.0  # rc12.7: monotonic end of the last fight that did something (never idle)

    @property
    def window(self):
        return self.ctx.window

    def attach_window(self, hwnd, title=""):
        self.ctx.window.hwnd = hwnd
        self.ctx.window.title = title
        self.account.window_title = title

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive() and self.ctx.running

    def _features(self):
        return (self.health, self.targeting, self.buff, self.cure, self.combat, self.exploration, self.loot,
                self.lure, self.support)

    def _set_state(self, state):
        self.state = state
        if self.on_state_change:
            try:
                self.on_state_change(self, state)
            except Exception:
                return

    def _arm_auto_stop(self):
        self.started_at = time.monotonic()
        self.ctx.state["kills"] = 0
        self.ctx.state["kills_chat"] = 0  # kills confirmed by a kill line (loot auto-detect, PLAN 0.27 / 7)
        self.ctx.state["kills_corpse_only"] = 0  # PLAN 0.31: corpse cursor / fall without a kill line
        minutes = self.account.record.auto_stop_min
        self._deadline = time.monotonic() + 60 * minutes if minutes else None

    def _skills_loaded(self):
        """rc13.10 (user 03/12: the wizard's own skills never went out): one skills_loaded line per installed skill -
        what the hunt will press, to hold against the UI. A slot this class never presses says why (class_gate)."""
        acc, rows = self.account, []
        for key in HOTKEYS:
            b = acc.buff(key)
            if b.active:
                # rc13.11.12: a wizard with support on presses the Buff tab rows in the Support queue
                rows.append(dict(key=key, page=b.page, every_s=round(b.period(), 1), target=b.kind, role="buff",
                                 skill=b.skill_id or b.name, when=b.when, mp_stop_pct=b.mp_stop_pct, active=True,
                                 **({"queue": "support"} if acc.buffs_in_support() else {})))
            a = acc.attack(key)
            if a.enabled and a.skill_id:
                rows.append(dict(key=key, page=a.page, every_s=a.cooldown or None, target="monster", role="attack",
                                 skill=a.skill_id, active=self.attacks(), **({} if self.attacks() else
                                                                            {"reason": "class_gate"})))
        if acc.character_class == "wizard":
            for sp in acc.support.spells:
                if sp.enabled and sp.key:
                    members = [acc.support.member_label(m) for m in acc.support.members if m.sig != "self"
                               and (not m.buffs or m.entry(sp)) and not sp.is_self]
                    rows.append(dict(key=sp.key, page=sp.page, every_s=sp.repeat_sec or sp.duration or None,
                                     target=sp.target, role=f"support_{sp.role}", skill=sp.label,
                                     hp_below=sp.hp_below, mp_stop_pct=sp.mp_stop_pct, members=members,
                                     active=acc.support.enabled, **({} if acc.support.enabled else
                                                                    {"reason": "disabled"})))
        rec = self.ctx.recorder
        for r in rows:
            self.ctx.log(f"skill loaded: {r}")
            if rec is not None:
                rec.event("skills_loaded", **r)
        for sp in acc.support_conflicts():  # rc13.11.13 (orange line warn_support_conflict)
            self.ctx.log(f"config_warn: {sp.slot} is a {sp.target} buff every {sp.repeat_sec or sp.duration:.0f} s with "
                         f"HP < {sp.hp_below} % - if it is a heal, set its type to Heal")
            if rec is not None:
                rec.event("config_warn", what="buff_with_hp", key=sp.slot, every_s=sp.repeat_sec or sp.duration,
                          hp_below=sp.hp_below)

    def attacks(self):
        """rc13.7: only the hitting classes (elf, prince, knight ...) run the fight code; the wizard (Main tab class)
        heals / buffs the party and never picks, drags or probes a monster."""
        return self.account.character_class != "wizard"

    def _limit_reached(self):
        """Auto stop (PLAN 0.7): time limit, or the recording hit max_frames."""
        rec = self.ctx.recorder
        if rec is not None and rec.full and rec.mode == "observe":  # a hunt only stops recording (PLAN 0.38)
            self.ctx.log(f"stop: record full ({rec.regular_frames} frames)")
        elif self._deadline is not None and time.monotonic() > self._deadline:
            self.ctx.log(f"stop: auto stop after {self.account.record.auto_stop_min} min")
        else:
            return False
        return True

    def start(self):
        if self.running:
            return False
        if not self.ctx.window.attached:
            self.ctx.log("no game window attached")
            return False
        if not self.ctx.cursors.ready:
            self.ctx.log("attack cursor not registered or shared with another kind -> re-register")
            return False
        rect = self.ctx.rect()
        self.ctx.log(f"game window {int(rect.w)}x{int(rect.h)}")
        # rc12.3: both game PCs hunted on settings they had not chosen - say which file and what it holds
        self.ctx.log(f"settings: {app_paths.data_path(app_paths.CONFIG_FILE)} class={self.account.character_class} "
                     f"scan={asdict(self.account.scan)}")
        if self.account.scan.attack_range_px_learned:
            # rc13.2: a learned reach lives for one hunt (153518 started at a saved 200 px of a 400 px reach)
            self.ctx.log(f"learned reach {self.account.scan.attack_range_px_learned} px dropped: back to the set reach")
            self.account.scan.attack_range_px_learned = 0
        # rc13.10.4: the directional reach lives one hunt; rc13.11.8 B4: "death" of the last hunt (kill_next 137707 ms),
        # sector_cap (a walk lowered a bow sector this hunt), hit_switch memory
        # rc13.11.42 bosung2: the swing reader and its trust flag too (021539 inherited swing_unreliable from 020142 with no
        # event: every no_hit order waited 3 x 2 s)
        for key in ("reach_v", "reach_probe", "dir_ban", "death", "sector_cap", "hit_left", "hit_switch_t",
                    "self_active", "swing_unreliable"):
            getattr(self.ctx, "state", {}).pop(key, None)  # (test doubles carry no state)
        if self.account.character_class == "wizard" and self.account.scan.move_range:
            # rc13.1: a support wizard never walks (041633 ran as prince with move_range 8: 15 melee fights)
            self.ctx.log(f"wizard: move_range {self.account.scan.move_range} -> 0")
            self.account.scan.move_range = 0
        scan = self.account.scan
        if not scan.move_range and scan.roam:
            # rc13.6 (mSKCU724 202808..203026: move 0 + roam = 8-12 wanders a hunt): move_range 0 wins
            self.ctx.log("move_range 0: roam -> off")
            scan.roam = False
        weapon_kind = getattr(self.account, "weapon_kind", None)
        if callable(weapon_kind) and weapon_kind() == "bow" and not scan.attack_range_px:
            # rc13.6 (203905: 20 steps = 400 px set, the bow walked at 282 px): the real reach first
            self.ctx.log("bow: measure the attack range first (Hunt tab, 'measure attack range') - not starting")
            return False  # the Main tab shows warn_need_range (control_panel) until it is measured
        real = self.ctx.window.client_rect()
        resized = wrong_client_size(real)  # rc13.11: event window_resize below
        if virtual_on(scan.virtual_frame, real.w, real.h):  # rc13.11.44: no resize, the bot sees 1280x960 virtual px
            resized = None
            self.ctx.log(f"virtual frame 1280x960 over the client {real.w}x{real.h} at ({real.x}, {real.y}), "
                         f"scale {real.w / 1280:.3f} x {real.h / 960:.3f}, upscale {scan.virtual_upscale}")
        bad = fit_client(self.ctx.window, self.ctx.log, scan.virtual_frame)
        if bad:
            self.ctx.log(f"WARNING: game window {bad[0]}x{bad[1]}, the bot needs {CLIENT_SIZE[0]}x{CLIENT_SIZE[1]} "
                         f"(+-{CLIENT_TOL} px) - not starting ({bad[2]})")
            return False

        try:
            # PLAN 0.33: onnxruntime threads before the FIRST session is built; a cached session keeps its own.
            self._use_provider()
            yolox_sess = ensure_session(self.account.hunt_map, self.account.scan.input_size)
        except FileNotFoundError as exc:
            self.ctx.log(str(exc))
            return False
        except Exception as exc:
            self.ctx.log(f"YOLOX model load error: {exc}")
            self._set_state(SessionState.ERROR)
            return False

        # rc13.11.44: how pictures are taken / scaled up; rc13.11.49: this account's own grabber (two clients may differ)
        grab = getattr(self.ctx.grabber, "inner", self.ctx.grabber)
        grab.mode, grab.upscale, grab.on_event = scan.capture_mode, scan.virtual_upscale, self._capture_event
        getattr(self.ctx.grabber, "fallback", {}).clear()
        self._join_input()
        self.ctx.log(f"capture: {scan.capture_mode}")
        self.ctx.reset_stop()
        self.ctx.stats.start()  # PLAN 4.1
        self._arm_auto_stop()
        self.ctx.state["focus_stop_after"] = time.monotonic() + FOCUS_GRACE
        self.ctx.window.activate()
        time.sleep(0.2)
        # PLAN 0.34: which hotbar page the player left open is unknown, so press the home page once and
        # remember it; every slot press from here on switches page only when it has to.
        # PLAN 1.7: the hunt starts HERE - the range, the walk back and the pull all measure from this point.
        self.ctx.state["offset"] = (0.0, 0.0)
        for key in ("pull", "go_home", "home", "ring_first", "follow_counts",
                    # rc12.1: walks / reach cap / no damage / out of arrows last until the bot is started again
                    "drift_log", "drift_warned", "near_caps", "kill_t", "no_damage", "out_of_arrows",
                    "brake_log", "wizard_suspect",  # rc12.6, rc13.1
                    "weapon_bad_n", "weapon_mismatch", "class_suspect", "leader_return"):  # rc13.5
            self.ctx.state.pop(key, None)
        self.ctx.state["hotbar_page"] = None
        self.ctx.goto_page(self.account.home_page or "F1")
        for feature in self._features():
            feature.on_start()
        if getattr(self, "ring", None) is not None:  # rc12.1: phantom spots are per hunt (bare test doubles: none)
            self.ring.on_start()
        if getattr(self, "guard", None) is not None:
            self.guard.on_start()
        if not self.ctx.running:
            # ESC during the opening buffs.
            for feature in self._features():
                feature.on_stop()
            self._leave_input()
            self.ctx.log("stopped")
            return False
        # PLAN 0.27: kill lines are read during the hunt too (chat_kill ends a fight, loot waits for "획득").
        catalog = self._zone_catalog()
        reader = NameReader(catalog, "chat")
        self.targeting.kill_watch = KillWatcher(reader) if reader.available else None
        self.targeting.name_reader = NameReader(catalog)
        self.ctx.log(f"chat kill lines: {'on' if reader.available else 'off (no chat pictures for this zone)'}")
        try:  # rc13.11.30 (9): every hunt keeps events + summary + meta; pictures only with the box on
            light = not self.account.record.while_hunting
            more = {"grabber": grab, "accounts": self.accounts, "input_ctl": self.ctx.input} if self.accounts > 1 else {}
            self.ctx.recorder = Recorder(self.account, "hunt", rect=self.ctx.rect(), light=light, **more)
            self.ctx.log(f"recording{' (light: no pictures)' if light else ''} -> {self.ctx.recorder.path}")
            for path in prune_light(self.account.record.light_keep_days, self.account.record.light_keep_mb,
                                    keep=self.ctx.recorder.path):
                self.ctx.log(f"light record past {self.account.record.light_keep_days} days / "
                             f"{self.account.record.light_keep_mb} MB: deleted {path}")
        except Exception as exc:
            self.ctx.log(f"record start error: {exc}")
        self._pull_clean_t = None  # rc13.11.20: the pull ring clock starts on the first beat
        self.ctx.state.pop("pull_home_t", None)
        sc = self.account.scan
        on = bool(sc.melee_pull and self.account.weapon_kind() == "sword" and self.attacks())
        if self.ctx.recorder is not None:  # summary pull_trips.on: kills_per_15min with the pull on vs off
            self.ctx.recorder.event("pull_settings", on=on, r_px=sc.pull_r_px, wait_s=sc.pull_wait_sec,
                                    steps=sc.pull_steps or "screen", mobs=sc.pull_mobs, far_s=sc.pull_far_sec,
                                    abort_hp=sc.pull_abort_hp, max_s=sc.lure_max_sec, stop_px=sc.leader_stop_px,
                                    zone_px=sc.pull_zone_px, burst_pct=sc.pull_burst_pct, min_hp=sc.pull_min_hp,
                                    party_hp=sc.pull_party_hp, leash_px=sc.pull_leash_px, view_pct=sc.pull_view_pct,
                                    min_gap_px=sc.pull_min_gap_px, empty_stop=sc.pull_empty_stop,
                                    pause_s=sc.pull_pause_sec, role=sc.pull_role, follow_wait_s=sc.pull_follow_wait_sec,
                                    abort_zone=sc.pull_abort_on_zone_mob, abort_leader_hp=sc.pull_abort_leader_hp,
                                    aggro_px=sc.lure_aggro_px, show_s=sc.lure_show_sec,
                                    success_s=sc.pull_success_sec, follow_min_pct=sc.pull_follow_min_pct)
            # rc13.11.34 (3): summary pull_room_px - the pull frame's px past the zone + exit margin per side
            room = pull_trip.pull_room(sc.pull_view_pct, sc.pull_zone_px, sc.iso_y_factor, sc.zone_exit_margin_px)
            self.ctx.recorder.event("room_check", on=on, min_px=sc.pull_room_min_px, **room)
        self._pull_empty, self._pull_pause_until = 0, 0.0  # rc13.11.30: empty trips in a row / no trip until
        # rc13.11.33: the crown-slide scale (pull_trip D), trips waiting for their success verdict, the last results,
        # the pause multiplier while luring finds nothing (E4)
        self._odo, self._pull_evals, self._pull_results, self._pull_pause_x = {"k": None, "samples": []}, [], [], 1
        self.ctx.state.pop("pull_ineffective", None)
        if resized and self.ctx.recorder is not None:
            self.ctx.recorder.event("window_resize", was=list(resized[:2]), now=list(CLIENT_SIZE), ok=True)
        notes = getattr(self.account.support, "migrated", None)
        if notes:  # rc13.11: a v1 Support config was turned into skill rows when it was loaded
            self.ctx.log("support config migrated to rc13.11 rows - check the Support tab: " + "; ".join(notes))
        self._skills_loaded()
        # PLAN 0.31: YOLOX on its own thread; targeting / combat read its newest result.
        try:
            self.targeting.detector = DetectorThread(self.ctx)
            self.ctx.log(f"detector thread: {self.targeting.detector.describe()}")
        except Exception as exc:
            self.targeting.detector = None
            self.ctx.log(f"detector thread off ({exc}), detecting in the loop")
        if self.targeting.detector is not None:
            self.targeting.detector.start()
        unblock = getattr(self.ctx.input, "unblock", None)
        if callable(unblock):
            unblock()  # rc13.11.30: the last stop blocked clicks
        self._walk_cancelled = False
        if not getattr(self, "_atexit", False):  # rc13.11.30: closing the app any way = the stop click too
            import atexit
            atexit.register(lambda: self.stop() if self.running else None)
            self._atexit = True
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"session-{self.account.id}")
        self._thread.start()
        self._set_state(SessionState.RUNNING)
        self.yolox_device = session_device(yolox_sess)
        if yolox_mobs.FALLBACKS:  # PLAN 0.48: "auto" and DirectML failed to load or lost the speed race
            self.ctx.log(f"DirectML not used, detecting on the CPU: {yolox_mobs.FALLBACKS[-1][1]}")
        for path, (gpu_ms, cpu_ms) in yolox_mobs.PROBES.items():
            self.ctx.log(f"[detect] {os.path.basename(path)}: DirectML {gpu_ms} ms, CPU {cpu_ms} ms")
        hunt = hunt_maps.get(self.account.hunt_map)
        self.ctx.log(f"started as {self.ctx.character.name_en} / {hunt.name_en} [{self.yolox_device}]")
        return True

    def _capture_event(self, name, **data):
        """rc13.11.44: vision/capture's fallback (BitBlt read black / failed -> mss) to the log and events.jsonl."""
        self.ctx.log(f"capture: {name} {data}")
        rec = getattr(self.ctx, "recorder", None)
        if rec is not None:
            rec.event(name, **data)

    def _use_provider(self):
        """PLAN 0.33 / 0.48: onnxruntime threads + provider before the FIRST session is built; rc13.11.11 A1:
        DirectML (auto / gpu) runs in a child process (runtime/detect_proc), CPU stays here."""
        scan = self.account.scan
        yolox_mobs.THREADS = scan.detect_threads
        yolox_mobs.PROVIDER = scan.detect_provider
        self.ctx.state.pop("detector_cpu", None)
        remote = detect_proc.install(scan.detect_provider, scan.detect_threads, on_crash=self._detector_crash,
                                     log=self.ctx.log, shared=bool(getattr(self.ctx.arbiter, "_members", ())))
        if remote is not None:
            self.ctx.log(f"detector process pid {remote.pid} ({scan.detect_provider})")

    def _detector_crash(self, exit_code, n, cpu):
        """rc13.11.11 A1: the detector child died (driver crash) - the hunt goes on, the child restarts."""
        rec = self.ctx.recorder
        if rec is not None:
            rec.event("detector_crash", exit_code=exit_code, n=n, cpu_fallback=cpu)
            rec.count("detector_crash")
        if cpu:
            self.ctx.state["detector_cpu"] = True  # orange line warn_detector_cpu (control_panel)

    def start_observe(self):
        """Mode 1 of PLAN 0.6: grab + detect + record only. Never touches mouse/keyboard."""
        if self.running:
            return False
        if not self.ctx.window.attached:
            self.ctx.log("no game window attached")
            return False
        try:
            if not self.account.record.no_model:
                self._use_provider()
                ensure_session(self.account.hunt_map)
            self.ctx.recorder = Recorder(self.account, "observe", rect=self.ctx.rect())
        except Exception as exc:
            self.ctx.log(f"observe start error: {exc}")
            return False
        self.ctx.reset_stop()
        self._arm_auto_stop()
        self._thread = threading.Thread(target=self._run_observe, daemon=True, name=f"observe-{self.account.id}")
        self._thread.start()
        self._set_state(SessionState.OBSERVING)
        self.ctx.log(f"observing -> {self.ctx.recorder.path}")
        return True

    def _run_observe(self):
        # No poll_escape here: the player uses ESC in game while we only watch.
        # Stop comes from the button (or the game window closing / frame cap).
        # Every OBSERVE_TICK the player's cursor (+ HUD HP) is read; a frame is saved every
        # rec.interval, or at once when the cursor turns into the corpse cross / HP reads 0.
        rec = self.ctx.recorder
        use_model = not self.account.record.no_model
        # PLAN 0.16: zone catalog -> name over the monster under an attack cursor + kills from the chat.
        catalog = self._zone_catalog()
        names = NameReader(catalog)
        kills = KillWatcher(NameReader(catalog, "chat"))
        next_regular = next_hp0 = 0.0
        prev_kind = None
        self._mem_next, self._mem_last, self._mem_rises = 0.0, None, 0
        try:
            while self.ctx.running and not self._limit_reached():
                if not self.ctx.window.is_alive():
                    self.ctx.log("game window closed")
                    break
                self._recording_tick()
                self._watch_memory()
                self._stats_tick()
                rec = self.ctx.recorder
                if rec is None:
                    break
                rect = self.ctx.rect()
                # PLAN 0.17: one consistent read; the probe's last_* may change before the frame is saved.
                cursor, md5, cursor_image, pos = CursorProbe.read()
                kind = self.ctx.cursors.classify(cursor, md5 or "") or "unknown"
                hud = self.ctx.read_hud(rect)
                hp, mp = hud["hp"], hud["mp"]
                # PLAN 0.15: the UI shows ctx.state while a session runs; observe used to leave it at 100%.
                self.ctx.state["hp"], self.ctx.state["mp"] = percent(hp), percent(mp)
                now = time.monotonic()
                event = None
                if kind == "corpse" and prev_kind != "corpse":
                    event = "corpse"
                elif hp is not None and hp[0] == 0 and now >= next_hp0:
                    event, next_hp0 = "hp0", now + HP0_FRAME_GAP
                prev_kind = kind
                if event is None and now < next_regular:
                    self.ctx.sleep(OBSERVE_TICK)
                    continue
                if event is None:
                    next_regular = now + rec.interval
                char = self.ctx.char_pos(rect)
                frame = self.ctx.grabber.grab_bgr(rect)
                self._watch_map(frame)
                t0 = time.perf_counter()
                hits = detect_centers(
                    frame, char[0], char[1], radius=play_max_radius(rect.w, rect.h, char[0], char[1]),
                    map_key=self.account.hunt_map, conf=self.account.scan.conf_for(self.account.hunt_map),
                ) if use_model else []
                detect_ms = 1000 * (time.perf_counter() - t0) if use_model else None
                mouse = None
                if pos is not None and rect.contains(*pos):  # rc13.11.44: the mouse in the bot's (virtual) px
                    mouse = [round(v) for v in rect.to_local(*pos)]
                extra = {"mouse": mouse, "cursor": kind, "hash": cursor, "md5": md5, "hp": list(hp) if hp else None,
                         "mp": list(mp) if mp else None}
                plate = names.read_near(frame, mouse) if kind == "attack" and mouse else None
                if plate:
                    extra.update(monster_name=plate["name"], monster_class=plate["class"], name_score=plate["score"])
                new_kills = kills.update(frame) if kills.reader.available else []
                rec.count("chat_frames")
                rec.count("chat_lines", kills.last_lines)  # PLAN 0.21: summary shows whether the chat was read
                if new_kills:
                    extra["kills"] = new_kills
                    self.ctx.state["kills"] = self.ctx.state.get("kills", 0) + len(new_kills)
                    event = event or f"kill:{new_kills[-1]}"
                if event:
                    extra["event"] = event
                rec.begin_scan()
                saved = rec.frame(frame, hits, char=char, detect_ms=detect_ms, force=True, extra=extra)
                if saved and rec.frames % RAW_EVERY == 1:
                    # PLAN 0.21: live kills were 0 while the same frames read offline (JPEG) give 8 -> keep some
                    # lossless frames to compare raw pixels with the JPEG.
                    save_png(os.path.join(rec.path, "raw", saved.replace(".jpg", ".png")), frame)
                if plate and saved:
                    save_crop(os.path.join(rec.path, "names", saved.replace(".jpg", ".png")), frame, plate["box"])
                if mouse and getattr(self.ctx, "seen", None) is not None:
                    self.ctx.seen.add(cursor, md5, cursor_image, mouse,
                                      record=rec.path, frame=saved)
                self.ctx.sleep(OBSERVE_TICK)
        except Exception as exc:
            self.ctx.log(f"observe error: {exc}")
            self._set_state(SessionState.ERROR)
        finally:
            self._close_recorder()
            if getattr(self.ctx, "seen", None) is not None:
                self.ctx.seen.save()
            self.ctx.request_stop()
            self.ctx.grabber.close_thread()
            if self.state == SessionState.OBSERVING:
                self._set_state(SessionState.STOPPED)

    def _close_recorder(self):
        rec, self.ctx.recorder = self.ctx.recorder, None
        if rec is not None:
            summary = rec.close()
            if rec.mode == "hunt":
                self.last_summary = summary  # rc13.11.30 (10): the Stats tab's report of this run
            self.ctx.log(f"record saved: {rec.path} {summary}")
            self._prune_records()

    def _prune_records(self):
        keep = self.ctx.recorder.path if self.ctx.recorder is not None else None
        try:
            for path in prune_records(self.account.record.max_gb * 1024 ** 3, keep=keep):
                self.ctx.log(f"records over {self.account.record.max_gb} GB: deleted {path}")
        except Exception as exc:
            self.ctx.log(f"records cleanup error: {exc}")

    def _recording_tick(self):
        """PLAN 0.38: the frame cap ends the PICTURES, never the hunt (rc13.11.17: nor events.jsonl / summary.json - the
        town stop of m6TSF63T 16:32 came 20 min after the cap closed its recording); a long recording rotates into a new
        folder every recorder.ROTATE_SEC (the cap counts the frames of all of them)."""
        rec = self.ctx.recorder
        if rec is None:
            return
        now = time.monotonic()
        if now - getattr(self, "_summary_t", now) >= SUMMARY_SEC and callable(getattr(rec, "snapshot", None)):
            rec.snapshot()  # rc13.10.1: summary.json exists even when the run is killed
        if not hasattr(self, "_summary_t") or now - self._summary_t >= SUMMARY_SEC:
            self._summary_t = now
        if rec.full and not getattr(rec, "cap_said", False):
            rec.cap_said = True
            self.ctx.log("recording cap reached: no more pictures, events and hunting continue")
        if rec.due_rotation:
            mode, prior = rec.mode, rec.regular_frames
            self._light_rec = getattr(rec, "light", False)
            self._close_recorder()
            try:
                self.ctx.recorder = Recorder(self.account, mode, rect=self.ctx.rect(), prior_frames=prior,
                                             light=getattr(self, "_light_rec", False))
                self.ctx.log(f"recording -> {self.ctx.recorder.path} (rotated)")
            except Exception as exc:
                self.ctx.log(f"record rotate error: {exc}")

    def _watch_memory(self):
        """PLAN 0.38: RSS every MEM_EVERY s; a steady rise over an hour is a leak worth reporting."""
        now = time.monotonic()
        if now < self._mem_next:
            return
        self._mem_next = now + MEM_EVERY
        rss = rss_mb()
        if rss is None:
            return
        grew = self._mem_last is not None and rss > self._mem_last + MEM_GROW_MB
        self._mem_rises = self._mem_rises + 1 if grew else 0
        self._mem_last = rss
        warn = f" - WARNING: grew {self._mem_rises} checks in a row" if self._mem_rises >= MEM_GROW_WARN else ""
        self.ctx.log(f"memory: RSS {rss:.0f} MB{warn}")
        if self.ctx.recorder is not None:
            self.ctx.recorder.event("memory", rss_mb=round(rss, 1), rises=self._mem_rises)

    def _stats_tick(self):
        """PLAN 4.1: records/stats_<date>.json every stats.SAVE_EVERY_SEC (10 min) for a 24/7 night."""
        path = self.ctx.stats.tick(account=self.account.name)
        if path:
            self.ctx.log(f"statistics saved: {path}")

    def _hud_lost(self):
        """PLAN 0.38: HP text readable before and gone for HUD_LOST_SEC = disconnected / logged out."""
        now = time.monotonic()
        if self.ctx.state.get("hp_abs") is not None:
            self._hud_seen = now
            return False
        if self._hud_seen is not None and now - self._hud_seen > HUD_LOST_SEC:
            self.ctx.log(f"game HUD gone for {HUD_LOST_SEC:.0f} s (disconnected / logged out?) -> safe stop")
            return True
        return False

    def _watch_map(self, frame=None, now=None):
        """The map name on the HUD (vision/map_name) vs the zone picked on the Main tab - see MAP_HUD_SEC."""
        now = time.monotonic() if now is None else now
        if now - getattr(self, "_map_t", -1e9) < MAP_HUD_SEC:
            return
        self._map_t = now
        try:
            if frame is None:
                frame = self.ctx.grabber.grab_bgr(self.ctx.rect())
            reader = getattr(self, "_map_reader", None) or MapNameReader()
            self._map_reader = reader
            seen = reader.read(frame)[0]
        except Exception:
            return
        if seen is None:
            return  # not readable (a busy background): keep the last answer
        st, rec = self.ctx.state, self.ctx.recorder
        st["real_map_hud"] = seen
        if rec is not None:
            rec.real_map_hud = seen
        wrong = not monsters.fits_map_name(monsters.for_real_map(self.account.record.real_map), seen)
        self._map_wrong_n = getattr(self, "_map_wrong_n", 0) + 1 if wrong else 0
        if not wrong:
            st.pop("map_hud_wrong", None)
        elif self._map_wrong_n == MAP_HUD_READS:
            st["map_hud_wrong"] = seen
            self.ctx.log(f"WARNING: the HUD says {seen}, the zone picked is {self.account.record.real_map}")
            if rec is not None:
                rec.event("map_hud", seen=seen, selected=self.account.record.real_map)

    def _zone_catalog(self, frame=None):
        """PLAN 0.39 / 7: the catalog the chat kill lines and names are read with.

        001245 hunted 타락한 축복의 땅의 봄 with the zone still "오염된 축복의 땅 - 오크의 땅": the purple-orc kill lines
        were never matched (1 kill counted). The map name on screen wins over the saved zone; without it, the zone
        of the selected hunt map does. A correction is logged and written back to record.real_map."""
        rec = self.account.record
        cat = monsters.for_real_map(rec.real_map)
        hunt = hunt_maps.base_key(self.account.hunt_map)
        seen = None
        try:
            if frame is None:
                frame = self.ctx.grabber.grab_bgr(self.ctx.rect())
            seen = MapNameReader().read(frame)[0]
        except Exception as exc:
            self.ctx.log(f"map name not read: {exc}")
        if seen:
            if monsters.fits_map_name(cat, seen):
                return cat
            cands = [c for c in monsters.load_all() if monsters.fits_map_name(c, seen)]
            new = next((c for c in cands if c.hunt_map == hunt), cands[0] if cands else None)
            why = f"the map on screen is {seen}"
        elif cat is None or cat.hunt_map != hunt:
            new, why = monsters.for_hunt_map(hunt), f"the hunt map is {hunt}"
        else:
            return cat
        if new is None or new is cat:
            if seen:
                self.ctx.log(f"WARNING: zone '{rec.real_map}' but {why} (no catalog for it)")
            return cat
        self.ctx.log(f"WARNING: zone '{rec.real_map}' but {why} -> zone set to '{new.zone_name}' "
                     f"(names and chat kill lines of {new.key})")
        if new.hunt_map and new.hunt_map != hunt:
            self.ctx.log(f"WARNING: the model is for {hunt}, this ground's model is {new.hunt_map}")
        rec.real_map = new.zone_name
        return new

    def _walk_home(self, rect, follow=False):
        """PLAN 1.7: walk back the way we came, one click at a time, after a fight out in the field.

        PLAN 1.11: ExplorationFeature.walk_home, which walks back even with a monster in reach (wander, used
        here before, refuses to), until the offset says we are there (or GO_HOME_MAX_SEC passes - a fence may
        be in the way).
        rc13.10.1: -> walk clicks made. ``follow`` = walking after a SEEN leader (session._leader_return): the
        move_range 0 / home_ok gates are for the spot of Start and do not apply; FOLLOW_BLOCK_CLICKS clicks without
        progress = +-45 deg, then follow_blocked (follow paused FOLLOW_PAUSE_SEC).
        """
        if standing(self.targeting):
            self.ctx.state.pop("go_home", None)  # rc13.11.23: a follower that stands never walks home / back
            return 0
        away = self.targeting.steps_from_home()
        # PLAN 1.11: after a fight, anything past HOME_AFTER_FIGHT steps is walked back before the next target
        # (20261128_142729: the elf drifted ~69 steps with 0 go_home in 905 s).
        if (away is not None and away > HOME_AFTER_FIGHT and self.account.scan.move_range
                and not self.lure.active):  # PLAN 0.50: a lure trip walks home only when the lure says so
            self.ctx.state["go_home"] = True
        if not self.ctx.state.pop("go_home", False):
            return 0
        scan = self.account.scan
        if not scan.move_range and not scan.roam and not follow:
            # Giai đoạn A: move_range 0 never walks, not even home (a range_walk only ends the fight).
            # rc12.3: say so when the character has drifted off its spot - a warning only, no step.
            warned = self.ctx.state.get("drift_warned", 0.0)
            if away is not None and away > DRIFT_WARN_STEPS and away >= warned + DRIFT_WARN_STEPS:
                self.ctx.state["drift_warned"] = away
                self.ctx.log(f"WARNING: the character is {away:.1f} steps off its starting spot "
                             f"(move range 0: not walking back)")
                rec = self.ctx.recorder
                if rec:
                    rec.event("drift_warning", steps=round(away, 1))
            return 0
        home_ok = getattr(type(self.exploration), "home_ok", None)  # the class: doubles answer any name
        if (not follow and not scan.roam and self.account.character.style.name != "MELEE" and callable(home_ok)
                and not home_ok(self.exploration, away if away is not None else 0.0)):
            return 0  # rc13.3: a standing class never walks home right after a fight / without the minimap
        # rc11.1: within 4 steps nobody walks (a click is 2 steps: it only overshoots)
        deadline = time.monotonic() + (0 if away is not None and away <= exploration.GO_HOME_START and not follow
                                       else GO_HOME_MAX_SEC)
        leader = getattr(self.targeting, "leader", None)
        # rc11: a ranged class gives the walk up after HOME_MAX_CLICKS and shoots again (r010326: 21 clicks, 20 s)
        ranged = getattr(self.targeting, "ranged", None)
        ranged = callable(ranged) and ranged()
        cap = HOME_MAX_CLICKS if ranged and leader is not None and leader.active() else None
        # rc12.4: a melee class never gives up - stuck = fight what blocks the way / turn round it (home_walk)
        unstick = None if ranged else getattr(self.exploration, "unstick", None)
        clicks, carry_on, last_way = 0, False, None
        see_home = getattr(type(self.targeting), "see_home", None)  # the class: doubles answer any name
        while self.ctx.running and time.monotonic() < deadline and (cap is None or clicks < cap):
            poll_escape(self.ctx)
            seen = leader is not None and leader.active()
            frame = None
            if seen:  # 3.0-L v2: walk to the crown, re-read after every click (it sets the offset)
                try:
                    frame = self.ctx.grabber.grab_bgr(rect)
                    self.ctx.state["home_frame"] = frame  # rc13.2: exploration keeps the click off members
                    if callable(see_home):  # rc12.5: odometry too, and the crown on screen
                        see_home(self.targeting, frame, self.ctx.char_pos(rect))
                    else:
                        leader.update(frame, rect.w)
                except Exception:
                    seen = False
                if leader.arrived() or leader.lost():
                    break  # there / crown gone > LOST_SEC: stand, never walk by counted clicks
                seen = seen and leader.vec is not None
                if seen and leader.steps() <= ARRIVE_STEPS:
                    self.ctx.sleep(exploration.HOME_CLICK_SEC)  # there once: no click, read again
                    continue
            away = self.targeting.steps_from_home()
            if away is None or (away <= exploration.GO_HOME_STOP and not seen):
                break
            way = self.exploration.home_dir()
            if way is not None and last_way is not None and way == (last_way + 4) % 8:
                break  # rc12.5: E then W (021013: 15 s of it at 3.5 steps) = we are on it
            last_way = way
            idx = None
            if unstick is not None:
                char = self.ctx.char_pos(rect)
                near = _in_range_box(self.targeting, rect, char)
                if near is not None:
                    # rc12.5: a monster inside move_range of the leader on the way (021013 f_00113: an orc archer
                    # next to us while we clicked E/W) - fight it first, then walk on
                    _home_fight(self.ctx, self.targeting, "in_range", near)
                    carry_on = True
                    break
                hp_falling = getattr(self, "_hp_falling", None)
                if callable(hp_falling) and hp_falling() and any(
                        math.hypot(p[0] - char[0], p[1] - char[1]) <= DEFEND_PX
                        for p in _home_boxes(self.targeting, rect, char)):
                    # being hit by a monster next to us on the way: hit back first (heal as usual), then walk on
                    _home_fight(self.ctx, self.targeting, "hp_falling", None)
                    carry_on = True
                    break
                if frame is None:
                    frame = self.ctx.grabber.grab_bgr(rect)
                kind, arg = unstick.step(leader.steps() if seen else away, frame, way,
                                         lambda: [p for p in _home_boxes(self.targeting, rect, char)
                                                  if not _banned(self.targeting, p)],  # read only when stuck
                                         char, self.account.scan.step_mm, seen=seen)
                if unstick.warn_due():
                    _stuck_warn(self.ctx, unstick, away)
                if kind == "block":
                    _home_fight(self.ctx, self.targeting, "mob_block", arg)
                    carry_on = True
                    break
                idx = arg
            if not self.exploration.walk_home(rect, self.ctx.char_pos(rect), idx):
                break
            clicks += 1
            self.ctx.sleep(exploration.HOME_CLICK_SEC)  # no stacked clicks: each one counted 2 steps never walked
        else:
            carry_on = unstick is not None and self.ctx.running and clicks > 0  # the slice is over, not the walk
        if carry_on:
            self.ctx.state["go_home"] = True  # the next beat (heal / buff / fight first) walks on
            return clicks
        if unstick is not None:
            unstick.reset()
        self.lure.home()
        pull = self.ctx.state.get("pull")
        if pull and pull.get("until") is None:
            pull["until"] = time.monotonic() + combat.PULL_FOLLOW_SEC
        left = self.targeting.steps_from_home()
        self.ctx.log(f"back at the start ({left if left is not None else 0.0:.1f} steps off"
                     + (f", drift vs minimap {self.targeting.home_drift():.1f})"
                        if self.targeting.home_drift() is not None else ")"))
        return clicks

    def _melee_home(self):
        """rc12.4: nothing to fight - a melee guard off its leader walks home by _walk_home (stuck -> fight the
        blocker / turn round), not by wander's straight clicks."""
        if self.lure.active or standing(self.targeting):
            return False
        if self.ctx.state.get("go_home"):
            return True
        scan, tg = self.account.scan, self.targeting
        if scan.roam or not scan.move_range or tg.ranged() or self.ctx.state.get("leader_lost"):
            return False
        away = tg.steps_from_home()
        return away is not None and away > exploration.GO_HOME_START

    def _pull_follow(self, char):
        """PLAN 1.7: nothing to fight at the start point - did the monster we pulled ever arrive?"""
        pull = self.ctx.state.get("pull")
        if not pull or pull.get("until") is None or time.monotonic() < pull["until"]:
            return
        rec = self.ctx.recorder
        tries = pull.get("tries", 1)
        if rec:
            rec.event("pull_follow_fail", tries=tries)
            rec.count("pull_follow_fail")
        if tries >= combat.PULL_RETRIES:
            ox, oy = self.ctx.offset()
            spot = pull.get("spot") or (0.0, 0.0)
            self.targeting.block((char[0] + spot[0] - ox, char[1] + spot[1] - oy))
            self.ctx.log(f"pulled monster never followed after {tries} trips - spot blacklisted")
            self.ctx.state["pull"] = None
        else:
            self.ctx.log(f"pulled monster never followed (trip {tries}) - going out again")
            pull["until"] = None

    def _hp_falling(self):
        """PLAN 0.39: HUD HP lower than a read up to HP_DROP_SEC ago."""
        hp, now = self.ctx.state.get("hp_abs"), time.monotonic()
        if not hp:
            return False
        prev = self._hp_prev
        if prev is None or now - prev[1] > HP_DROP_SEC or hp[0] > prev[0]:
            self._hp_prev = (hp[0], now)
            return False
        return hp[0] < prev[0]

    def _nearest_box(self, char):
        boxes = [(math.hypot(x - char[0], y - char[1]), (x, y)) for x, y in self.targeting.last_monsters]
        return min(boxes) if boxes else (None, None)

    def _missed_near(self, rect, char, falling, now=None):
        """rc13.9 (201446 f_00023: a lizard ~110 px away, no box): hit with no box within MISSED_NEAR_PX = the
        model misses that monster -> hard case "missed_near" (the frame + a 300 px crop around us, no label),
        at most every MISSED_NEAR_SEC. The ring sweep ("hp_falling") then looks for it with the cursor."""
        now = time.monotonic() if now is None else now
        if not falling or now - getattr(self, "_missed_t", -1e9) < MISSED_NEAR_SEC:
            return
        dist, _p = self._nearest_box(char)
        if dist is not None and dist <= MISSED_NEAR_PX:
            return
        self._missed_t = now
        self.ctx.hard_case(rect, char, kind="missed_near", src="hp_falling")

    def _defend(self, rect, char, falling):
        """PLAN 0.39 / 6: being hit and nothing confirmed -> hover the nearest box next to us; only an attack cursor
        there is fought (crowded grounds: another player must never be hit). One hover, ~20 ms."""
        dist, point = self._nearest_box(char)
        if not falling:
            return None
        if dist is None or dist > RING_DEFEND_PX:
            # PLAN 0.46 B2.3: being hit by something the detector cannot see - ask the cursor.
            ring = getattr(self, "ring", None)  # test doubles call _defend on a bare namespace
            urgent = dist is None or dist > MISSED_NEAR_PX  # rc13.11.2
            return ring.sweep(rect, char, "hp_falling", urgent=urgent) if ring is not None else None
        if dist > DEFEND_PX:
            return None
        target = self.targeting.probe([(int(point[0]), int(point[1]))], rect)
        rec = self.ctx.recorder
        if rec:
            rec.count("defend" if target is not None else "defend_no_cursor")
        if target is not None:
            self.ctx.log(f"HP falling, hitting back the nearest box {point} ({dist:.0f}px, attack cursor)")
        return target

    def _idle_watch(self, char, falling, acting=False):
        """PLAN 0.39 / 6: idle_gap = no action for IDLE_GAP_SEC while a monster is near or HP falls.

        rc12.7: a fight is never idle (a melee hold / one elf click clicks nothing for 10-20 s: 011014 reported
        16 s "gaps" that were fights), and a gap ends when this beat engages (``acting``), not at the fight's last
        click."""
        act = getattr(self.ctx.input, "last_action_t", None)
        if act is None:
            return
        now = time.monotonic()
        ref = max(act, getattr(self, "_busy_end", 0.0))
        if self._idle_open is not None and (acting or ref > self._idle_open):
            sec = (now if acting else ref) - self._idle_open
            self._idle_open = None
            rec = self.ctx.recorder
            if rec:
                rec.count("idle_gap")
                rec.timing("idle_gap_sec", sec)
                rec.event("idle_gap", seconds=round(sec, 1))
            return
        dist, _p = self._nearest_box(char)
        busy = falling or (dist is not None and dist <= IDLE_NEAR_PX)
        if self._idle_open is None and busy and now - ref > IDLE_GAP_SEC:
            self._idle_open = ref

    def _class_check(self, rect):
        """rc13.11.15: the rc13.1 guess "row 1 has MP + the crown = a wizard" is gone (a prince may lead, a wizard need not).
        rc13.5: the class icon on our row (crown = prince, wing = elf, flask = wizard) differs from the class set
        (034542: crown icon, class knight) -> state["class_suspect"] (red line on the Main tab), event wrong_class."""
        now = time.monotonic()
        if now - self._class_t < CLASS_CHECK_SEC:
            return
        self._class_t = now
        frame = self.ctx.grabber.grab_bgr(rect)
        seen = own_class(frame)
        if seen and not icon_fits(seen, self.account.character_class) and not self.ctx.state.get("class_suspect"):
            self.ctx.state["class_suspect"] = seen
            self.ctx.log(f"WARNING: the party panel shows the {seen} icon on our row but class = "
                         f"{self.account.character_class} - check the class")
            if self.ctx.recorder:
                self.ctx.recorder.event("wrong_class", cls=self.account.character_class, seen=seen)
            if seen == "wizard":
                self.ctx.state["wizard_suspect"] = True
            return

    def _tank_pull(self, rect, char, now=None):
        """rc13.11.31: _tank_walk + event pull_blocked {why, s} (why it did not walk: every reason, at most one event per
        reason every PULL_BLOCKED_LOG_SEC with the seconds it held; summary pull_trips.blocked)."""
        self._pull_why = None
        walked = AccountSession._tank_walk(self, rect, char, now)  # test doubles bind _tank_pull alone
        why, now = (None if walked else self._pull_why), time.monotonic()
        last = getattr(self, "_pull_why_t", None)
        acc = self.__dict__.setdefault("_pull_blocked", {})
        if why:
            acc[why] = acc.get(why, 0.0) + (min(2.0, now - last[1]) if last is not None and last[0] == why else 0.0)
        self._pull_why_t = (why, now) if why else None
        rec = self.ctx.recorder
        logged = self.__dict__.setdefault("_pull_blocked_t", {})
        for w, sec in list(acc.items()):
            if now - logged.get(w, -1e9) >= PULL_BLOCKED_LOG_SEC and (sec > 0 or w == why):
                logged[w] = now
                acc[w] = 0.0
                if rec is not None:
                    rec.event("pull_blocked", why=w, s=round(sec, 1))
        return walked

    def _tank_walk(self, rect, char, now=None):
        """rc13.11.20 / rc13.11.26: the melee pull (features/pull_trip.py) of a sword fighter by the leader. Boxes on
        screen first: one within scan.pull_zone_px of the leader = the beat fights it (False here); only
        farther ones = a TARGETED trip at the nearest (one hit, back to the guard spot, the fight by the leader). The
        screen clean scan.pull_wait_sec, on the guard spot and the group healed (_pull_hold) = a free trip.
        -> True when it walked."""
        tg, scan = self.targeting, self.account.scan
        now = time.monotonic() if now is None else now
        if not (scan.melee_pull and hasattr(tg, "tank") and tg.tank()) or _storm_locked(self, "tank_pull", now):
            return False  # not a pull sword: no pull_blocked (self._pull_why None)
        lead = getattr(tg, "leader", None)
        feet = tg.leader_body() if lead is not None else None
        clean = getattr(self, "_pull_clean_t", None)
        if feet is None or getattr(lead, "moving", False) or getattr(lead, "mode", "stand") == "follow" or clean is None:
            self._pull_clean_t = now  # no crown on screen / the leader walks: nothing to guard, the clock starts over
            self._pull_why = ("no_crown" if feet is None else "leader_moving" if getattr(lead, "moving", False)
                              else "follow" if getattr(lead, "mode", "stand") == "follow" else "start")
            return False
        if lead.protect(rect.w):  # rc13.11.29 C: a monster in the zone / the leader hit = guard, no trip
            self._pull_clean_t = now
            self._pull_why = "guard"
            return False
        if now < getattr(self, "_pull_pause_until", 0.0):
            self.ctx.state["idle_why"] = "pull_paused"
            self._pull_why = "paused"
            return False  # rc13.11.30: pull_empty_stop empty trips in a row - fight in the zone only for a while
        k = rect.w / 1280.0
        zone = lead.zone_px(rect.w)
        gap = scan.pull_min_gap_px * k

        def reach(p):  # rc13.11.30: inside the leader's view frame and clearly past the zone (not just out of it)
            d = lead.guard_dist(p, rect.w)
            # rc13.11.32 (005742 t 56.1: a target at y 50 went "edge" after 0.4 s): the box centre, as Trip tests it
            return d is not None and d > zone + gap and pull_trip.in_lead_view(p, feet, rect.w, scan.pull_view_pct)
        sk = getattr(tg, "skip_why", None)  # rc13.11.31: the boxes targeting would really take (members' bodies out)

        def here(p):  # fought where it stands (targeting.out_of_range's own rule)
            return lead.in_guard(p, rect.w) and (not callable(sk) or sk(p, char) is None)  # rc13.11.32: no crown_kept
        skip = [(q, u) for q, u in getattr(self, "_lure_skip", []) if u > now]  # lured, never came (passive)
        self._lure_skip = skip
        boxes = [p for p in self.ctx.state.get("mobs_seen") or ()  # banned / village (name ban) / a member / us /
                 if not tg.is_banned(p) and tg.on_player(p) is None and not in_self(p, char)  # past the crown's
                 and (not callable(sk) or sk(p, char, zone=False) is None)
                 and (here(p) or (reach(p) and not any(math.hypot(p[0] - q[0], p[1] - q[1]) <= LURE_SKIP_PX * k
                                                       for q, _u in skip)))]  # screen / lured for nothing: none
        hp = getattr(self.health, "last_hp", None)
        target = None
        if boxes:
            self._pull_clean_t = now
            if any(here(p) for p in boxes):
                self._pull_why = "zone_fight"
                return False  # C1: in the guard zone - the beat fights it to death, the follow rule brings us back
            if hp is not None and hp < scan.pull_abort_hp:
                self._pull_why = "low_hp"
                return False
            if now - self.ctx.state.get("pull_home_t", -1e9) < leader_mod.PULL_QUIET_SEC:
                self._pull_why = "quiet"
                return False  # a trip just came home: what it hit is on its way here - no new trip at it
            target = min(boxes, key=lambda p: math.hypot(p[0] - char[0], p[1] - char[1]))
            if hasattr(lead, "approaching") and (not lead.watched(target, rect.w) or lead.approaching(target, rect.w)):
                # rc13.11.30 F2: watched INTERCEPT_READS reads first - one coming at the leader by itself is met at the
                # zone's edge (session._intercept), never lured
                self._pull_why = "not_watched" if not lead.watched(target, rect.w) else "approaching"
                return False
        else:
            if now - clean < scan.pull_wait_sec:
                self._pull_why = "no_target"  # the screen has no box to lure, waiting pull_wait_sec for a free trip
                return False
            d = lead.px(rect.w)
            # rc13.11.33: closer to the leader than the stop distance is home too - leader._pull_hold never steps OUT of
            # the ring while boxes are on screen, so 40 px inside it was no home and no follow: no trip for the rest of
            # the hunt (e2e s); too far still waits for the follow
            tol = max(pull_trip.HOME_TOL_PX, getattr(scan, "follow_hyst_px", 0)) * k
            if d is None or d - lead.stop_px(rect.w) > tol + 1e-6:
                self._pull_why = "not_home"
                return False  # rule 3: a free trip starts from the guard spot (the follow rule walks us there)
            why = self._pull_hold(rect, hp, now)
            if why:
                self._pull_why = "low_hp" if why.get("why") == "self_hp" else "party_hp"
                return False
        if not self._pull_turn(rect, char, lead, now):
            self._pull_why = "role"
            return False
        if target is not None and AccountSession._pull_type_skip(self, rect, target, now):  # rc13.11.33 (11): a kind that does not
            self._pull_why = "type_skip"  # follow is left alone (it comes by itself or is fought in the zone)
            return False
        ctx, rec = self.ctx, self.ctx.recorder

        def event(kind, **data):
            ctx.log(f"{kind} {data}")
            if rec is not None:
                rec.event(kind, **data)
                rec.count(kind)

        planner = self._pull_planner_for(rect)
        if target is not None:
            dx, dy = target[0] - char[0], target[1] - char[1]
            idx = pull_trip.nearest_dir(dx, dy) if math.hypot(dx, dy) >= 1 else 0
            event("pull_screen_far", point=[round(target[0]), round(target[1])],
                  leader_px=round(lead.guard_dist(target, rect.w) or 0), zone_px=round(zone))
        else:
            event("pull_wait", clean_s=round(now - clean, 1))
            d = math.hypot(feet[0] - char[0], feet[1] - char[1])
            idx = planner.choose(self._pull_scores(rect, char), to_leader=((feet[0] - char[0]) / d, (feet[1] - char[1]) / d)
                                 if d > 1 else None, steps=scan.pull_steps, client_w=rect.w)
        trip = pull_trip.Trip(self._pull_env(event), scan.pull_r_px, scan.pull_steps, scan.pull_mobs,
                              scan.pull_far_sec, scan.pull_abort_hp, scan.lure_max_sec, guard_px=zone / k,
                              target=target, burst_pct=scan.pull_burst_pct, leash_px=scan.pull_leash_px,
                              lure=True, view_pct=scan.pull_view_pct, follow_wait_sec=scan.pull_follow_wait_sec,
                              cluster_px=scan.pull_cluster_px, wall_penalty=scan.walk_wall_penalty,
                              reaim_sec=scan.walk_reaim_sec, leader_abort_steps=scan.pull_abort_leader_steps,
                              abort_zone=scan.pull_abort_on_zone_mob, abort_leader_hp=scan.pull_abort_leader_hp,
                              follow_tol_px=scan.follow_track_px, aggro_px=scan.lure_aggro_px,
                              show_sec=scan.lure_show_sec, odo=getattr(self, "_odo", None),
                              target_name=getattr(self, "_lure_mob", None) if target is not None else None)
        self.ctx.state["pull_trip"] = True  # targeting.out_of_range: no hitting_us exception out there
        self.ctx.state["pull_trip_obj"] = trip  # recorder.draw_zone: the target / followers
        self.ctx.state["detect_boost_until"] = time.monotonic() + 3600.0  # detector at detect_fps_max on the way
        try:
            out = trip.run(idx)
        finally:
            self.ctx.state["pull_trip"] = False
            self.ctx.state.pop("pull_trip_obj", None)
            self.ctx.state["detect_boost_until"] = time.monotonic() + 2.0
        self._pull_empty = 0 if out["following_out"] else getattr(self, "_pull_empty", 0) + 1
        if self._pull_empty >= scan.pull_empty_stop:  # rc13.11.30 safety net: the ground is empty or nothing aggroes
            pause = AccountSession._pull_pause_sec(self)
            self._pull_pause_until = time.monotonic() + pause
            event("pull_paused", empty=self._pull_empty, seconds=pause)
            self._pull_empty = 0
        if trip.clamped:  # rc13.11.21: the Hunt tab says S was cut by the screen
            self.ctx.state["pull_clamped"] = list(trip.clamped)
        if target is None:  # C4: what this way gave (monsters met, stuck) - remembered per map / minimap cell
            planner.result(idx, out["following_out"] >= scan.pull_mobs and not out["stuck"],
                           mobs=out["following_out"], stuck=out["stuck"])
            self._pull_mem_save()
        event("pull_trip", screen_clear_s=None if target is not None else round(now - clean, 1),
              dir_scores=[[round(m, 2), round(s_, 2)] for m, s_ in planner.mem], mob=getattr(trip, "target_name", None), **out)
        AccountSession._pull_mob_note(self, getattr(trip, "target_name", None), out)
        if out.get("home") is not None:  # (11): the verdict comes pull_success_sec / PULL_KILLS_SEC after the arrival
            # the followers walk in WITH us: the monsters already in the zone from the trip's way at home count as entered
            u = pull_trip.unit(idx)
            self.__dict__.setdefault("_pull_evals", []).append(
                {"t": time.monotonic(), "dir": u, "out": out, "mob": getattr(trip, "target_name", None),
                 "home_in": 0})
            getattr(getattr(trip, "env", None), "boxes", lambda: None)()  # a fresh detection: its raw boxes (mobs_seen) - a follower next to us is no "self" here
            AccountSession._pull_eval_tick(self)
        self.combat._end_attack("pull")
        self.ctx.state["pull_home_t"] = time.monotonic()  # leader._pull_hold: no step out while the pack comes
        if target is not None:  # rc13.11.27: if it does not follow (a passive monster), leave its spot alone a while
            self._lure_skip.append((target, time.monotonic() + LURE_SKIP_SEC))
        self._pull_clean_t = time.monotonic()  # fight what came, then T s clean again
        return True

    def _pull_pause_sec(self):
        """rc13.11.33 E4: scan.pull_pause_sec x the multiplier (doubled each time 10 trips in a row did not work, at
        most PULL_PAUSE_MAX_SEC)."""
        return min(PULL_PAUSE_MAX_SEC, self.account.scan.pull_pause_sec * getattr(self, "_pull_pause_x", 1))

    def _lure_name(self, rect, p):
        """rc13.11.33 (11): the lure target's name - one hover (no click: a lure never attacks), read over it."""
        tg = self.targeting
        reader = getattr(tg, "name_reader", None)
        if reader is None or not getattr(reader, "available", False):
            return None
        plate = None
        try:
            self.ctx.input.move(*rect.to_screen(*p))
            # rc13.11.34 (5) (rc131133: every pull_result mob null, pull_mobs.json empty - the game PC's hover_settle is
            # 0.01 s, the name plate is not drawn yet): one more read LURE_NAME_RETRY_SEC later
            for wait in (self.account.scan.hover_settle, LURE_NAME_RETRY_SEC):
                time.sleep(wait)
                plate = reader.read_near(self.ctx.grabber.grab_bgr(rect), (int(p[0]), int(p[1])))
                if plate:
                    break
        except Exception:  # noqa: BLE001 - a name is a nice-to-have
            plate = None
        rec = self.ctx.recorder
        if rec is not None:
            rec.event("lure_name", mob=plate["name"] if plate else None, point=[int(p[0]), int(p[1])])
        return plate["name"] if plate else None

    def _mob_stats(self):
        """{hunt map: {monster name: [lures, followed]}} from PULL_MOBS_FILE next to the config (loaded once)."""
        st = getattr(self, "_mob_stat", None)
        if st is None:
            try:
                with open(app_paths.data_path(PULL_MOBS_FILE), encoding="utf-8") as f:
                    st = {m: {k: [int(a), int(b)] for k, (a, b) in v.items()} for m, v in json.load(f).items()}
            except (OSError, ValueError, TypeError, AttributeError):
                st = {}
            self._mob_stat = st
        return st.setdefault(self.account.hunt_map, {})

    def _pull_type_skip(self, rect, target, now):
        """rc13.11.33 (11): read the target's name; a kind lured >= PULL_TYPE_MIN_N times that followed under
        scan.pull_follow_min_pct % = not lured (its spot skipped LURE_SKIP_SEC), event pull_type_skip {mob, pct, n}."""
        self._lure_mob = name = AccountSession._lure_name(self, rect, target)
        n, ok = AccountSession._mob_stats(self).get(name, (0, 0)) if name else (0, 0)
        pct = 100.0 * ok / n if n else None
        if n < PULL_TYPE_MIN_N or pct >= self.account.scan.pull_follow_min_pct:
            return False
        self._lure_skip = getattr(self, "_lure_skip", []) + [(target, now + LURE_SKIP_SEC)]
        rec = self.ctx.recorder
        if rec is not None:
            rec.event("pull_type_skip", mob=name, pct=round(pct), n=n)
            rec.count("pull_type_skip")
        return True

    def _pull_mob_note(self, name, out):
        """rc13.11.33 (11): one lure of ``name`` - followed when a monster followed out / home or it came at us."""
        if not name:
            return
        st = AccountSession._mob_stats(self)
        a, b = st.get(name, (0, 0))
        st[name] = [a + 1, b + int(bool(out.get("followers_out") or out.get("followers_home") or out.get("aggro")))]
        try:
            path = app_paths.data_path(PULL_MOBS_FILE)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self._mob_stat, f, ensure_ascii=False)
            os.replace(path + ".tmp", path)
        except OSError as exc:
            self.ctx.log(f"{PULL_MOBS_FILE} save failed: {exc!r}")

    def _zone_from(self, rect, lead, u, boxes=None):
        """rc13.11.33 (11): boxes (default: the newest detection) inside the leader's zone within PULL_SIDE_DEG of ``u``
        - the trip's direction from us, seen from the leader: the followers walk in at our side of it."""
        c = lead.zone_center(rect.w) if hasattr(lead, "zone_center") else None
        if c is None:
            return 0
        cos, n = math.cos(math.radians(PULL_SIDE_DEG)), 0
        for p in (boxes if boxes is not None else getattr(self.targeting, "last_monsters", None) or ()):
            dx, dy = p[0] - c[0], p[1] - c[1]
            d = math.hypot(dx, dy)
            n += d >= 1 and lead.in_guard(p, rect.w) and (dx * u[0] + dy * u[1]) / d >= cos
        return n

    def _pull_eval_tick(self, now=None):
        """rc13.11.33 (11): PULL_KILLS_SEC after a trip came home - entered_zone (zone entries from the trip's way +-
        PULL_SIDE_DEG within scan.pull_success_sec), kills_10s, success (an entry + a kill in the zone from that way)
        -> event pull_result; E4: 10 results in a row without a success = the pull pause doubled + orange line."""
        evals = getattr(self, "_pull_evals", None)
        if not evals:
            return
        now = time.monotonic() if now is None else now
        scan, rec, lead = self.account.scan, self.ctx.recorder, getattr(self.targeting, "leader", None)
        cos = math.cos(math.radians(PULL_SIDE_DEG))
        kills = getattr(self, "_zone_kills", [])
        rect = self.ctx.rect() if hasattr(self.ctx, "rect") else None
        for ev in evals:  # the followers walk in with us or a moment later: the most seen in the zone from that way
            if rect is not None and now - ev["t"] <= scan.pull_success_sec:
                ev["home_in"] = max(ev.get("home_in", 0), AccountSession._zone_from(
                    self, rect, lead, ev["dir"], self.ctx.state.get("mobs_seen")))
        for ev in [e for e in evals if now - e["t"] >= max(PULL_KILLS_SEC, scan.pull_success_sec)]:
            evals.remove(ev)
            t0, (ux, uy), out = ev["t"], ev["dir"], ev["out"]
            ent = [d for t, d in getattr(lead, "entries", ()) if t0 <= t <= t0 + scan.pull_success_sec
                   and d[0] * ux + d[1] * uy >= cos] + [(ux, uy)] * ev.get("home_in", 0)
            k10 = [(t, d, near) for t, d, near in kills if t0 <= t <= t0 + PULL_KILLS_SEC]
            way = [k for k in k10 if k[2] and k[1] is not None and k[1][0] * ux + k[1][1] * uy >= cos]
            # a monster killed in the zone from the trip's way came in too (the ones that walk in during a fight are
            # not sampled: the beat does not run while we fight)
            ent = ent if len(ent) >= len(way) else ent + [(ux, uy)] * (len(way) - len(ent))
            ok = bool(ent) and bool(way)
            self._pull_results = (getattr(self, "_pull_results", []) + [ok])[-PULL_RESULT_N:]
            if rec is not None:
                rec.event("pull_result", followers_out=out.get("followers_out"), followers_home=out.get("followers_home"),
                          entered_zone=len(ent), kills_10s=len(k10), s=out.get("s"), success=ok, mob=ev.get("mob"),
                          aggro=out.get("aggro"))
            if ok:
                self._pull_pause_x = 1
                self.ctx.state.pop("pull_ineffective", None)
            elif len(self._pull_results) >= PULL_RESULT_N and not any(self._pull_results):
                self._pull_results = []
                self._pull_pause_x = min(PULL_PAUSE_MAX_SEC / max(1.0, scan.pull_pause_sec),
                                         2 * getattr(self, "_pull_pause_x", 1))
                pause = AccountSession._pull_pause_sec(self)
                self._pull_pause_until = now + pause
                self.ctx.state["pull_ineffective"] = round(pause)
                if rec is not None:
                    rec.event("pull_ineffective", pause_s=round(pause), x=self._pull_pause_x)

    def _pull_kill_note(self, rect):
        """rc13.11.26 C1: where a pull sword's kills die - event pull_kill {near (within the guard zone), px from the
        leader, after_trip} for the summary's fights_near_leader_pct / screen_kills_before_pull."""
        tg, scan, rec = self.targeting, self.account.scan, self.ctx.recorder
        if (rec is None or not scan.melee_pull or not (hasattr(tg, "tank") and tg.tank())
                or self.combat.last_outcome not in combat.KILL_OUTCOMES):
            return
        lead, feet, anchor = getattr(tg, "leader", None), tg.leader_body(), self.combat.last_anchor
        if lead is None or feet is None or anchor is None:
            return
        px = lead.guard_dist(anchor, rect.w)
        if px is None:
            return
        near = lead.in_guard(anchor, rect.w)
        rec.event("pull_kill", near=near, px=round(px),
                  after_trip=time.monotonic() - self.ctx.state.get("pull_home_t", -1e9) < PULL_KILL_AFTER_SEC)
        c, now = lead.zone_center(rect.w), time.monotonic()  # rc13.11.33 (11): the trip verdicts read these
        n = math.hypot(anchor[0] - c[0], anchor[1] - c[1]) if c is not None else 0.0
        d = ((anchor[0] - c[0]) / n, (anchor[1] - c[1]) / n) if n >= 1 else None
        self._zone_kills = [k for k in getattr(self, "_zone_kills", []) if now - k[0] <= 120.0] + [(now, d, near)]

    def _pull_hold(self, rect, hp, now):
        """rc13.11.26 C3: why the group is not ready for a trip (our HP < pull_min_hp, a member not grey under
        pull_party_hp, a member poisoned), or None; event pull_hold every PULL_HOLD_LOG_SEC, count pull_hold_s."""
        scan, rec = self.account.scan, self.ctx.recorder
        why = None
        if hp is not None and hp < scan.pull_min_hp:
            why = {"why": "self_hp", "hp": hp}
        else:
            try:
                rows = read_panel(self.ctx.grabber.grab_bgr(rect))
            except Exception:
                rows = []
            for r in rows[1:]:
                if r.get("grey"):
                    continue
                if r.get("status") == "poison":
                    why = {"why": "poison", "row": r.get("row")}
                    break
                if r.get("hp") is not None and r["hp"] < scan.pull_party_hp:
                    why = {"why": "party_hp", "row": r.get("row"), "hp": r["hp"]}
                    break
        last = getattr(self, "_pull_hold_t", None)
        if why is None:
            self._pull_hold_t = None
            return None
        if rec is not None and last is not None:
            rec.count("pull_hold_s", min(2.0, now - last[0]))
        if last is None or now - last[1] >= PULL_HOLD_LOG_SEC:
            self.ctx.log(f"pull_hold {why}")
            if rec is not None:
                rec.event("pull_hold", **why)
            self._pull_hold_t = (now, now)
        else:
            self._pull_hold_t = (now, last[1])
        return why

    def _pull_turn(self, rect, char, lead, now):
        """rc13.11.30 (11): scan.pull_role - "guard" never pulls, "always" pulls, "rotate" pulls only while the other
        melee guards the zone. rc13.11.32 (005742: 4 elves + 2 wizards + 1 knight in the zone counted as guards): only
        the other MELEE member may count, and it must be known for sure on screen - members show no name over their
        heads (HP bars only), so no screen body is matched to a panel row: rotate with another melee = "always" +
        event pull_role_fallback (once per PULL_ROLE_LOG_SEC). The monsters in the zone are fought whatever the role
        (_tank_walk returns before this). shortcut: no on-screen identity of the other melee, upgrade if names show."""
        scan, rec = self.account.scan, self.ctx.recorder
        role = getattr(scan, "pull_role", "always")
        if role == "guard":
            return False
        if role != "rotate":
            return True
        frame = self.ctx.grabber.grab_bgr(rect)
        rows = [r for r in read_panel(frame)[1:] if not r.get("grey")]
        melee = sum(1 for r in rows if party_bars.row_class(frame, r["row"]) in party_bars.MELEE_ICONS)
        if melee and rec is not None and now - getattr(self, "_role_fb_t", -1e9) >= PULL_ROLE_LOG_SEC:
            self._role_fb_t = now
            rec.event("pull_role_fallback", melee=melee, why="no_screen_identity")
            rec.count("pull_role_fallback")
        return True

    def _intercept(self, rect, char, now=None):
        """rc13.11.30 F2 (sword, melee pull, idle - never off a living lock): a monster outside the zone coming at the
        leader (LeaderHome.coming) is met at the zone's edge: a walk click to the meeting spot every
        INTERCEPT_CLICK_SEC; the beat fights it once it is in the zone. Also keeps the F3 side memory in pull_dirs.json.
        -> True when it clicked."""
        tg = self.targeting
        zl = getattr(tg, "zone_lead", None)
        lead = zl() if callable(zl) else None
        if lead is None or not hasattr(lead, "coming"):
            return False
        now = time.monotonic() if now is None else now
        self._side_mem_sync(lead, now)
        lead.protect(rect.w)  # the newest detection into its tracks
        got = lead.coming(rect.w)
        k = rect.w / 1280.0
        if (got is None or math.hypot(got[1][0] - char[0], got[1][1] - char[1]) <= INTERCEPT_STOP_PX * k
                or now - getattr(self, "_icpt_t", -1e9) < INTERCEPT_CLICK_SEC):
            return False
        p, spot, eta = got
        first = now - getattr(self, "_icpt_t", -1e9) >= INTERCEPT_NEW_SEC
        self._icpt_t = now
        self.ctx.input.click_at(*rect.to_screen(*spot))
        self.ctx.note_walk(char, spot, rect, reason="intercept")
        rec = self.ctx.recorder
        if rec:
            if first:
                rec.count("intercepts")
            rec.event("intercept", first=first, eta=round(eta, 2), mob_px=round(lead.guard_dist(p, rect.w) or 0),
                      spot_px=round(math.hypot(spot[0] - char[0], spot[1] - char[1])))
        return True

    def _side_mem_sync(self, lead, now):
        """rc13.11.30 F3: the guard side memory per hunt map, kept with the pull directions (key "guard|<map>")."""
        self._pull_planner_for(self.ctx.rect())  # loads self._pull_mems once
        key = f"guard|{self.account.hunt_map}"
        if getattr(self, "_side_key", None) != key:
            self._side_key = key
            saved = self._pull_mems.get(key)
            lead.side_mem = [float(a) for a, _b in saved] if saved else [0.0] * 8
            self._side_saved, self._side_save_t = list(lead.side_mem), now
        elif lead.side_mem != getattr(self, "_side_saved", None) and now - self._side_save_t >= SIDE_SAVE_SEC:
            self._pull_mems[key] = [[round(v, 3), 0.0] for v in lead.side_mem]
            self._side_saved, self._side_save_t = list(lead.side_mem), now
            self._pull_mem_save()

    def _pull_mem_key(self, rect):
        pos = getattr(getattr(self.targeting, "odo", None), "pos", None)
        cell = "-" if pos is None else f"{int(pos[0] // PULL_CELL_PX)},{int(pos[1] // PULL_CELL_PX)}"
        return f"{self.account.hunt_map}|{cell}"

    def _pull_planner_for(self, rect):
        """rc13.11.26 C4: one Planner, its direction memory swapped per (hunt map, minimap cell), loaded from
        pull_trip.DIRS_FILE once."""
        planner = getattr(self, "_pull_planner", None) or pull_trip.Planner()
        self._pull_planner = planner
        mems = getattr(self, "_pull_mems", None)
        if mems is None:
            try:
                with open(app_paths.data_path(pull_trip.DIRS_FILE), encoding="utf-8") as f:
                    mems = {k: [[float(a), float(b)] for a, b in v] for k, v in json.load(f).items() if len(v) == 8}
            except (OSError, ValueError, TypeError):
                mems = {}
            self._pull_mems = mems
        planner.mem = mems.setdefault(self._pull_mem_key(rect), [[0.0, 0.0] for _ in range(8)])
        return planner

    def _pull_mem_save(self):
        try:
            path = app_paths.data_path(pull_trip.DIRS_FILE)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self._pull_mems, f)
            os.replace(path + ".tmp", path)
        except (OSError, AttributeError) as exc:
            self.ctx.log(f"pull_dirs save failed: {exc!r}")

    def _step_hunt(self, rect, char, now=None):
        """rc13.11.25 "săn theo bước" (bow and sword, scan.step_hunt): standing on the leader's ring with NO monster on
        the whole screen for STEP_HUNT_WAIT_SEC -> pull_trip.Trip(step=True): scan.step_hunt_steps out (all of it, no
        fight, clicks kept off boxes), back to the ring around the crown, then the beat fights what came.
        -> True when it walked."""
        tg, scan = self.targeting, self.account.scan
        now = time.monotonic() if now is None else now
        if not scan.step_hunt or self.account.weapon_kind() not in ("bow", "sword") or _storm_locked(self, "step", now):
            return False
        lead = getattr(tg, "leader", None)
        feet = tg.leader_body() if lead is not None else None
        clean = getattr(self, "_step_clean_t", None)
        if (feet is None or getattr(lead, "moving", False) or getattr(lead, "mode", "stand") == "follow"
                or clean is None or self.ctx.state.get("mobs_seen")):
            self._step_clean_t = now  # a monster on screen / no crown / the leader walks: the clock starts over
            return False
        hp = getattr(self.health, "last_hp", None)
        if now - clean < STEP_HUNT_WAIT_SEC or (hp is not None and hp < scan.pull_abort_hp):
            return False
        ctx, rec = self.ctx, self.ctx.recorder

        def event(kind, **data):
            ctx.log(f"{kind} {data}")
            if rec is not None:
                rec.event(kind, **data)
                rec.count(kind)

        event("step_wait", clean_s=round(now - clean, 1), steps=scan.step_hunt_steps)
        d = math.hypot(feet[0] - char[0], feet[1] - char[1])
        planner = getattr(self, "_step_planner", None) or pull_trip.Planner()
        self._step_planner = planner
        idx = planner.choose(self._pull_scores(rect, char), to_leader=((feet[0] - char[0]) / d, (feet[1] - char[1]) / d)
                             if d > 1 else None, steps=scan.step_hunt_steps, client_w=rect.w)
        trip = pull_trip.Trip(self._pull_env(event, reason="step_hunt"), scan.leader_stop_px, scan.step_hunt_steps,
                              99, 0.0, scan.pull_abort_hp, scan.lure_max_sec, step=True,
                              leash_px=scan.pull_leash_px, leader_abort_steps=scan.pull_abort_leader_steps)
        out = trip.run(idx)
        planner.result(idx, out["why"] == "walked" and not out["stuck"])
        event("step_trip", **out)
        self._step_clean_t = time.monotonic()
        return True

    def _pull_scores(self, rect, char):
        """rc13.11.20: {direction: (score, clear)} from the exploration scores (minimap), {} without the minimap."""
        tg, ex = self.targeting, self.exploration
        mm = getattr(tg, "minimap", None)
        if mm is None or getattr(getattr(tg, "odo", None), "pos", None) is None:
            return {}

        def clear(i):
            return mm.clear_to(char, walk_point(char[0], char[1], rect.w, rect.h, i, exploration.WALK_PX))
        ranked = exploration.score_directions(tg.odo.pos, tg.clock(), ex._heat, ex._visited, mm.inner_vector(), clear,
                                              ex._start, exploration.WALK_PX / mm.scale,
                                              tg.range_mm() or exploration.MAX_RADIUS_MM)
        return {idx: (score, parts["clear"]) for score, idx, parts in ranked}

    def _pull_env(self, event, reason="pull_trip"):
        """rc13.11.20: what pull_trip.Trip reads and does, on the live game."""
        ctx, tg = self.ctx, self.targeting
        lead = tg.leader
        last = {"frame": None}

        def fresh():
            r = ctx.rect()
            return r, ctx.char_pos(r)

        def boxes():
            r, c = fresh()
            pts = list(tg._detect(r, c, 4000, wait=0.2)[1])  # also reads the crown / follow_counts
            sk = getattr(tg, "skip_why", None)  # rc13.11.31: members' bodies / banned spots are no monsters out there
            return [p for p in pts if sk(p, c, zone=False) is None] if callable(sk) else pts

        def leader():
            r, c = fresh()
            tg.see_home(ctx.grabber.grab_bgr(r), c)
            feet = lead.body(r.w)
            vec = lead.vec
            n = math.hypot(*vec) if vec is not None else 0.0
            return feet, lead.steps(), ((vec[0] / n, vec[1] / n) if n else None)

        def home():
            # rc13.11.26: (crown point, px to it, px off leader_stop_px, the guard spot) - LeaderHome.guard_point,
            # the follow rule's own spot
            r, c = fresh()
            tg.see_home(ctx.grabber.grab_bgr(r), c)
            d = lead.px(r.w)
            if d is None:
                return None, None, None, None
            k = minimap.SCALE * r.w / minimap.BASE_W
            return ((c[0] + lead.vec[0] * k, c[1] + lead.vec[1] * k), d, d - lead.stop_px(r.w),
                    lead.guard_point(c, r.w))

        def walked():
            # steps the ground moved since the last call, isometric like pull_trip (hypot(dx, 2 dy) / 20 px at
            # 1280); the minimap when the ground does not match (a loading screen, a crowd)
            r = ctx.rect()
            frame, prev = ctx.grabber.grab_bgr(r), last["frame"]
            last["frame"] = frame
            shift = drift.screen_shift(prev, frame)
            if shift is not None:  # the ground moves the other way: we moved -shift
                return drift.iso_steps(shift[0], shift[1], r.w), (-shift[0], -shift[1])
            mm = minimap.walked_steps(prev, frame, self.account.scan.step_mm or None) if prev is not None else None
            return None if mm is None else (mm, None)

        def following():
            counts = ctx.state.get("follow_counts") or ()
            return min(counts) if len(counts) >= 2 else 0

        def drag(p):
            self.combat._dragged = None
            return self.combat._drag_to_chat(*ctx.rect().to_screen(*p), why="pull")

        def click(p):
            r, c = fresh()
            ctx.input.click_at(*r.to_screen(*p))
            ctx.note_walk(c, p, r, reason=reason)

        def running():
            poll_escape(ctx)
            return ctx.running

        return types.SimpleNamespace(
            clock=time.monotonic, sleep=ctx.sleep, running=running, view=lambda: (fresh()[0].w, fresh()[0].h),
            char=lambda: fresh()[1], boxes=boxes, leader=leader, home=home, leader_moving=lambda: bool(lead.moving),
            hp=lambda: ctx.read_hp(ctx.rect()), following=following, walked=walked, drag=drag, click=click,
            event=event, in_zone=lambda p: lead.in_guard(p, ctx.rect().w),  # rc13.11.29: THE zone test
            banned=lambda p: tg.is_banned(p),  # rc13.11.30: no lure at a spot already banned (wall / no way)
            # rc13.11.33 (10) / D: the leader's party bar %, its minimap walk (None without the minimap odometry)
            leader_hp=lambda: getattr(lead, "hp_now", None),
            leader_minimap=lambda: None if getattr(lead, "world", None) is None else bool(lead.moving),
            blocked=lambda p: tg.route(p)[0] == "blocked")  # ... a fence on the minimap costs scan.walk_wall_penalty

    def _reach_step(self, rect, char, last_target, now=None):
        """rc13.7: see REACH_STEP_IDLE. -> True when it stepped."""
        now = time.monotonic() if now is None else now
        tg, scan = self.targeting, self.account.scan
        far = list(getattr(tg, "last_out_points", None) or ())
        if (not self.attacks() or not far or not scan.move_range or self.account.weapon_kind() == "bow"  # rc13.11.15
                or standing(tg)  # rc13.11.23: no step toward a monster while standing by the leader
                or now - last_target < REACH_STEP_IDLE
                or _storm_locked(self, "reach_step", now)
                or now - getattr(self, "_step_t", -1e9) < REACH_STEP_IDLE):
            return False
        lead = getattr(tg, "leader", None)
        lead_steps = lead.steps() if lead is not None and lead.active() and lead.vec is not None else None
        if lead_steps is None or lead_steps + REACH_STEP_STEPS > scan.move_range + REACH_STEP_LEASH:
            return False
        p = min(far, key=lambda q: iso_dist(q, char))
        d = math.hypot(p[0] - char[0], p[1] - char[1]) or 1.0
        reach = tg.reach_in_use(rect)
        if hasattr(tg, "reach_v"):
            reach = reach_toward(p, char, reach, tg.reach_v(reach))
        if iso_dist(p, char) > reach + REACH_STEP_SLACK_PX:
            return False  # rc13.8: not nearly in reach - walking there leaves the leader and pulls more monsters
        px = min(REACH_STEP_STEPS * tg.step_px(rect), d)
        point = (round(char[0] + (p[0] - char[0]) * px / d), round(char[1] + (p[1] - char[1]) * px / d))
        self.ctx.input.click_at(*rect.to_screen(*point))
        self.ctx.note_walk(char, point, rect, reason="attack_walk")
        self._step_t = now
        if self.ctx.recorder:
            self.ctx.recorder.event("reach_step", from_dist=round(d), to_dist=round(d - px),
                                    leader_dist=round(lead_steps, 1))
        return True

    def _idle_reason(self, now=None):
        """rc13.5: waiting (no target this beat) while the newest scan had boxes -> every IDLE_REASON_SEC an event
        idle_reason with why each box was not taken (034542: 13 waits >= 8 s with 1.7-6.2 boxes a frame)."""
        reasons = list(getattr(self.targeting, "last_reasons", None) or ())
        kept = list(getattr(self.targeting, "last_monsters", None) or ())
        if not reasons and not kept:
            return
        now = time.monotonic() if now is None else now
        if now - getattr(self, "_reason_t", -1e9) < IDLE_REASON_SEC:
            return
        self._reason_t = now
        rec = self.ctx.recorder
        if rec:
            why = {}
            subs = list(getattr(self.targeting, "last_reason_subs", None) or ())
            for i, (_px, r) in enumerate(reasons):  # rc13.11.31: out_of_range by its sub reason (zone / crown ...)
                r = subs[i] if len(subs) == len(reasons) else r
                why[r] = why.get(r, 0) + 1
            rec.count("idle_reason")
            zone = getattr(self.targeting, "last_zone", None)  # rc13.11.32: "zone" boxes' feet -> centre, decision time
            extra = {"zone_c": zone[0], "zone_d": sorted(zone[1])} if zone else {}
            rec.event("idle_reason", boxes=len(reasons) + len(kept), kept=len(kept), why=why,
                      nearest=min([px for px, _r in reasons], default=None), limit=self.targeting._limit_name()
                      if hasattr(self.targeting, "_limit_name") else None, **extra)

    def _idle_zone(self, char, now=None):
        """rc13.11.32: summary idle_with_zone_mob_s - no target this beat while a box targeting would fight (no
        member / ban / player / self) stands in the leader's zone. Beat gaps over 2 s count 2 s."""
        now = time.monotonic() if now is None else now
        last, self._idle_zone_t = getattr(self, "_idle_zone_t", None), now
        tg, rec = self.targeting, self.ctx.recorder
        zl = getattr(tg, "zone_lead", None)
        lead = zl() if callable(zl) else None
        sk = getattr(tg, "skip_why", None)
        if rec is None or lead is None or last is None or not callable(sk):
            return
        w = self.ctx.rect().w
        if any(lead.in_guard(p, w) and sk(p, char, zone=False) is None for p in self.ctx.state.get("mobs_seen") or ()):
            rec.count("idle_with_zone_mob_s", min(2.0, now - last))

    def _idle_warn(self, idle, now=None):
        """rc13.11.30 (7): standing with boxes on screen for scan.idle_warn_sec = state["idle_warn"] (red UI line with
        the reason most boxes were skipped for) + event idle_warn once per stretch."""
        now = time.monotonic() if now is None else now
        tg, st = self.targeting, self.ctx.state
        reasons = list(getattr(tg, "last_reasons", None) or ())
        boxes = reasons or list(getattr(tg, "last_monsters", None) or ())
        if not idle or not boxes:
            self._idle_box_t = None
            st.pop("idle_warn", None)
            return
        t0 = getattr(self, "_idle_box_t", None)
        if t0 is None:
            self._idle_box_t = now
            return
        if now - t0 < self.account.scan.idle_warn_sec:
            return
        why = {}
        for _px, r in reasons:
            why[r] = why.get(r, 0) + 1
        top = max(why, key=why.get) if why else None
        if st.get("idle_why") and (top is None or top == "out_of_range"):
            top = st["idle_why"]  # pull_paused / pull_no_guard: the trip side's own reason
        lead = getattr(tg, "leader", None)
        if lead is not None and lead.active() and hasattr(tg, "leader_body") and tg.leader_body() is None:
            top = "no_crown"
        first = "idle_warn" not in st
        st["idle_warn"] = {"s": round(now - t0), "why": top, "boxes": len(boxes)}
        rec = self.ctx.recorder
        if first:
            self.ctx.log(f"idle_warn: {now - t0:.0f} s standing with {len(boxes)} boxes on screen ({top})")
            if rec:
                rec.event("idle_warn", s=round(now - t0, 1), why=top, boxes=len(boxes), reasons=why)
                rec.count("idle_warn")
                # rc13.11.34 C: why we stand - the zone's fightable boxes vs the screen's, the nearest, the leader walking
                rect = self.ctx.rect()
                char = self.ctx.char_pos(rect)
                pts = [p for p in self.ctx.state.get("mobs_seen") or ()]
                rec.event("idle_detail", s=round(now - t0, 1), why=top, boxes_in_zone=len(AccountSession._zone_boxes(self, rect, char)),
                          boxes_on_screen=len(boxes), nearest_dist=round(min(
                              (math.hypot(p[0] - char[0], p[1] - char[1]) for p in pts), default=0)) or None,
                          leader_moving=bool(getattr(lead, "moving", False)) if lead is not None else None)

    def _support_follow(self, rect, char):
        """rc13.11.15: a wizard is not always the leader: nothing to cast -> every SUPPORT_LOOK_SEC read the minimap / the
        crown and walk after the leader (the same rule as everybody, _leader_return). The party panel's crown on our own
        row (LeaderHome.self_leader) = we lead, nobody to follow. -> True when it walked."""
        now = time.monotonic()
        lead = self.targeting.leader
        # following, or a far crown read waiting for its repeats (LeaderHome._pending): read every beat
        busy = getattr(lead, "mode", None) == "follow" or bool(getattr(lead, "_pending", None))
        if not lead.wanted() or (not busy and now - getattr(self, "_look_t", -1e9) < SUPPORT_LOOK_SEC):
            return False
        self._look_t = now
        try:
            self.targeting.see_home(self.ctx.grabber.grab_bgr(rect), char)
        except Exception:
            return False
        return bool(self._leader_return(rect))

    def _leader_return(self, rect):
        """rc13.11.23: a follower STANDS by the leader (no ground click at all) and FOLLOWS only once the leader really
        left (LeaderHome.want_follow: the filtered crown past the move range FOLLOW_AFTER_SEC in a row), straight at
        the crown, stopping at once within scan.leader_stop_px (_follow_walk). The crown lost = stand, once per loss
        (event leader_return lost). -> True when this beat walked."""
        tg, st = self.targeting, self.ctx.state
        lead = getattr(tg, "leader", None)
        if lead is None or not lead.wanted() or self.lure.active:
            return False
        rec = self.ctx.recorder
        if st.get("leader_lost") or not lead.active():
            lead.stand("lost", rect.w)
            if lead.active() and not st.get("leader_return"):
                st["leader_return"] = "lost"
                if rec:
                    rec.count("leader_return")
                    rec.event("leader_return", why="lost", steps=None)
            return self._lost_search(rect, lead)
        self._lost_n = 0
        if st.get("leader_return") == "lost":
            st.pop("leader_return", None)
        now = time.monotonic()
        hold = getattr(self, "_follow_hold", None)
        steps = lead.steps()
        if (now < getattr(self, "_follow_pause", 0.0) or _storm_locked(self, "leader", now)
                or (hold is not None and now < hold[1] and steps is not None and abs(steps - hold[0]) < FOLLOW_MOVED_STEPS)):
            return False  # follow_blocked: stand here until the pause is over / the leader moved
        was = lead.mode
        qa = getattr(tg, "queue_after", None)
        if was != "follow" and isinstance(qa, tuple) and time.time() - qa[1] <= NEXT_HOLD_SEC:
            return False  # rc13.11.33 (9): a fight just ended - quick_next takes the queued next monster first
        if AccountSession._zone_fight(self, rect, lead):
            self._follow_log(rec, None, now)  # rc13.11.30 (6): the zone walks with the leader - fight in it first
            return False
        if not lead.want_follow(rect.w, now):
            self._follow_log(rec, None, now)
            if lead.mode == "stand" and was == "follow":
                self._follow_blocks, self._follow_hold = 0, None  # arrived: a new fence starts from 5 s
                self.ctx.state.pop("follow_blocked_until", None)
            return False
        # rc13.11.25: no "fight first" any more - the user wants 80 px always; a monster in reach waits for the follow
        fw = getattr(self, "_fw", None)
        if fw is None or was != "follow" or fw.get("follow_t") != getattr(lead, "follow_t", None):
            # rc13.11.25: a follow begun inside a fight (combat._leader_far) gets its walk state here too
            self._fw = {"best": abs(lead.px(rect.w) - lead.stop_px(rect.w)), "best_t": now, "click_t": -1e9,
                        "follow_t": getattr(lead, "follow_t", None)}
        self._follow_log(rec, "far", now, steps, lead)
        if self._follow_walk(rect, lead):
            return True
        self.ctx.sleep(FOLLOW_IDLE_SEC)  # rc13.10.1: never decide again without a pause (031912: 126k a run)
        return False

    def _zone_boxes(self, rect, char=None):
        """rc13.11.34 (4): boxes of the newest detection in the leader's zone that targeting would fight."""
        tg = self.targeting
        zl = getattr(tg, "zone_lead", None)
        zone = zl() if callable(zl) else None
        sk = getattr(tg, "skip_why", None)
        if zone is None:
            return []
        cp = getattr(self.ctx, "char_pos", None)
        char = char or (cp(rect) if callable(cp) else None)
        return [p for p in self.ctx.state.get("mobs_seen") or ()
                if zone.in_guard(p, rect.w) and not (char and in_self(p, char))
                and not (callable(sk) and sk(p, char, zone=False))]

    def _zone_fight(self, rect, lead, char=None):
        """rc13.11.34 (4) (231747: kill -> next 19.2 / 19.1 / 8.8 s "follow"): a box we would fight in the leader's zone
        keeps us fighting instead of following - until the leader is past its leash (move_range) steps."""
        if not AccountSession._zone_boxes(self, rect, char):
            return False
        steps, leash = lead.steps(), lead.leash() if hasattr(lead, "leash") else 0
        return steps is None or not leash or steps <= leash

    def _lost_search(self, rect, lead):
        """rc13.11.28 (000827: the crown went over the screen's top edge, the knight stood 165 s): the crown lost with
        its last read within LOST_EDGE_PX of the screen's edge =
        LOST_SEARCH_CLICKS short clicks toward its last real read, one every LOST_SEARCH_GAP_SEC (the beat reads the
        crown in between), then stand. Again only after the crown was seen. -> True when it clicked."""
        last = getattr(lead, "_last", None)
        n, now = getattr(self, "_lost_n", 0), time.monotonic()
        if (last is None or n >= LOST_SEARCH_CLICKS or now - getattr(self, "_lost_t", -1e9) < LOST_SEARCH_GAP_SEC
                or self.ctx.state.get("fight_until", 0.0) > now):
            return False
        vx, vy = last[0]
        d = math.hypot(vx, vy)
        char = self.ctx.char_pos(rect)
        if d < 1.0 or char is None:
            self._lost_n = LOST_SEARCH_CLICKS  # it stood on us: nowhere to look
            return False
        k = rect.w / 1280.0
        km = minimap.SCALE * rect.w / minimap.BASE_W
        cx, cy = char[0] + vx * km, char[1] + vy * km  # where the crown was last read on screen
        edge = LOST_EDGE_PX * k
        if edge < cx < rect.w - edge and edge < cy < (HUD_TOP_PX * k) - edge:
            self._lost_n = LOST_SEARCH_CLICKS  # it was well inside the screen: hidden, not gone - stand (e2e t4)
            return False
        point = (char[0] + vx / d * LOST_SEARCH_PX * k, char[1] + vy / d * LOST_SEARCH_PX * k)
        point = (min(max(point[0], 10.0), rect.w - 10.0), min(max(point[1], 10.0), (HUD_TOP_PX - 10) * k))
        self.ctx.input.click_at(*rect.to_screen(*point))
        self.ctx.note_walk(char, point, rect, reason="follow")
        self._lost_n, self._lost_t = n + 1, now
        rec = self.ctx.recorder
        if rec:
            rec.count("leader_search")
            rec.event("leader_search", n=n + 1, to=[round(point[0]), round(point[1])],
                      last_steps=round(lead.steps(last[0]) or 0.0, 1))
        return True

    def _follow_walk(self, rect, lead):
        """rc13.11.23: up to FOLLOW_SLICE_SEC of the follow walk -> clicks made. Every FOLLOW_READ_SEC the crown is
        read again; within stop_px = STAND at once (the click under way is the last one: it ends short of the crown)."""
        fw, rec = self._fw, self.ctx.recorder
        end, clicks = time.monotonic() + FOLLOW_SLICE_SEC, 0
        while self.ctx.running and time.monotonic() < end:
            poll_escape(self.ctx)
            char = self.ctx.char_pos(rect)
            try:
                frame = self.ctx.grabber.grab_bgr(rect)
                self.targeting.see_home(frame, char)
                det = getattr(self.targeting, "detector", None)
                if det is not None:  # rc13.11.34 (4): the newest boxes too - a monster in the zone stops the follow
                    self.targeting._detect(rect, char, play_max_radius(rect.w, rect.h, char[0], char[1]))
            except Exception:
                break
            if clicks and AccountSession._zone_fight(self, rect, lead, char):
                if rec:
                    rec.event("follow_stop", why="zone_mob", px=round(lead.px(rect.w) or 0),
                              zone_boxes=len(AccountSession._zone_boxes(self, rect, char)))
                break
            now = time.monotonic()
            shift = drift.screen_shift(fw.get("frame"), frame) if fw.get("frame") is not None else None
            fw["frame"] = frame
            if (shift is not None and math.hypot(*shift) >= FOLLOW_MOVE_PX * rect.w / 1280.0
                    and now - fw["best_t"] < FOLLOW_TURN_SEC):
                # walking straight: not blocked, even when the leader keeps the distance; once turned (a fence) only
                # getting nearer counts - sliding along the fence is no progress
                fw["best_t"] = now
            if not lead.want_follow(rect.w, now):
                break  # arrived (<= stop px) / lost: STAND, no more clicks
            d = lead.px(rect.w)
            if d is None:
                self.ctx.sleep(FOLLOW_READ_SEC)
                continue
            err = abs(d - lead.stop_px(rect.w))  # rc13.11.26: progress = nearer the ring, either side
            if err < fw["best"] - FOLLOW_PROGRESS_PX * rect.w / 1280.0:
                fw["best"], fw["best_t"] = err, now
            if now - fw["best_t"] >= FOLLOW_STUCK_SEC:
                self._follow_blocked(lead, rect, d)
                break
            if now - fw["click_t"] < FOLLOW_CLICK_SEC:
                self.ctx.sleep(FOLLOW_READ_SEC)
                continue
            g = fw.get("goal")
            if g is not None and shift is not None:  # our walk moves the ground: the clicked spot moves too
                if shift[0] * (g[0] - char[0]) + shift[1] * (g[1] - char[1]) < 0:  # the ground comes toward us
                    fw["goal"] = (g[0] + shift[0], g[1] + shift[1])
                else:
                    fw["goal"] = None  # no walk toward it (standing / the scene moved): the old walk is over
            point = _follow_point(rect, char, lead, d, self.targeting.minimap,
                                  turned=now - fw["best_t"] >= FOLLOW_TURN_SEC, n=clicks)
            if point is None:
                break  # rc13.11.31: no click nearer the ring - back to the beat (was: up to FOLLOW_SLICE_SEC idle)
            goal, k1 = fw.get("goal"), rect.w / 1280.0
            going = (goal is not None and shift is not None and math.hypot(*shift) >= FOLLOW_MOVE_PX * k1
                     and math.hypot(goal[0] - char[0], goal[1] - char[1]) > FOLLOW_MIN_PX * k1)
            if going and math.hypot(point[0] - goal[0], point[1] - goal[1]) < self.account.scan.follow_reclick_px * k1:
                self.ctx.sleep(FOLLOW_READ_SEC)  # rc13.11.31: the last walk still goes there - no click for the same spot
                continue
            self.ctx.input.click_at(*rect.to_screen(*point))
            self.ctx.note_walk(char, point, rect, reason="follow")
            fw["click_t"], fw["goal"] = now, tuple(point)
            k = minimap.SCALE * rect.w / minimap.BASE_W
            lead.walked(((point[0] - char[0]) / k, (point[1] - char[1]) / k))
            clicks += 1
            if rec:
                k = minimap.SCALE * rect.w / minimap.BASE_W
                rec.event("follow_click", to=list(point), px=round(d), stop_px=round(lead.stop_px(rect.w)),
                          zone_boxes=len(AccountSession._zone_boxes(self, rect, char)),
                          frm=[round(char[0]), round(char[1])],
                          lead=[round(char[0] + lead.vec[0] * k), round(char[1] + lead.vec[1] * k)])
        return clicks

    def _follow_blocked(self, lead, rect, d):
        """rc13.11.23: FOLLOW_STUCK_SEC without getting nearer = stand (pause 5 / 10 / 20 / 40 s, then held until the
        leader moved FOLLOW_MOVED_STEPS or FOLLOW_HOLD_SEC)."""
        self._follow_blocks = getattr(self, "_follow_blocks", 0) + 1
        pause = FOLLOW_PAUSE_SEC * 2 ** min(self._follow_blocks - 1, 3)
        now = time.monotonic()
        self._follow_pause = now + pause
        self._follow_hold = (lead.steps(), now + FOLLOW_HOLD_SEC)
        # rc13.11.26: combat._leader_far does not end a fight for a follow that cannot go on (e2e b: every fight ended
        # leader_far at once behind the fence)
        self.ctx.state["follow_blocked_until"] = (now + pause, self._follow_hold)
        lead.stand("blocked", rect.w)
        self.ctx.log(f"follow blocked: {d:.0f} px from the leader, no progress {FOLLOW_STUCK_SEC:.0f} s - standing")
        rec = self.ctx.recorder
        if rec:
            rec.count("follow_blocked")
            rec.event("follow_blocked", px=round(d), steps=round(lead.steps() or 0.0, 1), pause_s=pause)

    def _follow_log(self, rec, why, now, steps=None, lead=None):
        """rc13.10.1: leader_return / leader_follow on a change of state or every FOLLOW_LOG_SEC, not every beat."""
        last = getattr(self, "_follow_last", (None, -1e9))
        if why is None or (why == last[0] and now - last[1] < FOLLOW_LOG_SEC):
            if why is None:
                self._follow_last = (None, last[1])
            return
        self._follow_last = (why, now)
        scan = self.account.scan
        if why == "far":
            self.ctx.log(f"leader {steps:.1f} steps away (> move range {scan.move_range}): walking back before hunting")
        if rec:
            rec.count("leader_return")
            rec.event("leader_return", why=why, steps=round(steps, 1), move_range=scan.move_range)
            rec.event("leader_follow", dist=round(steps, 1), src=lead.src, during_fight=False,
                      moving=bool(getattr(lead, "moving", False)), fight_first=why == "fight_first")

    def _storm_check(self):
        """rc13.10.1 watchdog: the recorder saw one event kind > STORM_RATE times in a second -> loop_stall
        {event, rate}, sleep STORM_SLEEP_SEC, that branch off STORM_LOCK_SEC, then the normal hunt beat."""
        rec = self.ctx.recorder
        storm = getattr(rec, "storm", None) if rec else None
        if not storm:
            return False
        rec.storm = None
        kind, rate = storm
        self.ctx.log(f"loop stall: event {kind} {rate}/s - pausing {STORM_SLEEP_SEC:.0f} s")
        rec.count("loop_stall")
        rec.event("loop_stall", event=kind, rate=rate)
        branch = STORM_BRANCH.get(kind)
        if branch:
            if not hasattr(self, "_storm_lock"):
                self._storm_lock = {}
            self._storm_lock[branch] = time.monotonic() + STORM_SLEEP_SEC + STORM_LOCK_SEC
        self.ctx.sleep(STORM_SLEEP_SEC)
        return True

    def _stall_check(self, steps):
        """rc12.7: one beat step (not the fight itself, not a walk) over STALL_SEC -> event loop_stall + log."""
        slow = [(name, t - steps[i][1]) for i, (name, t) in enumerate(steps[1:])
                if name not in STALL_FREE and t - steps[i][1] > STALL_SEC]
        if not slow:
            return
        name, sec = max(slow, key=lambda s: s[1])
        self.ctx.log(f"loop stall: {name} took {sec:.1f} s")
        rec = self.ctx.recorder
        if rec:
            rec.count("loop_stall")
            rec.event("loop_stall", step=name, seconds=round(sec, 2),
                      steps={n: round(t - steps[i][1], 2) for i, (n, t) in enumerate(steps[1:])})

    def stop(self):
        if self.state == SessionState.OBSERVING:
            self.ctx.request_stop()
            self._set_state(SessionState.STOPPED)
            return
        was_active = self.state == SessionState.RUNNING or self.running
        self.ctx.request_stop()
        block = getattr(self.ctx.input, "block", None)
        if was_active and callable(block):
            block()  # rc13.11.30: no click / button down from any thread from here on
        t = self._thread
        if was_active and t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(STOP_JOIN_SEC)  # the loop's finally releases + clicks our feet once
        self.ctx.input.release_all()
        if was_active:
            self._cancel_walk("stop")
        if was_active:  # PLAN 4.1: the totals of this run are on disk even if the tool is closed next
            self.ctx.stats.stop()
            self.ctx.log(f"statistics saved: {self.ctx.stats.save(account=self.account.name)}")
        if self.state == SessionState.RUNNING:
            self._set_state(SessionState.STOPPED)
        if was_active:
            self.ctx.log("stopped")

    def _join_input(self):
        """rc13.11.49: this account takes turns of the shared mouse / keyboard (control.arbiter); with another account
        running its window comes to the front for each turn and nothing goes out outside its client."""
        inp, arb = self.ctx.input, getattr(self.ctx, "arbiter", None)
        if arb is None or not hasattr(inp, "turn"):
            return
        inp.arbiter, inp.owner_name, inp.window = arb, self.account.name or self.account.id, self.ctx.window
        inp.bounds = self.ctx.window.client_rect
        inp.shared = False  # set again by the arbiter when another account runs next to us

        def event(name, **data):
            rec = self.ctx.recorder
            if rec is not None:
                rec.event(name, **data)
        inp.on_event = event
        register = getattr(arb, "register", None)
        if callable(register):
            register(inp)

    def _leave_input(self):
        unregister = getattr(getattr(self.ctx, "arbiter", None), "unregister", None)
        if callable(unregister):
            unregister(self.ctx.input)

    def _cancel_walk(self, why):
        """rc13.11.30 (5): once per run - one left click on our own feet cancels a walk the game still carries out
        (wander go_home clicked 8 steps at t=146 of 211942, then the stop), event stop_cancel_walk."""
        if getattr(self, "_walk_cancelled", True) or not getattr(self.account.scan, "stop_cancel_walk", True):
            return
        self._walk_cancelled = True
        cancel = getattr(self.ctx.input, "cancel_walk", None)
        try:
            rect = self.ctx.rect()
            char = self.ctx.char_pos(rect)
            if callable(cancel):
                cancel(*rect.to_screen(*char))
        except Exception as exc:
            self.ctx.log(f"stop_cancel_walk failed: {exc!r}")
            return
        self.ctx.log(f"stop_cancel_walk ({why}): one click on our feet")
        rec = self.ctx.recorder
        if rec is not None:
            rec.event("stop_cancel_walk", why=why, char=[round(char[0]), round(char[1])])

    def _run(self):
        last_target = time.monotonic()  # PLAN 0.35: when the hotbar goes back to the home page
        errors = []  # monotonic times of loop errors (PLAN 0.38)
        self._mem_next, self._mem_last, self._mem_rises, self._hud_seen = 0.0, None, 0, None
        self._hp_prev = self._idle_open = None
        self._class_t = -CLASS_CHECK_SEC
        bind_thread(self.ctx.input)  # rc13.11.49: cursor reads of this thread take this account's turn
        beat_t = time.monotonic()
        try:
            while self.ctx.running:
                gap = MIN_BEAT_SEC - (time.monotonic() - beat_t)  # rc13.10.1: <= 50 beats/s on every path
                if gap > 0:
                    time.sleep(gap)
                beat_t = time.monotonic()
                poll_escape(self.ctx)
                if not self.ctx.running or self._limit_reached():
                    break
                if not self.ctx.window.is_alive():
                    self.ctx.log("game window closed")
                    break

                self._recording_tick()
                self._watch_memory()
                if self._storm_check():
                    continue
                try:
                    rect = self.ctx.rect()
                    char = self.ctx.char_pos(rect)

                    steps = [("start", time.monotonic())]  # rc12.7: loop_stall names the slow step
                    mark = lambda name: steps.append((name, time.monotonic()))  # noqa: E731
                    # rc13.11.49: the beat holds nothing - every input op takes its own turn (control.arbiter)
                    with self.ctx.arbiter.hold(self.account.id) as owned:
                        if not owned:
                            continue
                        mark("mouse")

                        solo = getattr(self.ctx.arbiter, "solo", None)
                        if (not callable(solo) or solo()) and not self.ctx.window.is_foreground():
                            self.ctx.window.activate()  # alone; with two accounts each turn brings its window up

                        self._watch_map()
                        self.cure.tick(rect)
                        mark("cure")
                        if self.health.check_death(rect):
                            self._set_state(SessionState.HUD_LOST if self.health.hud_lost else
                                            SessionState.RETURNED if self.health.returned else SessionState.DEAD)
                            break
                        if self._hud_lost():
                            self._set_state(SessionState.HUD_LOST)
                            break

                        mark("health")
                        self._pull_eval_tick()  # rc13.11.33 (11)
                        self._class_check(rect)
                        self.buff.tick(rect)
                        mark("buff")
                        if not self.attacks():
                            # rc13.7: a wizard never attacks - party heals / buffs on schedule, stands with the party
                            # rc13.11.26 (user: "follow whatever it is doing"): the follow comes before a cast
                            acted = self._support_follow(rect, char)
                            if acted:
                                mark("walk_home")
                            else:
                                acted = self.support.tick(rect) if self.support.active() else False
                                mark("support")
                            self._stall_check(steps)
                            if not acted:
                                self.ctx.sleep(self.support.idle_sleep())  # rc13.11.8
                            continue
                        guard = getattr(self, "guard", None)  # bare test doubles have none
                        if guard is not None and guard.active(rect, char):
                            # rc13.11.35: the sword's whole decision with a leader on screen - no other rule is asked
                            acted = guard.tick(rect, char)
                            mark("guard")
                            self._stall_check(steps)
                            if not acted:
                                time.sleep(IDLE_PAUSE)
                            continue
                        if self._leader_return(rect):
                            mark("walk_home")
                            self._stall_check(steps)
                            continue
                        mark("leader")  # rc13.11.31: a follow slice without a click used to read as "rehover" 3.3 s
                        # PLAN 0.50: danger no longer pauses the hunt - health heals / drinks, we keep fighting
                        falling = self._hp_falling()
                        self._missed_near(rect, char, falling)
                        target = self.targeting.rehover_last(rect)
                        ring_hit = False
                        luring = self.lure.active  # PLAN 0.50: the boxes around us are the ones we gathered
                        mark("rehover")
                        if target is None:
                            target = self.targeting.quick_next(rect)  # rc12.2: picked while the last one died
                        mark("quick_next")
                        near_box = self._nearest_box(char)[0] or 1e9
                        urgent = near_box > MISSED_NEAR_PX  # rc13.11.2: hit, nothing seen near = first job
                        if (target is None and falling and not luring and self.ring.ready(urgent)
                                and near_box > DEFEND_PX):
                            # rc12.2 (r135815 t=12): hit with no box next to us = a monster ON the character;
                            # acquire would take a far box first. Ring now (with the points next to us).
                            target = self.ring.sweep(rect, char, "hp_falling", urgent=urgent)
                            ring_hit = target is not None
                        if target is None and self.ctx.state.get("ring_first") and self.ring.ready() and not luring:
                            self.ctx.state.pop("ring_first", None)
                            # PLAN 1.10: the last fight gave up on a monster next to us while HP was falling -
                            # it is still there with no box. Ring BEFORE acquire, which would walk to a box
                            # 149-296 px away (20261128_001015).
                            target = self.ring.sweep(rect, char, "lost_near")
                            ring_hit = target is not None
                        mark("ring")
                        if target is None:
                            target = self.targeting.acquire(rect, char)
                            self.exploration.observe()
                            self.lure.observe()
                        mark("acquire")
                        if target is None and not luring:
                            target = self._defend(rect, char, falling)
                            ring_hit = target is not None  # PLAN 0.46: a ring target has no box to follow
                        # rc13.5: boxes left in the zone (not the old free hunt) = no idle ring / wander, look again
                        zone = bool(self.targeting.last_monsters) and not self.account.scan.roam
                        if (target is None and time.monotonic() - last_target > RING_IDLE_SEC and not luring
                                and not zone):
                            target = self.ring.sweep(rect, char, "idle")
                            ring_hit = target is not None
                        mark("defend_ring")
                        self._idle_watch(char, falling, acting=target is not None)
                        beat_t = time.monotonic()
                        if falling and target is None and self.ctx.recorder:  # rc13.11.2: hit, nothing to fight
                            self.ctx.recorder.count("hurt_no_target_s", min(2.0, beat_t - getattr(self, "_hurt_t", beat_t)))
                        self._hurt_t = beat_t
                        if target is None:
                            self._idle_reason()
                            self._idle_zone(char)
                        else:
                            self._idle_zone_t = None
                        self._idle_warn(target is None)

                        rec = self.ctx.recorder
                        if target is not None:
                            last_target = time.monotonic()
                            if rec:
                                rec.count("engage")
                            self.exploration.remember_hunt(char, target.local)
                            band = hasattr(self.targeting, "is_band") and self.targeting.is_band(target.local)
                            self.targeting.band_lock = bool(band)
                            if band and rec:  # rc13.11.31: a monster just outside the zone, fought after band_wait_sec
                                rec.count("band_fights")
                                rec.event("band_fight", point=[round(target.local[0]), round(target.local[1])])
                            self.combat.engage(target, rect, char, ring=ring_hit)
                            if not band and hasattr(self.targeting, "note_zone_busy"):
                                self.targeting.note_zone_busy()
                            mark("engage")
                            self._pull_kill_note(rect)
                            self._pull_clean_t = time.monotonic()  # rc13.11.20: the ring is clean from now on
                            self._step_clean_t = time.monotonic()  # rc13.11.25: a fight = the screen was not empty
                            if self.combat.last_outcome not in combat.BAN_OUTCOMES:
                                self._busy_end = time.monotonic()  # a fight is not idle (rc12.7)
                            if ring_hit:  # rc12.1: a ring spot that gave nothing is banned (phantom)
                                self.ring.after_fight(target.local, self.combat.last_outcome)
                                if rec and not getattr(self.combat, "_clicks", 0):
                                    rec.count("ring_hit_no_click")  # rc13.11.2
                            self.loot.after_fight(self.combat.last_outcome, self.combat.last_anchor)
                            self.ctx.state.pop("home_fight", None)  # rc12.4: the blocker / attacker fought
                            self._walk_home(rect)  # PLAN 1.7: a fight in the field ends at the start point
                            mark("walk_home")
                        elif self._intercept(rect, char):
                            mark("intercept")
                        elif self._step_hunt(rect, char):
                            mark("step_hunt")
                        elif self._tank_pull(rect, char):
                            mark("tank_pull")
                        elif self._reach_step(rect, char, last_target):
                            mark("reach_step")
                        elif self.targeting.should_rescan() or zone:
                            # rc13.5: a box still in the zone - look again next beat, never walk off / wander
                            # Detected but not confirmed: rescan a few times
                            # (scan.misses_before_wander), then walk away.
                            if rec:
                                rec.count("rescan")
                        else:
                            if not self.targeting.last_scan_points and not self.targeting.last_skipped:
                                self.grid.sweep(rect, char)  # no-op unless recording with grid_scan on
                            if rec:
                                rec.count("wander")
                            self._pull_follow(char)  # PLAN 1.7
                            self.targeting.reset_misses()
                            if time.monotonic() - last_target > HOME_IDLE_SEC:
                                self.ctx.goto_page(self.account.home_page)
                            if not standing(self.targeting) and self.lure.tick(
                                    rect, char, getattr(self.health, "last_hp", None)):
                                self._walk_home(rect)  # only walks when the lure just turned for home
                            elif self._melee_home():
                                self.ctx.state.pop("home_fight", None)  # nothing to fight there: walk on
                                self._walk_home(rect)  # rc12.4: melee walks home through the unstick logic
                            else:
                                self.exploration.wander(rect, char)
                            mark("wander")
                    self._stall_check(steps)
                    time.sleep(IDLE_PAUSE)
                except Exception as exc:  # PLAN 0.38: one bad beat must not end a 24/7 run
                    now = time.monotonic()
                    errors = [t for t in errors if now - t < LOOP_ERRORS_WINDOW] + [now]
                    self.ctx.log(f"loop error {len(errors)}/{LOOP_ERRORS_MAX} in {LOOP_ERRORS_WINDOW:.0f}s, "
                                 f"restarting the loop: {exc!r}\n{traceback.format_exc()}")
                    self.ctx.input.release_all()
                    if len(errors) >= LOOP_ERRORS_MAX:
                        raise
                    self.ctx.sleep(1.0)
        except Exception as exc:
            self.ctx.log(f"loop error: {exc}")
            self._set_state(SessionState.ERROR)
        finally:
            block = getattr(self.ctx.input, "block", None)
            if callable(block):
                block()
            self.ctx.input.release_all()
            self._cancel_walk("loop_end")
            if self.targeting.detector is not None:
                self.targeting.detector.stop()
                self.targeting.detector = None
            for feature in self._features():
                feature.on_stop()
            if getattr(self, "guard", None) is not None:
                self.guard.flush()
            self._close_recorder()
            self.ctx.request_stop()
            self._leave_input()
            self.ctx.grabber.close_thread()
            if self.state == SessionState.RUNNING:
                self._set_state(SessionState.STOPPED)


def _storm_locked(session, branch, now=None):
    """rc13.10.1: a branch the watchdog switched off (STORM_LOCK_SEC after an event storm)."""
    until = getattr(session, "_storm_lock", {}).get(branch)
    return until is not None and (time.monotonic() if now is None else now) < until


def _home_boxes(targeting, rect, char, radius=BLOCK_SCAN_PX):
    """rc12.4: the boxes around us now (a fresh detection: the walk home does not scan)."""
    detect = getattr(targeting, "_detect", None)
    if callable(detect):
        try:
            return [p for p in detect(rect, char, radius)[1]
                    if math.hypot(p[0] - char[0], p[1] - char[1]) <= radius]
        except Exception:
            pass
    return list(getattr(targeting, "last_monsters", None) or ())


def _banned(targeting, p):
    banned = getattr(targeting, "is_banned", None)
    return callable(banned) and banned(p) is True  # test doubles answer any name with a non-bool


def _in_range_box(targeting, rect, char):
    """rc12.5: the nearest box a melee guard may fight from here (inside move_range of the leader), or None."""
    out = getattr(targeting, "out_of_range", None)
    if not callable(out):
        return None
    blocked = getattr(targeting, "is_blocked", None)
    blocked = blocked if callable(blocked) else (lambda _p: False)
    # rc12.7: a wall / unreachable spot is never picked again (011014: the same wall box 56 times in 11 s)
    boxes = [p for p in _home_boxes(targeting, rect, char, play_max_radius(rect.w, rect.h, char[0], char[1]))
             if not out(p, char) and blocked(p) is not True]
    return min(boxes, key=lambda p: math.hypot(p[0] - char[0], p[1] - char[1]), default=None)


def _home_fight(ctx, targeting, why, point):
    """rc12.4: the walk home stops for a fight - the box in the way (``point``) or whatever hits us. The next beat
    hovers it first (targeting.next_points) and targeting.out_of_range lets monsters next to us in."""
    ctx.state["home_fight"] = True
    if point is not None:
        targeting.next_points = [point]
    rec = ctx.recorder
    if rec:
        rec.event("home_fight", why=why, point=list(point) if point else None)
        rec.count("home_fight")


def _stuck_warn(ctx, unstick, away):
    tried = unstick.tried[-6:]
    ctx.log(f"WARNING: go_home_stuck ({unstick.cause}) {away:.1f} steps from home, tried {tried}")
    rec = ctx.recorder
    if rec:
        rec.event("go_home_stuck", cause=unstick.cause, steps=round(away, 1), tried=tried)
        rec.count("go_home_stuck")


def _follow_point(rect, char, lead, d, mm, turned=False, n=0):
    """rc13.11.26: the follow click - the point of the stop_px ring around the crown on our side of it (too far: toward
    the crown, too close: straight away from it; the crown on our own arrow: down), at most FOLLOW_MAX_PX; a turn
    (+-45 deg) only once no progress for FOLLOW_TURN_SEC. Every point must end NEARER the ring than we stand and on our
    side of a minimap fence; none = no click."""
    k = minimap.SCALE * rect.w / minimap.BASE_W
    leader = (char[0] + lead.vec[0] * k, char[1] + lead.vec[1] * k)
    ring = lead.stop_px(rect.w)
    # rc13.11.26: the same spot the pull trip walks back to; rc13.11.30 (6): a walking leader = where it will be in
    # scan.follow_lead_sec, on the monster side (F3) - we walk beside it, not after it
    ahead = getattr(getattr(getattr(lead, "ctx", None), "account", None), "scan", None)
    goal = lead.guard_point(char, rect.w, ahead=getattr(ahead, "follow_lead_sec", 0.0) or 0.0)
    err = abs(d - ring)
    r = max(FOLLOW_MIN_PX * rect.w / 1280.0, min(FOLLOW_MAX_PX * rect.w / 1280.0,
                                                 math.hypot(goal[0] - char[0], goal[1] - char[1])))
    base = math.atan2(goal[1] - char[1], goal[0] - char[0])
    turns = FOLLOW_TURNS[1:] if turned else FOLLOW_TURNS
    if turned and n % 2:
        turns = turns[::-1]
    for deg in turns:
        a = base + math.radians(deg)
        p = exploration._clamp(rect, char[0] + r * math.cos(a), char[1] + r * math.sin(a))
        if abs(math.hypot(p[0] - leader[0], p[1] - leader[1]) - ring) >= err:
            continue  # never a click that ends farther from the ring than we stand
        if mm is not None and hasattr(mm, "clear_to") and not mm.clear_to(char, p):
            continue
        return p
    return None

"""Fight a confirmed target.

Hold left + drag like v1.5 to arm continuous auto-attack. Stay on this mob
until the corpse (X) cursor, or the sword is gone and YOLOX no longer sees
the lock. A one-frame box miss while the sword is still up must not leave
and acquire a neighbor — hitting every surrounder pulls the whole pack.
"""

import math
import time
import types

from ..runtime.stats import bump, kill_name
from ..skills.policy import is_auto_enabled
from ..vision import exp_watch, minimap, party_bars, yolox_mobs
from ..vision.drift import Slide, drift_steps, reach_px
from ..vision.geometry import blocking_figure, detour_point, park_point
from ..vision.motion_watch import DeathWatch
from ..winapi.cursor import CursorProbe
from ..winapi.hotkeys import poll_escape
from . import mana, tank, weapon
from .leader import LEADER_HIT_PX, mob_foot, standing
from .self_active import SelfActive, note_still
from .base import Feature
from .targeting import LOCK_FOLLOW_RADIUS, MELEE_DIST, MELEE_LOCK_DIST, MEMBER_HIT_PX, NEAR_KEEP, TEAM_PX
from .survival import DANGER_MOBS, LOW_HURT_PCT
from .targeting import (MEMBER_DY, MEMBER_PX, SHOT_RAISE_MAX, TargetingFeature, default_v, in_self, iso_dist,
                        reach_dir, set_reach_px)
from . import targeting as _tg

BURST_INTERVAL = 0.1
NAMEPLATE_BODY_DROP = 25
# Pauses inside the attack drag so the client registers each step.
HOLD_MOVE_SETTLE = 0.02
HOLD_DOWN_SETTLE = 0.04
# PLAN 0.32: the lock must still be in the newest detection. Gone this long -> leave at once (092741: 16 fights
# stood 25 s on a box that was no longer there while the cursor still read "attack").
# rc13.7: after a drag, the box gone BOX_GONE_SEC with no hover_probe seeing the attack cursor = gone (safety net)
BOX_GONE_SEC = 0.3
# rc12.2: the box gone this long AND a second sign (no attack cursor on the lock / a lying "die" box) = dead now
BOX_GONE_FAST = 0.4
# rc13.2 (mG1RN30H 153638 / 155139: 65 / 60 of 101 / 89 fights left under 5 s as "box gone 1.0s" / ring_gone on a
# fight detector of ~2/s): with lock_keep the box must miss GONE_DETECTS detections in a row (the fight's real
# detection period, never under GONE_MIN_SEC) - a lying body / kill line / corpse cursor still end it at once.
GONE_DETECTS = 3
GONE_MIN_SEC = 1.5
GONE_MAX_SEC = 4.0  # a stale period (search gap before the fight) never holds a dead lock longer
RING_STRIKES_KEEP = 3  # lock_keep: cursor reads without a sword AND no box at the lock before ring_gone
# rc12.2: endings after which the next monster is preselected and the "kill->next" time is logged
# PLAN 1.10: the box vanished but the monster is right next to us and the fight is clearly still on (the sword
# cursor on the anchor, or HP falling) -> keep it this long on the cursor alone. 20261128_001015: 21 of 59
# fights ended "gone" after 1.2-1.4 s at 45-80 px while HP fell 173 -> 159.
NEAR_HOLD_SEC = 4.0
# rc13.11.36 (user: "our rule is: kill the monster"; 215233: 50 of 99 fights left a living monster): a guarding sword
# (melee_guard) leaves its lock only dead / lost (no box in its PREDICTED spot - the old one + the ground's slide while we
# walk - for scan.lock_lost_sec) / stuck before the first hit (our own ground position moved under STUCK_MOVE_PX for
# scan.approach_stuck_sec, counted DRAG_START_SEC after the drag: the game needs that long to set off) / the hard cap.
# The 8 s cap of a forced drag, walk_switch "nearer", no_sword_lock, the no-damage cap under the attack cursor, fled /
# unreachable / no_progress and the rescue are gone for it. rc13.11.45: it never switches (no leader_switch / walk
# switch), no attack_refresh; the order goes again redrag_no_hit_sec after the last one without progress (an EXP tick,
# the arrival next to it), and melee_max_sec from that arrival without an EXP tick ends it as "cap" (a bad spot).
STUCK_MOVE_PX = 10
DRAG_START_SEC = 0.8  # rc13.11.36 only (tests/test_rc13_11_36.py models those rules); rc13.11.37 uses DRAG_STILL_SEC
# rc13.11.37 (rc131136_1214_2119: 17 approach_stuck, every one a drag that never walked us): a sword whose drag left us
# standing DRAG_STILL_SEC before the first hit walks there by ground clicks (drag_stall "walk": approach_stuck only on
# that walk), in scan.melee_reach_px it is dragged again (drag_stall "redrag") REDRAG_MAX times REDRAG_GAP_SEC apart,
# then no_sword_lock (a swing read at the default threshold counts before calibration too - g6: an uncalibrated "no
# proof" stood 40 s at a fence)
DRAG_STILL_SEC = 0.6
SWING_CARRY_SEC = 0.4  # rc13.11.39: a swing read this soon after a fight starts may be the last fight's
REDRAG_MAX, REDRAG_GAP_SEC = 3, 0.5
WALK_SWITCH_MAX = 3  # drag -> walk a fight at most (no clear ground hands the walk back to the drag)
DETOUR_SEC, DETOUR_ARRIVE_PX = 1.0, 30  # rc13.11.41 R: the detour walk waits this long / ends this close to its point
DETOUR_STILL_SEC = 0.4  # ... and gives up when it has not moved us by then
# rc13.11.41 N (235529: 4 surely-still reads in 518 s): a guarding sword whose ground stood STILL_PROOF_SEC with its lock's
# feet out of melee_reach_px before the first hit cannot be swinging - those fight reads train the J check too
STILL_PROOF_SEC = 0.4


def drag_stall(foot_px, reach_px):
    """rc13.11.37: a drag that left us standing before the first hit -> "redrag" (its feet within reach of ours) or
    "walk" (ground clicks to it) - never approach_stuck."""
    return "redrag" if foot_px <= reach_px else "walk"


WALK_LOCK_MOVED_PX = 40  # rc13.11.36: a walk to a lock clicks again when the lock moved this far on the ground
WALK_STOPPED_SEC, WALK_STOPPED_PX = 0.3, 3  # ... or the ground slid under WALK_STOPPED_PX this long (we stopped)
# PLAN 1.10: endings that mean "we walked away from this monster" (as opposed to a kill / a deliberate switch).
BAN_OUTCOMES = ("wall", "unreachable")  # rc12.7: targeting.ban (15 s, 40 px, near too)
GIVE_UP_NEAR_OUTCOMES = ("gone", "gone_hit", "vanished", "lost", "unreachable", "no_progress", "ring_gone", "wall")
# PLAN 0.32: in melee range without an attack cursor this long -> we are not hitting anything, leave.
NO_SWORD_SEC = 1.0
MAX_COMBAT_BURSTS = 4000  # safety net; MAX_FIGHT_SEC / scan.melee_max_sec are the real caps (PLAN 0.28 / 0.31)
# rc13.11.33 A (hằng số nội bộ; 20261213_161941: fight_hz 2.5 with detect_ms 77 on DML): a melee beat no longer sleeps
# BURST_INTERVAL - the wait for a NEW detection (track_current) paces it; FIGHT_MIN_BEAT_SEC only keeps a beat that
# found nothing new from spinning. The body-freeze watch (DeathWatch, 4 still samples) is fed every FROZEN_SAMPLE_SEC
# as at the old ~2.5 beats/s, else a faster beat would call a living monster "frozen" sooner.
FIGHT_MIN_BEAT_SEC = 0.05
FROZEN_SAMPLE_SEC = 0.4
# rc13.11.33 C1: a real box this far from the lock's last spot is another monster (scan.lock_track_px per
# LOCK_TRACK_REF_SEC since the last box: a slow detector / our own walk moves it farther between two reads)
LOCK_TRACK_REF_SEC = 0.2
HOP_NO_KILL_SEC = 2.0  # rc13.11.33 C1: a "vanished" this soon after a refused far box is "gone" (no kill booked)
LOST_QUICK_SEC = 0.2  # rc13.11.33 C1: no box this long AND a probe after the press found no attack cursor = lost now
LOSS_OUTCOMES = ("gone", "gone_hit", "vanished", "approach_stuck", "unreachable", "lost", "fled", "no_progress", "wall")
# rc13.11.34 B (hằng số nội bộ): the walk to a sword's target - the newest detection waited for at most
# WALK_TRACK_WAIT_SEC a read; a click within WALK_BODY_W x WALK_BODY_H of a box centre would land on a sprite (moved
# WALK_SIDE_PX sideways, else WALK_BACK_PX steps back toward us); WALK_MAX_SEC walking = the old drag takes over
WALK_TRACK_WAIT_SEC = 0.1
# rc13.11.34 (2) (hằng số nội bộ; 232611: track 100 ms of a 230 ms beat): a fight beat takes the newest detection without
# waiting for a new one - the detector thread works while the beat reads the cursor / HUD / chat (rc13.11.33: 0.3)
FIGHT_TRACK_WAIT_SEC = 0.0
WALK_BODY_W, WALK_BODY_H = 28, 40
# rc13.11.42 bosung: the detour point off a body / box / wall - (turn rad round the leader's feet, radius share), 3 tries
DETOUR_SHIFTS = ((0.35, 1.0), (-0.35, 1.0), (0.0, 1.35))
WALK_SIDE_PX, WALK_BACK_PX = 40, 20
WALK_MAX_SEC = 8.0


class _Laps:
    """rc13.11.33 A1: ms of each step of one fight beat -> Recorder.sample("loop:<step>") (summary fight_loop_ms)."""

    def __init__(self, rec):
        self.rec = rec if hasattr(rec, "sample") else None
        self.t = time.perf_counter()

    def mark(self, name):
        now = time.perf_counter()
        if self.rec is not None:
            self.rec.sample("loop:" + name, 1000.0 * (now - self.t))
        self.t = now
# Wait after a detour click before re-arming the attack.
DETOUR_SETTLE = 0.12
# PLAN 0.4: a YOLOX "die" box this close to the lost lock means the mob died there.
DIE_NEAR_RADIUS = 40
# engage() exits that count as a kill (vs lost / gone / unreachable / cap / stopped / char_dead / town).
# PLAN 0.27: chat_kill = a new "아데나 (n) 획득: <name>" line during the fight; vanished = the box left the lock
# and stayed away BOX_GONE_SEC s (zones whose chat cannot be read).
KILL_OUTCOMES = ("corpse_cursor", "die_box", "frozen", "chat_kill", "vanished", "exp_tick")
# PLAN 0.31 / 3: the backup kill signals (body / cursor), used when no kill line confirms the fight.
CORPSE_OUTCOMES = ("corpse_cursor", "die_box", "frozen", "vanished", "exp_tick")
# rc12.2: the lock died (or walked off for good): preselect the next one, log "kill->next" at its first click
DEATH_OUTCOMES = KILL_OUTCOMES + ("gone", "gone_hit")  # rc13.11.46: gone_hit = a hit lock gone after hit_lost
DEATH_SIGNAL = {"chat_kill": "chat", "corpse_cursor": "cursor", "die_box": "box", "frozen": "box",
                "exp_tick": "exp"}
# A kill line this soon after a fight that ended without a kill belongs to that fight.
LATE_KILL_SEC = 3.0
# PLAN 0.27 / 3: no step closer for this long (beyond melee) = the target cannot be reached (wall, fence).
# PLAN 0.39: 2.5 -> 1.5 (233615: 20 unreachable fights stood 2.8-7.4 s hitting a fence).
UNREACH_SEC = 1.5
# PLAN 0.40: the minimap cannot see a fence closer than ~7 of its pixels, and 70 client px are 7 minimap px inside
# the character arrow (forced walkable) - so near a monster there is no wall signal at all. 44 of the 55
# "unreachable" fights of 20261126_101941_hunt stood 70-92 px away with the attack cursor on a live box and were
# dropped after 1.8 s, while a kill by hand takes 3.8 s on that ground (5 of its 6 kill lines arrived just AFTER
# such a fight was left). Within NEAR_FIGHT_DIST the fight gets NEAR_UNREACH_SEC instead of UNREACH_SEC.
NEAR_FIGHT_DIST = 100
# PLAN 0.46 B2.3: a fight the cursor ring found has NO detection box by definition, so the box rules
# (BOX_GONE_SEC, NO_SWORD_SEC) would end it at once. It lives on the cursor instead: the cursor under the
# held mouse is read every RING_CHECK_SEC and the fight ends after RING_CHECK_STRIKES reads without a sword.
RING_CHECK_SEC = 0.5
RING_CHECK_STRIKES = 2
# PLAN 0.42: a monster this close is always tried, whatever the minimap route says (no 'wall' ending); a real
# fence still ends it as unreachable / cap.
WALL_MIN_DIST = 250
NEAR_UNREACH_SEC = 4.0
# rc13.11.29 D (user: "the one you hit must die"): a sword fighter leaves a LIVING lock only when it cannot reach it
# (SWORD_UNREACH_SEC without a hit, detours tried) or it stood out of the zone / reach FLED_SEC (not hitting us).
SWORD_UNREACH_SEC = 6.0
FLED_SEC = 4.0
# lock_left reasons (event lock_left, summary switch_while_alive / kill_rate_locked)
LOCK_LEFT_WHY = {"gone": "dead", "gone_hit": "dead", "near_switch": "near_switch", "unreachable": "unreachable", "approach_stuck": "unreachable", "no_hit": "unreachable", "no_progress": "unreachable", "wall": "unreachable",
                 "no_sword_lock": "unreachable", "ring_gone": "unreachable", "fled": "fled", "town": "town",
                 "char_dead": "town", "stopped": "town", "pull_danger": "town", "switch": "switch",
                 "far_stall": "unreachable", "rescue": "rescue"}
RESCUE_AGAIN_SEC = 5.0  # rc13.11.30 F1: after a rescue, the next one only this much later (no back and forth)
FAR_STALL_KILL_SEC = 6.0  # rc13.11.30 F: a hand class that kills its lock first - far_stall = 6 s without a hit sign
# PLAN 1.7 "pull": hits that make a monster follow (counted only with the attack cursor on it and the attack
# command sent), how close to the start a monster counts as "it followed", how long to wait for that, and how
# many trips to the same monster before giving up on it.
PULL_HITS = 2
PULL_HOME_PX = 100
PULL_FOLLOW_SEC = 5.0
PULL_RETRIES = 2
DETOUR_AFTER = 0.8  # s without progress before walking to the minimap gap once
PROGRESS_PX = 16
MAX_DETOURS = 2
DETOUR_WALK = 0.6  # s given to the walk to the gap before re-arming
# PLAN 0.28: progress = a kill line or the character getting closer. No progress for NO_PROGRESS_SEC -> leave and
# blacklist the spot; one side step at SIDESTEP_AFTER first. No fight lasts longer than MAX_FIGHT_SEC.
# PLAN 0.31 (223510: 40/51 no_progress were < 66 px from the character, 66 side steps pulled it off the monster it was
# hitting): MELEE = lock within MELEE_DIST + attack cursor -> no side step, no no_progress, no blacklist; it ends on
# the kill / the box gone, or after scan.melee_max_sec (25 s). The 0.28 rules are only for a lock still far away.
# (No monster HP bar to read: the red bar over the head in the recordings is the character's own, it follows HUD HP.)
NO_PROGRESS_SEC = 8.0
SIDESTEP_AFTER = 5.0
SIDESTEP_PX = 60
SIDESTEP_WALK = 0.5
MAX_FIGHT_SEC = 15.0
# PLAN 0.33: how long after the last fight beat the detector still treats the hunt as "fighting".
FIGHT_HINT_SEC = 1.0
# PLAN 0.35: the client arms a targeted spell by turning the cursor into an aiming ellipse, and the game PC
# measured that taking a good SECOND. v16 waited 0.3 s, gave up and fell back to the hand attack, which is why
# 144/144 casts of 145650 logged "no_target_cursor" while the chat showed 45 "마법 사용: 실패(취소함)" lines -
# the spell HAD armed and was cancelled because nobody clicked. So: poll the cursor every AIM_POLL for up to
# AccountSettings.aim_wait_sec, do nothing else while waiting (any other click / key / step cancels the spell),
# then click the monster's NEWEST box. No ellipse by the deadline = click once anyway (a click on a monster
# with no spell armed is only a hand attack) and log it.
AIM_POLL = 0.1
# PLAN 0.39: after a cast the cursor is not the sword for a moment (the client fires, the hold restarts); 233615
# ended 15 fights "lost, no attack cursor" right after a spell on a monster still alive.
CAST_GRACE = 1.0
MP_SETTLE = 0.8  # s after the click before the MP read that shows what the cast cost (spell_mp event)
# PLAN 0.39: MP% the heal skill keeps; attack spells stop below it (233615 cast down to 20 %, MP fell to 2 %).
HEAL_MP_RESERVE = 25
# PLAN 0.41: 20261126_101941_hunt cast 0 spells in 8.6 min (798 "low_mp" skips): the slot's min_mp was 65% and MP
# sat at 30-45% the whole hunt, so a wizard fought crowds by hand. With CROWD_SPELL_N boxes within CROWD_SPELL_PX
# the slot's min_mp is ignored; MP must still stay at CROWD_MP_FLOOR (the heal reserve) or above.
CROWD_SPELL_N = 2
CROWD_SPELL_PX = 200
CROWD_MP_FLOOR = HEAL_MP_RESERVE
# PLAN 1.9: moved more than RANGE_WALK_STEPS (game steps, vision/drift) while hand-attacking from where we stand =
# the character walked to the monster -> out of the hand reach, stop (range_walk; rc13.7: read every HOLD_DRIFT_SEC).
# rc12.4 (m6TSP63T/r235802: 4 range_walks of 2.0 steps on ONE read at 34-58 px in a crowd, f_00016->17 read 1.5
# steps on the ground and 0 on the minimap): a walk = RANGE_WALK_READS reads in a row of >= RANGE_WALK_STEPS, and
# the minimap (when it matches) must agree - under MM_STILL steps there = the picture shook, nobody walked.
RANGE_WALK_STEPS = 1.9  # 2 steps less the phase-correlation noise (an exact 2-step shift reads 1.998)
MM_STILL = 1.0
# rc12.5 (m6TSP63T/20261130_020425: walks of 2-12.5 steps after clicks on monsters that died / moved): move_range 0
# reads the picture BRAKE_SEC after every hand click; the minimap moved BRAKE_STEPS (no minimap: the ground
# BRAKE_GROUND, monsters shake it) = a walk started -> a click on our own feet stops it (combat._brake).
# rc12.6: read at BRAKE_SEC and again at 2 x BRAKE_SEC (a walk caught sooner is a shorter walk).
BRAKE_SEC = 0.15
BRAKE_STEPS = 0.3
BRAKE_GROUND = 1.0
# rc13.3: the lock follows the nearest box within RANGED_FOLLOW_PX of the last one, every detection (214113 t=97-123:
# an orc walked (648,86) -> (651,275) while the lock stayed at (593,281), 8 clicks into the grass in 26 s).
RANGED_FOLLOW_PX = 80
# rc13.3: LOCK_NO_DAMAGE_SEC without a sign of damage (a kill line / corpse ends the fight; a fired spell counts) =
# drop the lock (outcome no_damage_lock), skip that spot NO_DAMAGE_BAN_SEC. A ranged fight never lasts over
# RANGED_CAP_SEC (214113: 10 caps of 26 s = 32 % of the hunt).
LOCK_NO_DAMAGE_SEC = 8.0
NO_DAMAGE_BAN_SEC = 10.0
RANGED_CAP_SEC = 12.0
# rc13.4 (m6TSP63T/20261202_005257: 6 of 11 fights ended no_damage_lock at 8 s / 8 clicks, a dropped orc died 4
# clicks later = the arrows hit; a bow fires no spell, so "no damage sign" was every bow fight): a hand attack never
# ends no_damage_lock. A bow (elf) keeps its lock until it dies / leaves the reach / RANGED_CAP_BOW_SEC; the box gone
# counts only after GONE_DETECTS detections + a hover without the sword; NO_SWORD_LOCK_N hovers in a row without
# the sword at the newest box = no_sword_lock (spot skipped NO_SWORD_BAN_SEC); event lock_move every LOCK_MOVE_PX.
RANGED_CAP_BOW_SEC = 25.0
NO_SWORD_LOCK_N = 6
NO_SWORD_BAN_SEC = 5.0
LOCK_MOVE_PX = 40
# rc13.7 (customer, checked by hand; mSKCU724/225134 rc13.6: 14 kills / 15 min, 17 one-click fights capped at 25 s
# with the attack cursor and no damage): every hand attack, bow and sword, is ONE drag - press on the monster with the
# attack cursor, move to the chat text (scan.chat_drop_x / _y) in DRAG_STEPS steps over DRAG_MOVE_SEC, let go: the
# character attacks it until it dies. Never again on the same lock. Death in < 1 s: a hover_probe every PROBE_SEC
# (mouse on the lock, no button, back to the chat): attack = alive, corpse = dead, ground there and on the nearest
# box within REANCHOR_PX for GONE_HOLD_SEC = gone (rc13.8); plus kill lines, the HUD EXP % changing (exp_tick) and the
# box gone BOX_GONE_SEC. Standing: the picture is read every HOLD_DRIFT_SEC; a walk = click our feet, ban
# HOLD_WALK_BAN_SEC.
DRAG_STEPS = 6
DRAG_MOVE_SEC = 0.09
# rc13.11.8 B5 (034115 / 033448: drag_chat ms_total 368-395 ms): scan.drag_fast = a shorter drag (the Hunt tab can
# turn it off = the rc13.7 drag above); a lock the probe / quick_next proved with the attack cursor under
# CONFIRM_FRESH_SEC ago (within CONFIRM_FRESH_PX) is dragged at once: no second cursor read, no second name read.
DRAG_FAST_STEPS = 3
DRAG_FAST_SEC = 0.04
DRAG_FAST_DOWN = 0.02
CONFIRM_FRESH_SEC = 1.0
CONFIRM_FRESH_PX = 12
PROBE_SEC = 0.2  # rc13.8: 0.2 s between probes, measured (024358: 0.5 s - the probe now comes before the EXP read)
PROBE_NEAR_PX = 40
# rc13.8 (055832: 40 of 99 fights ended "hover_probe: ground 2x" after 2.4 s, 23 of them right after a lock_move -
# the monster had walked out from under the probe and was dropped alive). The ground alone never ends a fight:
# the near detector looks for the box that walked (REANCHOR_PX), the probe follows it, and "gone" needs the ground
# on the new anchor, the old one and the point the lock was heading for, with no box, for GONE_HOLD_SEC.
REANCHOR_PX = 120
# rc13.10 (002259: a 25.4 s cap with the elf standing still in a crowd, every probe 'attack' on another orc):
# our own sprite still for SELF_IDLE_SEC while the fight is alive = drag again (attack_refresh) - the lock if it still
# shows the attack cursor, else the nearest box that does. A crowd (>= CLUSTER_N boxes within CLUSTER_PX of us or of
# the crown) follows a walked lock only within CLUSTER_REANCHOR_PX and drags again every CLUSTER_CAP_SEC without a kill.
SELF_IDLE_SEC = 0.6  # rc13.11.10 item 3 (180121 t 15.35: refresh_gap 1321 ms): 0.6 s + SELF_STILL_READS still reads
SELF_STILL_READS = 2
# rc13.11.11 B4 (211703 t 118.55: refresh_gap 1216 ms - beats 0.3 s apart, the 2nd still read came late): 2 still reads
# from SELF_IDLE_EARLY_SEC, or SELF_IDLE_SEC still whatever the read count
SELF_IDLE_EARLY_SEC = 0.45
CLUSTER_N = 3
CLUSTER_PX = 150
CLUSTER_REANCHOR_PX = 40
CLUSTER_CAP_SEC = 8.0
REANCHOR_CROP = 320
REANCHOR_SIZE = 416
GONE_HOLD_SEC = 0.8
REANCHOR_EVERY = 0.4  # s between two crop detects while a lock is missing (the known boxes are read every probe)
# A box that never moves while every probe reads the ground is a corpse the detector still draws: without this
# the fight would hold its lock to the cap. A living monster either shows the attack cursor or walks.
GONE_STUCK_SEC = 3.0
LOCK_SPEED_PX = 8  # a lock that moved less than this between two reads has no direction to predict
PROBE_ALIVE_SEC = 0.5  # a probe this recent that saw the attack cursor vetoes the box-gone safety net
HOLD_DRIFT_SEC = 0.3
HOLD_WALK_BAN_SEC = 5.0
# rc13.7: a fight switches only when HP falls and the other monster is nearer than SWITCH_HURT_SHARE x the lock's
SWITCH_HURT_SHARE = 0.5
# rc13.9 (201446: 14.3 s on a 249 px lock that fought a party member while a monster stood at 101 px; HP did not
# fall, so the hurt rule never fired): a ranged hand fight leaves its lock ONLY by switch_rule - checked every
# SWITCH_CHECK_SEC, the other box hover-confirmed first, a lock left by near_threat / stall is skipped SWITCH_BAN_SEC.
SWITCH_CHECK_SEC = 0.5  # rc13.11.10: was 1 s - a monster coming at us is taken at once
# rc13.11.10 item 4 (user: "the archer shoots a far one while another walks in closer and is not taken"): a box that came
# nearer over the last detections (targeting.approaching) and stands APPROACH_CLOSER_SHARE nearer than the lock =
# switch "approach" at once; a lock left that way is not taken back within APPROACH_BACK_SEC unless it is the nearest.
APPROACH_CLOSER_SHARE = 0.3
APPROACH_BACK_SEC = 3.0
# rc13.11.10 item 6: while the game shoots the dragged lock, the next candidates are hover-confirmed in the background
# (one read each, every PLAN_HOVER_SEC, the first PLAN_N of targeting.pick_order) -> targeting.plan; the fight's end
# drags the first one still on a box at once (targeting.quick_next, events plan_ready / queue_hit / queue_miss).
PLAN_HOVER_SEC = 0.3
CPU_BUSY = 85.0  # rc13.11.15: over it (state["cpu_pct"]) the plan hovers every third time only
PLAN_N = 2
NEAR_THREAT_PX = 120  # 1. a box this close to us or to the leader's crown ...
NEAR_THREAT_LOCK_PX = 200  # ... while the lock is farther than this
STALL_FAR_PX = 180  # 2. a lock this far not dead after STALL_FAR_SEC, any lock after STALL_ANY_SEC ...
STALL_FAR_SEC = 6.0
STALL_ANY_SEC = 10.0
STALL_SHARE = 0.6  # ... and a box nearer than this x the lock's distance
HIT_DROP_PCT = 10  # 3. HP fell this much within survival.DANGER_WINDOW (2 s) ...
HIT_PX = 80  # ... and a box this close that is not the lock
SWITCH_BAN_SEC = 5.0
# rc13.11.8 B3 (mG1RN30H/20261206_034115: 6 hit_switch in 30 s between two orcs 49-87 px apart, 1 kill in 43 s): a lock
# within HIT_LOCK_NEAR_PX is left for "hit" only for a box HIT_CLOSER_SHARE nearer (or after melee_max_sec on it);
# hit / near_threat switches at most one a HIT_SWITCH_GAP_SEC (near_threat while HP falls: always); a lock left for
# "hit" is not switched back to for "hit" within HIT_BACK_SEC (HIT_BACK_PX around it).
HIT_LOCK_NEAR_PX = 150
HIT_CLOSER_SHARE = 0.4
HIT_SWITCH_GAP_SEC = 6.0
HIT_BACK_SEC = 8.0
HIT_BACK_PX = 40
# rc13.11.9 A1 (mG1RN30H/20261206_155800 t 8-12: an orc 54-95 px away for 3.5 s while the lock stood 271-320 px off; the
# switch hover read ground on its box centre 3 times): a lock past NEAR_THREAT_PX looks next to us every NEAR_SCAN_SEC
# (the newest boxes + one crop detect around us, each hovered on HOVER_SPOTS) and rings NEAR_RING_N points at
# NEAR_RING_RADII every NEAR_RING_SEC - a monster there = near_threat at once (no HIT_SWITCH_GAP_SEC wait).
NEAR_SCAN_SEC = 0.5
NEAR_RING_SEC = 1.5
NEAR_RING_RADII = (50, 90)
NEAR_RING_N = 8
NEAR_SCAN_BOXES = 2  # hovered a scan at most
NEAR_FAIL_SEC = 1.5  # a near box whose spots all read no attack cursor is not hovered again this long
# A3: a bow lock out of the KEEP reach on OUT_REACH_READS detections in a row is dropped (out_of_reach_drop): the game
# would walk after it (155800: range_walk 3.5 steps at 131 px, 5 brakes, drift 7 steps)
OUT_REACH_READS = 2
# A5: a fight with no drag and no sign of our sprite shooting for GAP_SEC = a no_attack_gap {s, why}
GAP_SEC = 0.8
GAP_CAST_SEC = 1.5  # a key this recent names the gap "cast"
# B2 (155800 t 129: stall 15.4 s at 431 px, t 264: cap 25.2 s at 481 px): a bow lock FAR_STALL_PX or farther with no
# sign of a hit (it came FAR_STALL_APPROACH_PX nearer; kills / EXP end the fight anyway) for FAR_STALL_SEC since the
# drag = far_stall, the spot banned FAR_STALL_BAN_SEC; FAR_STALL_SECTOR_N of them in one sector cut it to x SECTOR_CUT
FAR_STALL_PX = 250
FAR_STALL_SEC = 4.0
FAR_STALL_BAN_SEC = 10.0
FAR_STALL_APPROACH_PX = 30
FAR_STALL_SECTOR_N = 2
FAR_STALL_SECTOR_CUT = 0.95


def switch_rule(char, lock, others, held, hp_drop, leader=None, quiet=False, left=(), melee_max=None, coming=(),
                recent=()):
    """rc13.9: why a ranged hand fight leaves its lock -> (why, point) or None. ``others`` = the boxes that are not
    the lock; ``held`` = s since the fight started; ``hp_drop`` = HP % lost in the last 2 s. rc13.11.8 B2 / B3:
    ``quiet`` = a hit / near_threat switch went out under HIT_SWITCH_GAP_SEC ago, ``left`` = locks left for "hit" under
    HIT_BACK_SEC ago; a lock is "near" (B2 group 1) within NEAR_THREAT_PX, a box there takes a farther lock's place.
    rc13.11.10: a box within NEAR_THREAT_PX of US takes it even when quiet (the crown's threats keep the quiet);
    ``coming`` = boxes walking at us -> "approach" for one APPROACH_CLOSER_SHARE nearer than the lock; ``recent`` = locks
    left for approach under APPROACH_BACK_SEC ago (not taken back unless the nearest box)."""
    def d(a, b):
        return math.hypot(a[0] - b[0], a[1] - b[1])
    lock_d = d(lock, char)
    near = sorted(others, key=lambda p: d(p, char))
    hurt = hp_drop >= HIT_DROP_PCT
    if hurt and not quiet:
        hit = next((p for p in near if d(p, char) <= HIT_PX
                    and not any(d(p, q) <= HIT_BACK_PX for q in left)), None)
        if hit is not None and (lock_d > HIT_LOCK_NEAR_PX or d(hit, char) <= (1 - HIT_CLOSER_SHARE) * lock_d
                                or (melee_max is not None and held > melee_max)):
            return "hit", hit
    if lock_d > NEAR_THREAT_PX:
        loud = hurt or not quiet
        threat = next((p for p in near if (d(p, char) <= NEAR_THREAT_PX
                       or (loud and leader is not None and d(p, leader) <= NEAR_THREAT_PX))
                       and not any(d(p, q) <= HIT_BACK_PX for q in left)), None)
        if threat is not None:
            return "near_threat", threat
    app = next((p for p in sorted(coming, key=lambda p: d(p, char))
                if lock_d > NEAR_THREAT_PX and d(p, char) <= (1 - APPROACH_CLOSER_SHARE) * lock_d
                and not (near and p != near[0] and any(d(p, q) <= HIT_BACK_PX for q in recent))), None)
    if app is not None:
        return "approach", app
    if held >= STALL_ANY_SEC or (lock_d > STALL_FAR_PX and held >= STALL_FAR_SEC):
        closer = next((p for p in near if d(p, char) <= STALL_SHARE * lock_d), None)
        if closer is not None:
            return "stall", closer
    return None
# what a hover_probe reads when the account has no picture registered (real hashes, mSKCU724 / mG1RN30H)
PROBE_DEFAULTS = {"c0c0201818000000": "attack", "c0e0783028000000": "attack", "f0f0f03800000000": "corpse",
                  "80e0e0e060000000": "ground"}


def probe_kind(cursors, cursor_hash):
    """rc13.7: a hover_probe read -> "attack" / "corpse" / "aim" (a spell armed: skip) / "ground" (anything else)."""
    if cursors.is_attack(cursor_hash):
        return "attack"
    if cursors.is_corpse(cursor_hash):
        return "corpse"
    classify = getattr(cursors, "classify", None)
    kind = classify(cursor_hash) if callable(classify) else None
    if kind == "cast" or str(cursor_hash or "").startswith("fc") and str(cursor_hash).endswith("fe3800000000"):
        return "aim"
    kind = PROBE_DEFAULTS.get(cursor_hash, kind)
    return kind if kind in ("attack", "corpse") else "ground"


SIGN_CHECK_SEC = 0.5  # ranged: the body at the lock is compared this often (crop motion)
# rc13.11.30 (211942: 15 of 32 fights "cap" at 5-6 s on a living orc under the attack cursor): scan.melee_max_sec is
# the seconds WITHOUT a damage sign (MELEE_NO_DAMAGE_SEC when 0), scan.melee_hard_cap_sec the fight's ceiling. A sign =
# the attack cursor on the lock in melee + our sprite swinging (self_active) within DAMAGE_ACTIVE_SEC (uncalibrated:
# the cursor alone), or a kill line (internal constants).
MELEE_NO_DAMAGE_SEC = 8.0
DAMAGE_ACTIVE_SEC = 1.5
MELEE_CAP_KEEP_SEC = 20.0  # rc13.5: a melee fight that keeps its lock ends at 20 s (ranged: RANGED_CAP_BOW_SEC)
NO_SWORD_KEEP_SEC = 3.0  # rc13.5: melee keep - no attack cursor on the lock this long = no_sword_lock (6 reads x 0.5 s)
HOVER_RETRY_SEC = 0.6  # hovers for the attack cursor at most this often before the drag
# rc13.10.4 (user): the rc12.6 walk_on_attack rule (2 brakes in 60 s = no hand attack for the hunt) is gone - a walk
# lowers the reach that way (0.9 x d) and bans shots at or past d that way DIR_BAN_SEC (ctx.state["dir_ban"]).
DIR_BAN_SEC = 60.0
# PLAN 1.11: only for a monster farther than NEAR_KEEP: 26 of the 33 range_walks of 20261128_142729 were monsters
# 38-108 px away, i.e. the picture shaking. rc12.4: two reads in a row again (one read was a false walk in crowds).
RANGE_WALK_READS = 2
# 3.0-L v2: the hand reach learned from range_walks (scan.attack_range_px_learned). rc11.1: ONE range_walk is
# not proof (m6TSP63T/20261129_023102: 129 px, drift 4.5 -> 116 px, then every monster at 113-126 px was "out of
# range": 389 skips, 3 kills in 154 s). It drops only when two range_walks LEARN_GAP_SEC apart (two fights) say
# so - to LEARN_SHARE x the farther one, at most LEARN_DROP_MAX of the reach per drop, never under
# REACH_FLOOR_PX for a bow; it climbs back REACH_RAISE per kill farther out than it, or per REACH_QUIET_SEC
# without a range_walk, up to the class reach.
LEARN_SHARE = 0.9
LEARN_GAP_SEC = 30.0
LEARN_DROP_MAX = 0.15
REACH_FLOOR_PX = 200
REACH_RAISE = 0.05
REACH_QUIET_SEC = 180.0
# rc13.2 (elf m6TSP63T 122442 / 123942 / 152244 / 153518: 340-400 px learned down to 200-268 px from range_walks at
# 34-90 px, then saved and started from): a walk under SHORT_WALK_SHARE of the set reach is no proof of the reach
# (the elf stepped for something else) and the learned reach never goes under LEARN_MIN_SHARE of the set reach.
SHORT_WALK_SHARE = 0.6
WALK_LEARN_SHARE = 0.6  # rc13.6: one range_walk this far out (share of the set reach) sets the reach in use
WALK_LEARN_MARGIN = 20  # rc13.6: ... to the walk's distance less this (learn_reach on only)
# rc13.10: a drag that walked us = the reach in use becomes REACH_WALK_SHARE x its isometric distance; a kill
# shot standing from farther than the reach in use raises it to that distance (event reach_learn).
REACH_WALK_SHARE = 0.9
PROBE_STAND_SEC = 1.5  # rc13.10.4: a reach probe dragged this long without a walk = it shoots from here
LEARN_MIN_SHARE = 0.75
# 3.0-L v2: a ranged hand attack clicks only on the attack cursor (a click on the ground walks - r232626:
# cursor_last None in all 38 fights); this many hovers in a row without it = give the lock up and rescan.
HAND_NO_SWORD = 3
# rc11: where on the box to look for the sword (offsets from the box centre, px at 1280): centre, up the body, the
# head, both sides. r010326: 3 fights of 19-22 s on monsters 33-103 px away with no sword on the centre alone (it
# overlaps our own character). Spots on our own body (targeting.in_self) are skipped.
HOVER_SPOTS = ((0, 0), (0, -18), (0, -34), (-14, -10), (14, -10))
# rc13.11.2 (033835: 3 ring hits at 70 px, 0 clicks - the lizard had moved when the spot was hovered again): a ring
# fight whose spot reads ground looks around it once (8 directions x these radii, one read each) and drags there
RING_FOLLOW_RADII = (30, 55)
RING_FOLLOW_MAX = 3  # a fight
# rc12.1 (mSKCU724/r135815, elf Lv31, move_range 0: 189 s, 1 kill, walked 4x at 166-248 px, and 4 ring fights at
# 45 px walked ~2 steps/s unseen because the drift check skipped everything under NEAR_KEEP).
# rc12.4: a walk ends THAT fight and bans that monster DRIFT_SKIP_SEC - the hand reach is never cut (the rc12.1
# in-hunt cap took r235802 down to 30 px: 925 out_of_range_skips, "no_spell" at 90 px).
DRIFT_SKIP_SEC = 10.0  # a monster the hand attack walked toward is skipped this long
DRIFT_CAP_N = 2  # walks within ARROWS_WINDOW for the out-of-arrows check
NO_DAMAGE_CAPS = 3  # caps next to us (<= NEAR_KEEP) with no kill line since = no damage dealt
ARROWS_WINDOW = 120.0  # out of arrows (a click then walks): DRIFT_CAP_N walks + NO_DAMAGE_CAPS near caps in this



def _local(rect, screen_x, screen_y):
    """rc13.11.44: a screen point in the bot's px (the virtual 1280x960 frame too); test rects without to_local."""
    to_local = getattr(rect, "to_local", None)
    return to_local(screen_x, screen_y) if to_local else (screen_x - rect.x, screen_y - rect.y)

class CombatFeature(Feature):
    key = "combat"

    def __init__(self, ctx, health=None, targeting=None, buff=None, cure=None):
        super().__init__(ctx)
        self.health = health
        self.targeting = targeting
        self.buff = buff
        self.cure = cure
        self.lure = None  # PLAN 0.50: LureFeature (session); None = the 1.7 one-monster pull trip
        self.last_outcome = None
        self.last_anchor = None  # client point of the lock when the fight ended (the corpse for loot)
        self.last_world = None
        self._ended_at = 0.0
        self._fight_start = 0.0
        self._clicks = 0  # rc12.3: attack clicks / holds of this fight
        self._last_source = "none"  # kill source of the last fight: chat / corpse / none
        self._signal = "box"  # rc12.2: what told us the lock died (chat / cursor / box)
        self._prev_outcome = None  # last_outcome is reset when a fight starts; this one is not
        self._dist = None
        self._melee = False
        self._box_gone = None  # s since the lock's box was last in a detection (PLAN 0.32)
        self._cursor_last = None
        self._slot_used = {}  # PLAN 1.6: per-slot cooldown clock
        self._slot_turn = 0
        self._spells = 0  # spells cast in the fight under way
        self._clicks = 0  # rc12.3: hand clicks / holds of the fight under way
        self._dragged, self._hold_t = None, 0.0  # rc13.7: (screen x, y) of the drag on the lock under way
        self._name_reject = None  # rc13.10.2: why the last drag was refused by targeting.name_gate (ends the fight)
        # rc13.8: the ground hold of _ground_check, the box it follows, and the lock's last two positions
        self._probe_to, self._ground_t, self._ground_at = None, None, None
        self._lock_hist, self._reanchor_t, self._probe_gaps = [], 0.0, []
        self._last_release, self._exp = "first", exp_watch.ExpWatch()
        self._probe_t = self._alive_t = 0.0
        self._skipped = {}  # why a slot was skipped, for the recording
        self._no_skill_said = False  # PLAN 0.44: the "no attack skill" warning is logged once
        self._range_walks = []  # rc11.1: (time, dist) of the range_walks not used for a drop yet
        self._reach_t = time.time()  # last range_walk / reach change
        self._mp_pending = None  # (time, key, mp_before) of the last cast, read again after MP_SETTLE
        self._cast_why = None  # PLAN 1.9: why the spell of this beat was allowed (spell_cast "why")

    def active_skills(self):
        keys = []
        for key in sorted(self.account.attack_skills, key=lambda k: int(k[1:])):
            setting = self.account.attack(key)
            if not setting.enabled or not setting.skill_id:
                continue
            if not is_auto_enabled(setting.skill_id):
                continue
            keys.append(key)
        return keys

    def _slot_ready(self, key, dist, now, mp):
        """PLAN 1.6 gates for one attack slot: own cooldown, max distance, min MP%. -> (reason, ok)."""
        setting = self.account.attack(key)
        wait = setting.cooldown if setting.cooldown > 0 else self.character.skill_interval
        if now - self._slot_used.get(key, 0.0) < wait:
            return "cooldown", False
        if setting.range_px and dist is not None and dist > setting.range_px:
            return "out_of_range", False
        crowd = False
        if setting.min_mp and mp is not None and mp < setting.min_mp:
            crowd = self._crowd() and mp >= CROWD_MP_FLOOR
            if not crowd:
                return "low_mp", False
        if mp is not None and mp < self._mp_reserve():
            return "heal_reserve", False
        return "crowd" if crowd else "", True

    def _crowd(self):
        """PLAN 0.41: at least CROWD_SPELL_N boxes within CROWD_SPELL_PX in the newest detection."""
        char = self.ctx.state.get("char")
        boxes = self.ctx.state.get("mobs_seen") or []
        return char is not None and sum(
            math.hypot(x - char[0], y - char[1]) <= CROWD_SPELL_PX for x, y in boxes) >= CROWD_SPELL_N

    def _mp_reserve(self):
        return HEAL_MP_RESERVE if self.account.health.use_skill else 0

    def _spell_why(self, mp, in_reach):
        """PLAN 1.9: the hand attack comes first, MP is short. A spell only when one of these holds -> its name,
        else None: danger / a crowd next to us (DANGER_MOBS boxes within MELEE_DIST, every map), the monster out
        of the hand reach (``in_reach`` False; None = the caller does not know -> allowed, the pre-1.9 rule), or MP
        at least scan.spell_min_mp_pct (an unreadable MP does not block)."""
        if self.health is not None and getattr(self.health, "danger", False):
            return "danger"
        if len(self.ctx.state.get("mobs_near") or ()) >= DANGER_MOBS:
            return "crowd"
        if not in_reach:
            return "out_of_reach"
        if mp is None:
            return "mp_unread"
        return "mp_high" if mp >= self.account.scan.spell_min_mp_pct else None

    def _pick_skill(self, skills, rect, dist, now, in_reach=None):
        """The next attack slot to fire -> (key or None, mp%). Rotates so several slots share the beats.
        PLAN 1.9: a slot that is ready still waits while the hand attack is enough (``_spell_why``)."""
        need = (self._mp_reserve() or any(self.account.attack(k).min_mp for k in skills)
                or (in_reach and self.account.scan.spell_min_mp_pct))
        mp = self.ctx.read_mp(rect) if need else None
        turn = self._slot_turn % len(skills)
        for key in skills[turn:] + skills[:turn]:
            reason, ok = self._slot_ready(key, dist, now, mp)
            slot = self.account.attack(key)
            if ok and not mana.can_pay(self.ctx, slot.page, key, slot.mp_need):
                reason, ok = "wait_mp", False  # rc13.11.1: this slot waits for mana alone, the next one goes
            if ok:
                why = self._spell_why(mp, in_reach)
                if why is None:
                    self._skipped["hand_first"] = self._skipped.get("hand_first", 0) + 1
                    return None, mp
                self._cast_why = why
                self._slot_turn += 1
                if reason == "crowd":  # PLAN 0.41: under the slot's min_mp, allowed by the crowd rule
                    self._skipped["crowd_cast"] = self._skipped.get("crowd_cast", 0) + 1
                return key, mp
            self._skipped[reason] = self._skipped.get(reason, 0) + 1
        return None, mp

    def _wait_aim_cursor(self, before=None):
        """Poll the cursor until the aiming ellipse shows. -> (aim_delay or None, [{at, hash, md5, kind}]).

        PLAN 0.35: the reads are kept (one per distinct picture) so the game PC can see what the ellipse over
        a monster really looks like - the registered "cast" picture was captured over the ground. Nothing but
        reading happens here: a click, a key or a step would cancel the spell the client is arming.
        PLAN 0.39: ``before`` = the cursor read just before the slot key. An ellipse that was already there
        (233615: 94/94 "ellipse" at 0.0 s, always fc92) is not this key's ellipse - only a change counts."""
        stale = before if before and self.ctx.cursors.classify(before) == "cast" else None
        reads, seen, start = [], set(), time.time()
        deadline = start + max(0.0, float(getattr(self.account, "aim_wait_sec", 1.8)))
        while True:
            cursor_hash = CursorProbe.current_hash()
            kind = self.ctx.cursors.classify(cursor_hash) or "unknown"
            if cursor_hash not in seen:
                seen.add(cursor_hash)
                reads.append({"at": round(time.time() - start, 2), "hash": cursor_hash,
                              "md5": getattr(CursorProbe, "last_legacy", None), "kind": kind})
            if kind == "cast" and cursor_hash != stale:
                return round(time.time() - start, 2), reads
            if time.time() >= deadline or not self.ctx.running:
                return None, reads
            poll_escape(self.ctx)
            time.sleep(AIM_POLL)

    def _aim_point(self, rect, char, anchor):
        """Where to click once the spell is armed: the lock's newest box, else the nearest other monster.

        PLAN 0.35: the monster walks on while the spell arms, and it may well die in that second - the spell is
        still in hand then, so spend it on the closest neighbour instead of cancelling."""
        if self.targeting is None:
            return anchor
        updated = self.targeting.track_current(rect, anchor, char=char)
        if updated is not None:
            return (updated.local_x, updated.local_y)
        others = [(x, y) for x, y in self.targeting.last_monsters
                  if not in_self((x, y), char)]
        if not others:
            return None
        return min(others, key=lambda p: math.hypot(p[0] - char[0], p[1] - char[1]))

    def _cast_at_target(self, key, rect, char, anchor, mp_before=None):
        """Use the spell on the locked monster, in the order the client wants (AccountSettings.cast_order).

        PLAN 0.35: key_click (the default) presses the slot key - after switching hotbar page - waits up to
        AccountSettings.aim_wait_sec for the aiming ellipse, then clicks the monster's newest box. The ellipse
        is no longer a condition: without it the click is a plain hand attack, so it costs nothing. A lock that
        died while the spell armed hands it to the nearest neighbour; nothing near = right-click to cancel.
        hover_key_click hovers the body first; click_key clicks to select and presses the key after. The order
        stays a setting (targeting flips it after SPELL_FAIL_STRIKES chat failures)."""
        setting = self.account.attack(key)
        self._end_attack("spell")
        time.sleep(0.05)

        target = self.targeting.reacquire_near(rect, char, anchor) if self.targeting else None
        if target is None:
            self.log(f"no nameplate for {key}, skipping this beat")
            self._skipped["no_nameplate"] = self._skipped.get("no_nameplate", 0) + 1
            return anchor, False, None

        # rc13.11.44: the drop is in the bot's px (the virtual frame scales it on the way out)
        screen_x, screen_y = rect.to_screen(target.local_x, target.local_y + NAMEPLATE_BODY_DROP)
        order = self.account.cast_order
        # PLAN 1.2c: standing still, a click on the monster before the key would walk to it -> key first.
        still = self._shoot_only()
        if still and order == "click_key":
            order = "key_click"
        reads, aim_delay = [], None
        before = CursorProbe.current_hash()
        # PLAN 1.10: our own ellipse is not the stuck one (targeting._note_cast_stuck)
        self.ctx.state["casting_until"] = time.time() + float(getattr(self.account, "aim_wait_sec", 1.8)) + 1.0
        if order == "click_key":
            self.input.click_at(screen_x, screen_y)
            time.sleep(0.05)
            self.ctx.press_slot(setting.page, key)
        else:
            if order == "hover_key_click":
                self.input.move(screen_x, screen_y)
                time.sleep(0.02)
            self.ctx.press_slot(setting.page, key)
            aim_delay, reads = self._wait_aim_cursor(before)
            point = self._aim_point(rect, char, anchor)
            if point is None:
                # An armed spell with nothing left to throw it at: right-click cancels it (ESC is the stop key).
                self.input.click_right()
                self.log(f"skill {key}: the target died while the spell armed and nothing else is near, "
                         f"cancelled with a right click (ellipse after {aim_delay}s)")
                self._skipped["no_target_left"] = self._skipped.get("no_target_left", 0) + 1
                self._record_cast(key, setting, order, None, rect, mp_before, aim_delay, reads,
                                  ok=False, reason="no_target_left", before=before)
                return anchor, False, None
            # PLAN 0.39: a box centre is the body already; the nameplate drop put the click (and the hold after
            # it) on the ground - 233615: 15 fights "lost" with the ground cursor right after a spell.
            screen_x, screen_y = rect.to_screen(point[0], point[1])
            target = types.SimpleNamespace(local=(int(point[0]), int(point[1])),
                                           local_x=int(point[0]), local_y=int(point[1]))
            if aim_delay is None and still:
                # PLAN 1.2c: no ellipse = the spell did not arm; a click now is a walk toward the monster.
                self.input.click_right()
                self.log(f"skill {key}: no aiming ellipse, not clicking (stay put)")
                self._skipped["no_ellipse"] = self._skipped.get("no_ellipse", 0) + 1
                self._record_cast(key, setting, order, None, rect, mp_before, aim_delay, reads,
                                  ok=False, reason="no_ellipse", before=before)
                return anchor, False, None
            if aim_delay is None:
                wait_for = float(getattr(self.account, "aim_wait_sec", 1.8))
                self.log(f"skill {key}: no aiming ellipse within {wait_for:.1f}s, clicking anyway")
            self.input.click_at(screen_x, screen_y)
        now = time.time()
        self._slot_used[key] = now
        self._spells += 1
        self.log(f"skill {setting.page}+{key} ({order}) on {target.local}"
                 + (f", ellipse after {aim_delay}s" if aim_delay is not None else ""))
        self._record_cast(key, setting, order, target, rect, mp_before, aim_delay, reads, before=before)
        return (target.local_x, target.local_y), True, (screen_x, screen_y)

    def _record_cast(self, key, setting, order, target, rect, mp_before, aim_delay, reads,
                     ok=True, reason=None, before=None):
        """One spell_cast event. PLAN 0.35: aim_delay_s = slot key -> ellipse, so analyze_records can average
        it and the "aim wait" default can be tuned; cursor_after_key holds every picture seen while waiting.
        PLAN 0.39: MP read right after the click never moved (93/94 equal); the cost comes MP_SETTLE later as a
        spell_mp event (engage)."""
        if ok:
            self._mp_pending = (time.time(), key, mp_before)
        bump(self.ctx, "spell_cast" if ok else "spell_no_cast")  # PLAN 4.1
        rec = getattr(self.ctx, "recorder", None)
        if rec is None:
            return
        rec.count("spell_cast" if ok else "spell_no_target")
        if ok:
            rec.count(f"spell_{key}")
        if aim_delay is None:
            rec.count("spell_no_ellipse")
        rec.event("spell_cast", ok=ok, reason=reason, key=key, page=setting.page, skill_id=setting.skill_id,
                  order=order, target=list(target.local) if target is not None else None,
                  mp_before=mp_before, aim_delay_s=aim_delay, cursor_before_key=before,
                  cursor_after_key=reads, fight_sec=round(time.time() - self._fight_start, 1),
                  why=self._cast_why)  # PLAN 1.9: mp_high / danger / crowd / out_of_reach / mp_unread

    def _check_mp_pending(self, rect):
        """PLAN 0.39: MP_SETTLE after a cast, read MP once more: what the spell really cost."""
        pending = self._mp_pending
        if pending is None or time.time() - pending[0] < MP_SETTLE:
            return
        self._mp_pending = None
        rec = getattr(self.ctx, "recorder", None)
        if rec is not None:
            rec.event("spell_mp", key=pending[1], mp_before=pending[2], mp_after=self.ctx.read_mp(rect),
                      after_s=round(time.time() - pending[0], 1))

    def _finisher(self, outcome, source, anchor):
        """rc12.3: who killed it - "self" (our chat kill line), "team" (no line of ours, a party member stands
        by the monster's last spot: vision/party_bars), "none" (it did not die / we left it) or "unknown"."""
        if source == "chat":
            return "self"
        if outcome not in KILL_OUTCOMES and outcome not in ("gone", "gone_hit", "vanished"):
            return "none"
        if anchor is None:
            return "unknown"
        try:
            team = party_bars.members(self._grab(self.ctx.rect()), self.ctx.state.get("char"))
        except Exception:
            team = []
        near = any(math.hypot(x - anchor[0], y - anchor[1]) <= TEAM_PX for x, y in team)
        return "team" if near else "unknown"

    def _reset_clicks(self, now):
        self._end_attack("new_fight")
        self._hold_t = self._hold_check_t = now
        self._hold_frame, self._hold_prev, self._hold_drifts = None, None, 0
        self._probe_t, self._probe_ground, self._key_seen, self._cast_key = 0.0, 0, None, None
        self._probe_to, self._ground_t, self._ground_at = None, None, None
        self._lock_hist, self._reanchor_t = [], 0.0
        self._exp.reset()
        self._beats, self._kept_said = 0, False
        self._name_reject = None  # rc13.10.2

    def _chat_drop(self, rect):
        """rc13.7: where an attack drag lets go - scan.chat_drop_x / _y (px at 1280x960) in the chat text."""
        scan = self.account.scan
        return rect.to_screen(scan.chat_drop_x * rect.w / 1280.0, scan.chat_drop_y * rect.h / 960.0)

    def _on_player(self, p):
        """rc13.11.11 B1: targeting.on_player (test doubles without it: never)."""
        f = getattr(self.targeting, "on_player", None)
        return f(p) if callable(f) else None

    def _ring_pre(self, target, ring):
        """rc13.11.2: the attack cursor the ring sweep read on this very target (ring_probe state["ring_now"])."""
        pre = self.ctx.state.pop("ring_now", None)
        self._follows = 0
        return pre[1] if ring and pre and tuple(pre[0]) == tuple(target.local) else None

    def _ring_follow(self, rect, anchor):
        """rc13.11.2: the ring target left its spot - one read on each point around it. -> (point, cursor) or None."""
        if self._follows >= RING_FOLLOW_MAX:
            return None
        self._follows += 1
        settle = self.account.scan.hover_settle
        for r in RING_FOLLOW_RADII:
            for i in range(8):
                a = 2 * math.pi * i / 8
                p = (int(anchor[0] + r * math.cos(a)), int(anchor[1] + r * math.sin(a)))
                if self._on_player(p):
                    continue
                self.input.move(*rect.to_screen(*p))
                time.sleep(settle)
                cursor = CursorProbe.current_hash()
                if self.ctx.cursors.is_attack(cursor):
                    self._event("ring_follow", dist=r, to=list(p), **{"from": list(anchor)})
                    return p, cursor
        return None

    def _ring_chase(self, rect, anchor):
        """rc13.11.2: follow the ring target and drag it there at once -> the new anchor or None."""
        hit = self._ring_follow(rect, anchor)
        if hit is None:
            return None
        point, cursor = hit
        self._end_attack("ring_follow")
        self._drag_to_chat(*rect.to_screen(*point), why="ring_follow", cursor=cursor)
        self._note_lock(point)
        return point

    def _drag_to_chat(self, screen_x, screen_y, why="first", cursor=None):
        """rc13.7 (customer, checked by hand): press on the monster, keep the button down, drag into the chat text
        and let go there - the character attacks that monster until it dies, bow and sword alike (clicking again
        and again stutters; 225134: 17 one-click fights capped at 25 s with no damage). The attack cursor is read
        first (a press on the ground walks). Already dragged on this lock = nothing (the game follows it).
        -> True when the drag went out."""
        if self._dragged is not None:
            return False
        t0 = time.time()
        rect = self.ctx.rect()
        # rc13.11.41 Q: a guarding sword's lock was proven by its hover (the attack cursor + targeting._not_target's name
        # check on a body) - its drags go out
        who = None if self._guard() else self._on_player(_local(rect, screen_x, screen_y))
        if who:  # rc13.11.11 B1: the attack cursor shows on players too - never drag one
            self._skipped["player"] = self._skipped.get("player", 0) + 1
            self._event("player_skip", who=who, point=[int(v) for v in _local(rect, screen_x, screen_y)], why=why)
            return False
        fresh = self._fresh(_local(rect, screen_x, screen_y)) if cursor is None else None
        self.input.move(screen_x, screen_y)
        if fresh and not self._bow():
            cursor = fresh  # rc13.11.8 B5: proven by the probe a moment ago (name gate included)
        elif cursor is None:  # rc13.11.9 B4: a bow reads it again - a press on the ground walks (5 brakes in 155800)  # rc13.11.2: given = read on this very point a moment ago (ring), no second read
            time.sleep(HOLD_MOVE_SETTLE)
            cursor = CursorProbe.current_hash()
        forced = getattr(self.targeting, "force_drag", None)
        force = (not self._bow() and not self.ctx.cursors.is_attack(cursor) and isinstance(forced, tuple) and time.time() - forced[1] <= 1.0
                 and math.dist(_local(rect, screen_x, screen_y), forced[0][:2]) <= CONFIRM_FRESH_PX)
        if force:  # rc13.11.10 item 1: a box under our feet while HP falls - dragged without the attack cursor
            self.targeting.force_drag = None
            self._event("force_drag", target=list(forced[0]))
        if not force and not self.ctx.cursors.is_attack(cursor):  # a press on the ground is a walk (rc12.5)
            self._skipped["sword_gone"] = self._skipped.get("sword_gone", 0) + 1
            lp = getattr(self.targeting, "last_phase", None)
            if why == "first" and isinstance(lp, dict) and lp.get("why") == "fresh":
                # rc13.11.33 B3: a next box taken without a hover is no monster (a member, scenery) - this spot is a
                # miss and the fight ends at once (engage: no_sword_lock), the next box is hovered
                pt = _local(rect, screen_x, screen_y)
                if hasattr(self.targeting, "_note_miss"):
                    self.targeting._note_miss(pt)
                self._fresh_fail = True
            return False
        gate = getattr(self.targeting, "name_gate", None)
        # rc13.11.8: a fresh proof passed the gate already - again only when a Safety zone label was read lately
        zone = getattr(self.targeting, "_zone_reads", None)
        # (or not read twice yet: the hunt's first drag; outside a strict zone name_gate returns at once)
        maybe_safe = (self.ctx.state.get("safety_zone") or not isinstance(zone, list)
                      or len(zone) < _tg.SAFETY_READS or "safety" in zone)
        if callable(gate) and (not fresh or maybe_safe):  # rc13.10.2: a strict_names zone drags only on a listed monster's name
            rect = self.ctx.rect()
            why_not = gate(_local(rect, screen_x, screen_y), rect)
            if why_not:
                self._skipped["name_reject"] = self._skipped.get("name_reject", 0) + 1
                self._name_reject = why_not
                return False
        w = weapon.note(self.ctx, cursor)
        self._cursor_last = "attack"
        rect = self.ctx.rect()
        drop = self._chat_drop(rect)
        fast = bool(getattr(self.account.scan, "drag_fast", False))
        n, move_sec = (DRAG_FAST_STEPS, DRAG_FAST_SEC) if fast else (DRAG_STEPS, DRAG_MOVE_SEC)
        self.input.hold_left()
        time.sleep(DRAG_FAST_DOWN if fast else HOLD_DOWN_SETTLE)
        for i in range(1, n + 1):  # small steps, move_sec in all: the client sees a drag
            self.input.move(round(screen_x + (drop[0] - screen_x) * i / n),
                            round(screen_y + (drop[1] - screen_y) * i / n))
            time.sleep(move_sec / n)
        self.input.release_left()
        if self.targeting is not None:
            self.targeting.confirmed = None
        self._dragged, self._hold_t = (screen_x, screen_y), time.time()
        char = self.ctx.char_pos(rect)
        self._drag_d = iso_dist(_local(rect, screen_x, screen_y), char) if char else None  # rc13.10
        self._drag_dir = reach_dir(_local(rect, screen_x, screen_y), char) if char else "h"  # rc13.10.4
        self._drag_vec = tuple(v - c for v, c in zip(_local(rect, screen_x, screen_y), char)) if char else None  # rc13.11.8
        self._hold_frame, self._hold_prev, self._hold_check_t, self._hold_drifts = None, None, self._hold_t, 0
        self._probe_t, self._probe_ground, self._probe_miss_t = self._hold_t, 0, None
        self._probe_to, self._ground_t, self._ground_at = None, None, None
        self._lock_hist, self._reanchor_t = [], 0.0
        self._alive_t = self._hold_t  # the attack cursor was read on it right before the press
        self._self().reset(self._hold_t)  # rc13.10: idle counts from this drag
        self._key_seen = self._last_key()
        self._clicks += 1
        if why != "first":
            self._skipped[f"redrag_{why}"] = self._skipped.get(f"redrag_{why}", 0) + 1
        kind = getattr(self.account, "weapon_kind", None)
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count("drags")
        ms = round(1000 * (time.time() - t0))
        self._event("drag_chat", target=list(_local(rect, screen_x, screen_y)), dist=round(self._dist or 0),
                    weapon=w or (kind() if callable(kind) else None), why=why, ms_total=ms, fast=fast,
                    fresh=bool(fresh))
        self._engage_phase(why, ms, t0)
        return True

    def _bow(self):
        kind = getattr(self.account, "weapon_kind", None)
        return kind() == "bow" if callable(kind) else getattr(self.character, "key", None) == "elf"

    def _fresh(self, local):
        """rc13.11.8 B5: the attack cursor hash the probe / quick_next read on ``local`` under CONFIRM_FRESH_SEC ago."""
        c = getattr(self.targeting, "confirmed", None)
        if isinstance(c, tuple) and time.time() - c[1] <= CONFIRM_FRESH_SEC and math.hypot(
                local[0] - c[0][0], local[1] - c[0][1]) <= CONFIRM_FRESH_PX:
            return c[2]
        return None

    def _engage_phase(self, why, drag_ms, drag_t0=None):
        """rc13.11.8 B5: the first drag on a new lock - event engage_phase {detect_ms, probe_ms, drag_ms, engage_ms
        (from the grab of the detection the pick came from), switch_ms (from a switch decision), via}.
        rc13.11.9 B1: + wait_ms (the picture's age when the pick started), pick_ms (= detect_ms), hover_ms (= probe_ms),
        settle_ms (pick done -> button down): wait + pick + hover + settle + drag = engage_ms."""
        tg = self.targeting
        phase = getattr(tg, "last_phase", None)
        if why not in ("first", "ring_now") or not isinstance(phase, dict):
            return
        tg.last_phase = None
        sw, self._switch_t = getattr(self, "_switch_t", None), None
        ms = lambda a, b: round(1000 * max(0.0, b - a)) if a is not None and b is not None else None  # noqa: E731
        frame_t, start_t, end_t = phase.get("frame_t"), phase.get("start_t"), phase.get("end_t")
        self._event("engage_phase", detect_ms=phase.get("detect_ms"), probe_ms=phase.get("probe_ms"), drag_ms=drag_ms,
                    engage_ms=round(1000 * max(0.0, time.time() - frame_t)) if frame_t else None,
                    switch_ms=round(1000 * (time.perf_counter() - sw)) if sw is not None else None,
                    via=phase.get("why"), wait_ms=ms(frame_t, start_t), pick_ms=phase.get("detect_ms"),
                    hover_ms=phase.get("probe_ms"), settle_ms=ms(end_t, drag_t0))

    def _end_attack(self, why):
        """rc13.7: the fight with this lock is over (the button is already up after a drag; up again for safety)."""
        self.input.release_left()
        if getattr(self, "_dragged", None) is not None:
            self._dragged, self._last_release = None, why

    def _rearm(self, screen_x, screen_y, why="key"):
        """rc13.7: a key after the drop leaves the attack running (checked by hand: F5 goes out, the character goes
        on hitting) - nothing to redo; a lock never dragged yet is dragged now."""
        self._drag_to_chat(screen_x, screen_y, why=why)

    def _last_key(self):
        key = getattr(self.input, "last_key", None)
        return key if isinstance(key, tuple) else None

    def _sync_hold(self):
        """rc13.7: a key pressed since the drag (heal / potion / buff) -> the next hover_probe says whether the
        attack went on (event cast_after_drop {key, ok})."""
        key = self._last_key()
        if self._dragged is not None and key is not None and key != self._key_seen:
            self._key_seen, self._cast_key = key, key[0]
            self._recast = key  # rc13.11.9 A2: the key stopped the game's attack - drag again at once

    def _probe(self, rect, anchor, now):
        """rc13.7 hover_probe: every PROBE_SEC after the drag the mouse visits the lock's newest box (no click, no
        button - checked by hand: the attack goes on) and goes back to the chat drop. -> "attack" / "corpse" /
        "gone" (rc13.8: _ground_check saw ground on every point, no box, GONE_HOLD_SEC long) / None
        (not due, aiming, ground once)."""
        if self._dragged is None or now - self._probe_t < PROBE_SEC:
            return None
        gap = now - self._probe_t
        self._probe_t = now
        t0 = time.time()
        self._probe_gaps = (getattr(self, "_probe_gaps", [])[-99:]) + [gap]
        self.ctx.state["probe_gaps"] = self._probe_gaps  # rc13.8: detect_stats probe_interval_ms
        kind = self._probe_at(rect, anchor)
        if kind == "ground":
            kind = self._ground_check(rect, anchor, now)
        else:
            self._ground_t = None
        self.input.move(*self._chat_drop(rect))
        self._probe_miss_t = now if kind not in ("attack", "corpse") else None  # rc13.11.33 C1: no attack at the lock
        self._event("hover_probe", cursor=kind, ms=round(1000 * (time.time() - t0)))
        if self._cast_key is not None and kind in ("attack", "corpse", "ground"):
            self._event("cast_after_drop", key=self._cast_key, ok=kind != "ground")
            self._cast_key = None
        if kind == "ground":
            self._probe_ground += 1
            return "gone"  # rc13.8: _ground_check already held it GONE_HOLD_SEC with nothing alive anywhere
        self._probe_ground = 0
        if kind == "attack":
            self._alive_t = now
        return kind if kind in ("attack", "corpse") else None

    def _ground_check(self, rect, anchor, now):
        """rc13.8: the probe read ground - is the monster really gone, or did it walk?

        Runs the near detector on the crop around the anchor (REANCHOR_CROP @ REANCHOR_SIZE); a box within
        REANCHOR_PX becomes the new anchor (event ``reanchor``) and is probed at once. The old anchor and the
        point the lock was heading for are probed too. -> "attack" / "corpse" (alive / dead), "alive" (a box is
        there), None (not sure yet) or "ground" (nothing anywhere for GONE_HOLD_SEC)."""
        px = CLUSTER_REANCHOR_PX if getattr(self, "_cluster", False) else REANCHOR_PX
        moved = self._box_near(anchor, px) or self._reanchor(rect, anchor, px)
        points = ([moved] if moved is not None else []) + [anchor]
        ahead = self._ahead(anchor)
        if ahead is not None:
            points.append(ahead)
        for p in points:
            if p is anchor:
                continue  # just read
            kind = self._probe_at(rect, p)
            if kind in ("attack", "corpse"):
                self._ground_t = None
                return kind
        if self._ground_t is None:
            self._ground_t, self._ground_at = now, moved or anchor
        if moved is None:
            return "ground" if now - self._ground_t >= GONE_HOLD_SEC else None
        if math.hypot(moved[0] - self._ground_at[0], moved[1] - self._ground_at[1]) >= LOCK_SPEED_PX:
            self._ground_t, self._ground_at = now, moved  # it walked: alive, the hold starts again
            return "alive"
        if now - self._ground_t >= GONE_STUCK_SEC:
            return "ground"  # GONE_STUCK_SEC of ground on a box that never moved: a corpse still drawn
        return "alive"  # it is there, the cursor just missed it: keep fighting

    def _group_threat(self, anchor):
        """rc13.10: the lock stood within tank.THREAT_STEPS of a party member (knight only)."""
        tg = self.targeting
        group = tg.group() if tg is not None and hasattr(tg, "group") and tg.tank() else None
        return bool(group) and min(tank.steps(anchor, g) for g in group) <= tank.THREAT_STEPS

    def _self(self):
        """rc13.10: the SelfActive reader of this hunt (its calibration lives across fights)."""
        sa = self.ctx.state.get("self_active")
        if not isinstance(sa, SelfActive):
            sa = self.ctx.state["self_active"] = SelfActive()
        return sa

    def _crowd_n(self, char):
        """Boxes within CLUSTER_PX of us or of the leader on screen (its feet, under the crown)."""
        body = getattr(self.targeting, "leader_body", None)
        crown = body() if callable(body) else None
        pts = [p for p in (getattr(self.targeting, "last_monsters", None) or ())]
        return sum(1 for p in pts if math.hypot(p[0] - char[0], p[1] - char[1]) <= CLUSTER_PX
                   or (crown and math.hypot(p[0] - crown[0], p[1] - crown[1]) <= CLUSTER_PX))

    def _damage_sign(self, now):
        """rc13.11.30: in melee under the attack cursor - our sprite swung within DAMAGE_ACTIVE_SEC (the cursor alone while
        SelfActive is not calibrated)."""
        sa = self.ctx.state.get("self_active")
        if not isinstance(sa, SelfActive) or not sa.calibrated():
            return True
        swing = getattr(sa, "last_swing", None)  # a re-drag resets last_active: only a read swing is damage
        return swing is not None and now - swing <= DAMAGE_ACTIVE_SEC

    def _keep_attacking(self, rect, char, anchor, now):
        """rc13.10: after the drag - our sprite still SELF_IDLE_SEC, or CLUSTER_CAP_SEC in a crowd without a kill =
        attack_refresh. -> the anchor (a new one when the drag went to another box)."""
        sa = self._self()
        change = sa.read(self._grab(rect), char, now, since_drag=now - self._hold_t)
        rec = getattr(self.ctx, "recorder", None)
        if change is not None:
            self._still_n = 0 if sa.last_active == now else getattr(self, "_still_n", 0) + 1
        if change is not None and getattr(self, "_still_proof", False):  # rc13.11.41 N: see STILL_PROOF_SEC
            note_still(self.ctx, sa, sa.last_active == now, getattr(self.account.scan, "swing_false_pct", 50))
        if rec and change is not None:
            rec.count("self_reads")
            rec.count("self_active_reads", 1 if sa.last_active == now else 0)
        if not self._cluster and self._crowd_n(char) >= CLUSTER_N:
            self._cluster = True
            if rec:
                rec.count("cluster_fights")
        idle = sa.idle_s(now)
        still = getattr(self, "_still_n", SELF_STILL_READS)
        if self._guard():  # rc13.11.45 D: read for the summary only - engage's no-progress clock renews the order
            return anchor
        why = ("self_idle" if sa.calibrated() and ((still >= 1 and idle >= SELF_IDLE_SEC)
                                                   or (still >= SELF_STILL_READS and idle >= SELF_IDLE_EARLY_SEC))
               else "cluster_cap" if self._cluster and now - self._refresh_t >= CLUSTER_CAP_SEC else None)
        if why is None or now - self._refresh_t < SELF_IDLE_EARLY_SEC:
            return anchor
        return self._attack_refresh(rect, char, anchor, idle, why)

    def _attack_refresh(self, rect, char, anchor, idle, why):
        """Drag again: the lock if it still shows the attack cursor, else the nearest box (by us) that does."""
        self._refresh_t = time.time()
        others = sorted((tuple(map(int, p)) for p in (getattr(self.targeting, "last_monsters", None) or ())
                         if not in_self(p, char) and math.hypot(p[0] - anchor[0], p[1] - anchor[1]) > PROBE_NEAR_PX),
                        key=lambda p: math.hypot(p[0] - char[0], p[1] - char[1]))
        was = self._dragged
        if self._kill_first():
            others = []  # rc13.11.29 D / F: a hand class drags its own lock again, never another box
        for p in [tuple(anchor)] + others[:2]:
            self._dragged = None
            if self._drag_to_chat(*rect.to_screen(*p), why="refresh"):
                same = p == tuple(anchor)
                self._event("attack_refresh", idle_s=round(idle, 1), dist=round(math.hypot(p[0] - char[0],
                                                                                          p[1] - char[1])),
                            same_target=same, why=why, refresh_gap_ms=round(1000 * idle))  # rc13.11.9 B3
                rec = getattr(self.ctx, "recorder", None)
                if rec:
                    rec.count("attack_refresh")
                if not same:
                    self._lock_hist = []
                return p
        self._dragged = was
        return anchor

    def _box_near(self, anchor, px):
        """rc13.8: the nearest box of the newest detection within ``px`` of the anchor (free: no inference)."""
        near = [p for p in (getattr(self.targeting, "last_monsters", None) or ())
                if math.hypot(p[0] - anchor[0], p[1] - anchor[1]) <= px]
        if not near:
            return None
        to = min(near, key=lambda p: math.hypot(p[0] - anchor[0], p[1] - anchor[1]))
        to = (int(to[0]), int(to[1]))
        if math.hypot(to[0] - anchor[0], to[1] - anchor[1]) >= LOCK_SPEED_PX:
            self._probe_to = to  # it walked: the fight's anchor follows
        return to

    def _reanchor(self, rect, anchor, radius=REANCHOR_PX):
        """rc13.8: the nearest box within REANCHOR_PX of the anchor, from one crop detect around it. The fight's
        anchor follows it (``_probe_to``, picked up by the engage loop). At most once per REANCHOR_EVERY s: the
        crop costs ~80 ms on the game PC, and the probe pace comes first."""
        pts = self._crop_detect(rect, anchor, radius)
        if not pts:
            return None
        to = min(pts, key=lambda p: math.hypot(p[0] - anchor[0], p[1] - anchor[1]))
        px = math.hypot(to[0] - anchor[0], to[1] - anchor[1])
        if px < LOCK_SPEED_PX:
            return None  # the same spot: nothing to follow
        to = (int(to[0]), int(to[1]))
        self._probe_to = to
        self._event("reanchor", **{"from": [int(anchor[0]), int(anchor[1])], "to": list(to), "px": round(px)})
        return to

    def _crop_detect(self, rect, center, radius, every=REANCHOR_EVERY):
        """One near-detector crop (REANCHOR_CROP @ REANCHOR_SIZE) around ``center`` -> the box centres within ``radius``
        ([] none, None not run: under ``every`` s since the last one / no frame). rc13.11.9: shared by the reanchor and
        the near scan around us (every NEAR_SCAN_SEC, its own clock)."""
        now = time.time()
        attr = "_reanchor_t" if every else "_crop_near_t"
        if now - getattr(self, attr, -1e9) < (every or NEAR_SCAN_SEC):
            return None
        setattr(self, attr, now)
        frame = self._grab(rect)
        if frame is None:
            return None
        tg = self.targeting
        map_key = (tg._hunt_map_key() if hasattr(tg, "_hunt_map_key") else getattr(self.account, "hunt_map", None))
        size = REANCHOR_SIZE if yolox_mobs.model_path(map_key, REANCHOR_SIZE) else yolox_mobs.NEAR_SIZE
        try:
            pts = yolox_mobs.detect_near(frame, center[0], center[1], conf=self.account.scan.near_conf or None,
                                         map_key=map_key, size=size, crop=REANCHOR_CROP, radius=radius)
        except Exception:
            return None
        return [p for p in pts if math.hypot(p[0] - center[0], p[1] - center[1]) <= radius]

    def _ahead(self, anchor):
        """rc13.8: where the lock was heading, from the last two box positions."""
        hist = getattr(self, "_lock_hist", None) or []
        if len(hist) < 2:
            return None
        dx, dy = anchor[0] - hist[-2][0], anchor[1] - hist[-2][1]
        if not (LOCK_SPEED_PX <= math.hypot(dx, dy) <= REANCHOR_PX):
            return None
        return (int(anchor[0] + dx), int(anchor[1] + dy))

    def _probe_at(self, rect, point):
        self.input.move(*rect.to_screen(*point))
        time.sleep(HOLD_MOVE_SETTLE)
        kind = probe_kind(self.ctx.cursors, CursorProbe.current_hash())
        self._cursor_last = kind
        return kind

    def _exp_tick(self, rect, anchor, now):
        """rc13.7: the HUD EXP % changed (ours or a party member's kill) - a kill unless a probe right now still
        sees the attack cursor on the lock (someone else's kill)."""
        if self._dragged is not None and now - self._probe_t >= PROBE_SEC:
            return False  # rc13.8: a probe is due - it comes first, the EXP crop costs a grab
        if not self._exp.observe(self._exp_crop(rect)):
            return False
        self._event("exp_tick")
        if self._dragged is None:
            return False
        self._probe_t = 0.0
        alive = self._probe(rect, anchor, now) == "attack"
        self._exp_hit = alive  # rc13.11.38: something died, the sword still shows - order the attack again
        return not alive

    def _exp_crop(self, rect):
        # rc13.11.44: in the virtual frame a crop grabbed alone can sit 1 px off the one cut from the beat picture
        # (a false tick) - the crop always comes from the whole 1280x960 picture there
        box = rect if getattr(rect, "virtual", False) else exp_watch.roi(rect)
        try:
            img = self.ctx.grabber.grab_bgr(box)
        except Exception:
            return None
        if getattr(img, "shape", None) is not None and (box is rect or img.shape[0] > 2 * box.h):
            img = exp_watch.crop(img)  # a grabber that ignores the box (replays) hands the whole client
        return img

    def _hold_walk(self, rect, now, stand=False):
        """rc13.7: after the drag, standing - the picture is read every HOLD_DRIFT_SEC against the previous read
        (``stand``, move_range 0: also against the first frame - a slow walk adds up, rc12.3); RANGE_WALK_READS reads
        in a row >= RANGE_WALK_STEPS = the attack walks us. -> the steps walked, or None."""
        if self._dragged is None or now - self._hold_check_t < HOLD_DRIFT_SEC:
            return None
        self._hold_check_t = now
        frame = self._grab(rect)
        if self._hold_frame is None:
            self._hold_frame = self._hold_prev = frame
            return None
        walked = self._walked(self._hold_prev, frame)
        if stand and frame is not None:
            walked = max(walked or 0.0, self._walked(self._hold_frame, frame) or 0.0)
        self._hold_prev = frame
        self._hold_drifts = self._hold_drifts + 1 if walked is not None and walked >= RANGE_WALK_STEPS else 0
        return walked if self._hold_drifts >= RANGE_WALK_READS else None

    def _stop_hold_walk(self, rect, char, anchor, walked, ring=False):
        """rc13.7: the attack walked us - a click on our own feet stops the walk, the reach in use drops (rc13.6
        rule), the spot is banned HOLD_WALK_BAN_SEC. Events hold_walk + range_walk."""
        self._end_attack("walk")
        self.input.click_at(*rect.to_screen(*char))
        self.ctx.note_walk(char, anchor, rect, steps=walked, reason="brake")
        self.ctx.state["go_home"] = True
        self.targeting.block(anchor, ttl=HOLD_WALK_BAN_SEC)
        self._event("hold_walk", steps=round(walked, 1), dist=round(self._dist or 0))
        self._event("range_walk", dist=round(self._dist or 0), drift_steps=round(walked, 1), reads=self._hold_drifts,
                    attack_range=self.targeting.attack_steps(), ring=ring)
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count("hold_walks")
        self._learn_reach(self._dist, point=anchor, char=char, attack=True)
        self._note_drift(self._dist, ring)

    def _buff_in_fight(self, rect):
        """rc13.5: a buff due during a fight goes out now (one press, <= CAST_GAP_SEC); rc13.7: the press let the
        button go (InputController.press), the caller holds the lock again."""
        tick = getattr(self.buff, "tick_fight", None)
        if callable(tick) and tick(rect):
            return True
        return False

    def _note_lock(self, local_xy):
        # rc13.8: the last two box positions give the direction the lock walks (_ahead)
        hist = getattr(self, "_lock_hist", None)
        if hist is None:
            hist = self._lock_hist = []
        if not hist or math.hypot(local_xy[0] - hist[-1][0], local_xy[1] - hist[-1][1]) >= 1:
            hist.append((int(local_xy[0]), int(local_xy[1])))
            del hist[:-2]
        if self.targeting is not None:
            self.targeting.note_lock(local_xy)

    def _clear_lock(self):
        if self.targeting is not None:
            self.targeting.clear_lock()

    def _scan_figures(self):
        if self.targeting is None:
            return []
        figures = getattr(self.targeting, "last_figures", None)
        if not isinstance(figures, (list, tuple)):
            return []
        return list(figures)

    def _detour_if_blocked(self, rect, char, target):
        """Click beside a standing figure on the walk line, then resume the mob."""
        if standing(self.targeting):
            return  # rc13.11.23: no walk round anything while standing by the leader
        blocker = blocking_figure(char, target.local, self._scan_figures())
        if blocker is None:
            return
        waypoint = detour_point(char, target.local, blocker, rect.w, rect.h)
        if waypoint is None:
            return
        self.log(f"figure blocking path, walk around {waypoint}")
        self.input.release_left()
        self.input.click_at(*rect.to_screen(*waypoint))
        time.sleep(DETOUR_SETTLE)

    def _home_steps(self):
        """PLAN 1.10 B8: steps from the hunt start, or None (no targeting / no offset yet)."""
        away = getattr(self.targeting, "steps_from_home", lambda: None)()
        return None if away is None else round(away, 1)

    def _hurt(self):
        return self.health is not None and getattr(self.health, "hp_falling", bool)()

    def _near_hold(self, rect, anchor, char, gone_for, sword=None):
        """PLAN 1.10: True = the box is gone but this fight must go on (see NEAR_HOLD_SEC).

        ``sword`` is the cursor read of this beat when the caller already has one (engage holds the mouse on
        the lock); engage_ranged passes None and the anchor is re-hovered, like the cursor-ring branch."""
        if gone_for >= NEAR_HOLD_SEC:
            return False
        if math.hypot(anchor[0] - char[0], anchor[1] - char[1]) > NEAR_KEEP:
            return False
        if self._hurt():
            return True
        if sword is not None:
            return bool(sword)
        return self._lock_alive(rect)

    def _probe_alive(self, now):
        return now - self._alive_t <= PROBE_ALIVE_SEC

    def _lock_alive(self, rect):
        """rc13.7: the attack cursor still on the lock? After the drag = a recent hover_probe, else one re-hover."""
        if self._dragged is not None:
            return self._probe_alive(time.time())
        return self.targeting is not None and self.targeting.rehover_last(rect) is not None

    def _die_near(self, anchor):
        dies = getattr(self.targeting, "last_dies", None) or []
        return any(math.hypot(x - anchor[0], y - anchor[1]) <= DIE_NEAR_RADIUS for x, y in dies)

    def _tally(self, key, n=1):
        """PLAN 0.31 / 3: kills = kills_chat (one per kill line) + kills_corpse_only (body/cursor, no line)."""
        state = self.ctx.state
        state[key] = state.get(key, 0) + n
        state["kills"] = state.get("kills_chat", 0) + state.get("kills_corpse_only", 0)
        bump(self.ctx, key, n)  # PLAN 4.1
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count(key, n)

    def _finish(self, target, outcome, anchor=None, detail="", lines=1):
        """Leave the fight; record why (kills feed stats, loot and the field log).

        A chat_kill counts its ``lines`` kill lines (a splash can kill two), a body/cursor ending counts 1 until a
        kill line within LATE_KILL_SEC turns it into a chat kill (never 2 for one monster), the rest count 0."""
        if outcome == "vanished" and time.time() - getattr(self, "_hop_t", -1e9) <= HOP_NO_KILL_SEC:
            # rc13.11.33 C1: its box "left" because we refused a far box as a neighbour - no proof it died
            outcome, detail = "gone", (detail + " (after a refused far box)").strip()
        if outcome in KILL_OUTCOMES and anchor is not None and self._group_threat(anchor):
            rec = getattr(self.ctx, "recorder", None)
            if rec:
                rec.count("group_threat_kills")  # rc13.10: a knight killed a monster next to the wizard / elf
        if getattr(self, "_gap", None) is not None:
            self._gap_watch(time.time(), True, end=True)  # rc13.11.9 A5: the fight's last gap closes here
        drag_d, self._drag_d = getattr(self, "_drag_d", None), None
        if self.ctx.state.get("reach_probe") is not None:  # rc13.10.4: a probe that ended before PROBE_STAND_SEC
            if drag_d and outcome in KILL_OUTCOMES:
                self._probe_result(walked=False)
            else:
                self.ctx.state.pop("reach_probe", None)
        if drag_d and outcome in KILL_OUTCOMES:
            self._reach_shot(drag_d, getattr(self, "_drag_dir", "h"))  # rc13.10: it died while we stood
        self._end_attack(outcome)
        if self._kill_first() and anchor is not None:  # rc13.11.29 D
            why = self.__dict__.pop("_left_why", None) or (
                "dead" if outcome in KILL_OUTCOMES else LOCK_LEFT_WHY.get(outcome, outcome))
            self._event("lock_left", why=why, outcome=outcome)
        det = getattr(self.targeting, "detector", None)
        if det is not None and hasattr(det, "kick"):
            det.kick()  # rc13.11.8 B5: the next target's boxes now, not at the next period
        self.last_outcome = outcome
        self._ended_at = time.time()
        seconds = self._ended_at - self._fight_start
        if anchor is not None:
            self.last_anchor = anchor
            self.last_world = self.targeting.world(anchor) if self.targeting is not None else None
        self._clear_lock()
        if outcome in BAN_OUTCOMES and anchor is not None and hasattr(self.targeting, "ban"):
            if outcome == "wall":  # rc13.11.31: scan.wall_ban_sec, not BAN_SEC
                self.targeting.ban(anchor, ttl=self._wall_ban_sec())
            else:
                self.targeting.ban(anchor)  # rc12.7: never the same unreachable spot BAN_SEC
        # PLAN 1.10: we gave up on a monster that stood next to us while something was hitting us - it is still
        # there and the detector has no box for it (001015: the next target sat 149-296 px away). Ring first.
        if outcome in GIVE_UP_NEAR_OUTCOMES and (self._dist or 1e9) <= NEAR_KEEP and self._hurt():
            self.ctx.state["ring_first"] = True
        self._watch_damage(outcome)
        if outcome in LOSS_OUTCOMES and outcome not in ("stopped",):  # rc13.11.33 C4: switch_after_loss_ms
            self.ctx.state["loss"] = (self.__dict__.pop("_loss_t", None) or self._ended_at, outcome)
        if outcome in DEATH_OUTCOMES:
            # rc12.2: when it died = now for a kill line / the corpse cursor, else when its box was last seen
            signal = DEATH_SIGNAL.get(outcome) or self._signal
            died = self._ended_at - (0.0 if outcome in ("chat_kill", "corpse_cursor") else self._box_gone or 0.0)
            self.ctx.state["death"] = (died, signal)
            char = self.ctx.state.get("char")
            # rc13.11.40 M: a guarding sword's next lock is melee_guard's (its marks), never the old next queue
            if self.targeting is not None and anchor is not None and char is not None and not self._guard():
                self.targeting.preselect_next(anchor, char)
        elif outcome in LOSS_OUTCOMES and self.targeting is not None and anchor is not None and not self._guard():
            char = self.ctx.state.get("char")  # rc13.11.33 C: a lost / stuck lock switches to the next box at once too
            if char is not None:
                self.targeting.preselect_next(anchor, char)
        if self.targeting is not None and outcome not in ("stopped", "char_dead", "town") and not self._guard():
            self.targeting.queue_after = (tuple(anchor) if anchor is not None else None, time.time())  # rc13.11.10
        self.ctx.state["fight_until"] = 0.0  # PLAN 0.40: the fight is over now (health may step back at once)
        self.ctx.state["fight_end_t"] = time.monotonic()  # rc13.3: exploration's quiet time before a walk home
        # PLAN 0.35: no return to the home page here - 145650 spent 101 of its 202 page switches on a return
        # that the very next fight undid. session._run goes home once the hunt runs dry (HOME_IDLE_SEC).
        note = f" ({detail})" if detail else ""
        source = "chat" if outcome == "chat_kill" else "corpse" if outcome in CORPSE_OUTCOMES else "none"
        finisher = self._finisher(outcome, source, anchor)
        self._last_source, self._prev_outcome = source, outcome
        if source == "chat":
            self._tally("kills_chat", lines)
        elif source == "corpse":
            self._tally("kills_corpse_only")
        if outcome in KILL_OUTCOMES:
            self.log(f"monster dead ({outcome}){note}")
        else:
            self.log({"lost": "lost target", "cap": f"fight cap {seconds:.0f}s, leaving lock",
                      "gone": "target gone, no kill line", "unreachable": "target unreachable, blacklisted",
                      "no_progress": "no progress, blacklisted", "switch": "closer monster, switching",
                      "wall": "no way on the minimap, blacklisted",
                      "danger": "danger, leaving the fight",
                      "no_spell": "no attack skill enabled, nothing to shoot with",
                      "ring_gone": "cursor ring target gone (no sword any more)",
                      "pulled": "pulled, walking back to the start",
                      "pull_danger": "danger while pulling, walking back to the start",
                      "range_walk": "hand attack walked, out of the attack range",
                      "brake": "the click started a walk, stopped on our own feet",
                      "no_damage_lock": "no sign of damage, lock dropped, spot skipped",
                      "no_sword_lock": "no attack cursor on the lock, dropped, spot skipped",
                      "name_reject": "the name is no monster of this zone, spot skipped 30 s"}
                     .get(outcome, outcome) + note)
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count(f"end_{outcome}")
            rec.event("fight_end", outcome=outcome, detail=detail, seconds=round(seconds, 1),
                      anchor=list(anchor) if anchor is not None else None,
                      dist=round(self._dist) if self._dist is not None else None, melee=self._melee,
                      kill_source=source, box_seen_last_s=self._box_gone, cursor_last=self._cursor_last,
                      spells=self._spells, skipped=dict(self._skipped),
                      # rc12.3: did we attack, who finished it (monsters carry no HP bar: mob_hp stays None)
                      # clicks = drags only; rc13.11.38: + the ground clicks of the walk to it
                      clicks=self._clicks, walk_clicks=getattr(self, "_ground_clicks", 0), mob_hp=None, finisher=finisher,
                      # PLAN 1.10 B8: steps from the hunt start, to see whether the walk home ever happens
                      home_steps=self._home_steps(), cluster=getattr(self, "_cluster", False),
                      hz=round(getattr(self, "_beats", 0) / seconds, 1) if seconds > 0 else None,
                      mob=(detail or None) if outcome == "chat_kill" else None)  # rc13.11.9 B3: kill time by monster
            rec.fight(outcome, seconds, outcome in KILL_OUTCOMES)
            if getattr(self, "_beats", 0) and seconds > 0:  # rc13.7: summary fight_hz
                rec.count("fight_beats", self._beats)
                rec.count("fight_ms", round(1000 * seconds))
            if self._clicks:  # rc13.3: summary clicks_per_min / clicks_per_kill (rc13.7: drags)
                rec.count("hand_clicks", self._clicks)
                rec.count("hold_fights")  # rc13.7: summary hold_kill_pct (fights with a drag)
                if outcome in KILL_OUTCOMES:
                    rec.count("kill_clicks", self._clicks)
                    rec.count("hold_kill_fights")
            if hasattr(rec, "credit"):  # test doubles carry no credit counter
                rec.credit(attacked=bool(self._clicks or self._spells), finisher=finisher)
            if outcome in KILL_OUTCOMES:
                # PLAN 1.6: how long a kill takes with spells against bare hands.
                rec.timing("kill_sec_spell" if self._spells else "kill_sec_hand", seconds)
        return target

    def _kill_lines(self, during=True):
        """New kill lines that belong to the fight under way; the others are counted here (PLAN 0.31 / 3).

        A line within LATE_KILL_SEC of the end of a fight that had no kill line belongs to that fight (the bot left
        before the line came): the first one turns its body/cursor kill into a chat kill (counted once), the
        others / a non-kill ending count +1 each. A line older than that (seen while wandering) counts +1.
        ``during`` False (fight start): no line belongs to the new fight yet."""
        lines = self.targeting.pop_kills() if self.targeting is not None else []
        mine = []
        for t, name in lines:
            late = bool(self._prev_outcome) and t - self._ended_at <= LATE_KILL_SEC and self._last_source != "chat"
            if during and not late and t >= self._fight_start:
                mine.append((t, name))
                continue
            if late and self._last_source == "corpse":
                self._tally("kills_corpse_only", -1)
            self._tally("kills_chat")
            what = f"previous fight ({self._prev_outcome})" if late else "no fight"
            self.log(f"kill line {name} -> {what}")
            rec = getattr(self.ctx, "recorder", None)
            if rec:
                rec.count("late_chat_kill" if late else "chat_kill_outside")
                rec.event("kill_line", name=name, fight=self._prev_outcome if late else None)
            if late:
                self._last_source = "chat"
            kill_name(self.ctx, name)  # PLAN 4.1
        return mine

    def on_stop(self):
        self._kill_lines()  # lines of the last fight still waiting

    def _chat_readable(self):
        watch = getattr(self.targeting, "kill_watch", None)
        return watch is not None and watch.readable

    def _try_detour(self, rect, anchor):
        """No progress toward the lock: walk to the minimap gap once. True when it clicked."""
        if standing(self.targeting):
            return False  # rc13.11.23
        kind, waypoint = self.targeting.route(anchor) if self.targeting is not None else (None, None)
        if kind != "detour":
            return False
        self.log(f"no progress, minimap way round via {waypoint}")
        self._end_attack("detour")
        self.input.click_at(*rect.to_screen(*waypoint))
        self.ctx.note_walk(self.ctx.char_pos(rect), waypoint, rect, reason="detour")  # PLAN 1.10 B8
        self.ctx.sleep(DETOUR_WALK)
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count("detour_minimap")
        return True

    def _sidestep(self, rect, char, anchor):
        """One step across the char->monster line (grass / a trunk in the way), then hit again (PLAN 0.28)."""
        if standing(self.targeting):
            return  # rc13.11.23
        dx, dy = anchor[0] - char[0], anchor[1] - char[1]
        n = math.hypot(dx, dy) or 1.0
        sides = [(int(char[0] - dy / n * SIDESTEP_PX), int(char[1] + dx / n * SIDESTEP_PX)),
                 (int(char[0] + dy / n * SIDESTEP_PX), int(char[1] - dx / n * SIDESTEP_PX))]
        if self.targeting is not None:
            sides.sort(key=lambda p: self.targeting.route(p)[0] not in (None, "clear"))
        self.log(f"no progress, side step to {sides[0]}")
        self._end_attack("sidestep")
        self.input.click_at(*rect.to_screen(*sides[0]))
        self.ctx.note_walk(char, sides[0], rect, reason="detour")  # PLAN 1.10 B8: the way back to the start
        self.ctx.sleep(SIDESTEP_WALK)
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count("sidestep")

    def _confirm_switch(self, rect, point):
        """PLAN 0.32: hover the nearer box before leaving the lock for it.

        092741 switched 17 times to a box 26-62 px from the character (its own sprite / a pet / another player);
        the fight that followed stood still until the melee cap. Only an attack cursor there is a monster."""
        if self.targeting is None:
            return False
        # rc13.7: a hover only (checked by hand: the attack after the drag goes on) - the lock stays dragged
        if self.targeting.probe([point], rect) is not None:
            return True
        self.log(f"nearer box {point} is not attackable, staying on the lock")
        return False

    def _shoot_only(self):
        """PLAN 1.2c: "stay put" with a ranged class - spells only, never a click that walks."""
        tg = self.targeting
        return getattr(tg, "in_place", None) is not None and tg.in_place() and tg.ranged()

    def _grab(self, rect):
        """A frame for the drift check, None when this context cannot grab (test doubles)."""
        try:
            return self.ctx.grabber.grab_bgr(rect)
        except Exception:
            return None

    def engage_ranged(self, target, rect, char, ring=False):
        """PLAN 1.2c / 1.9: fight the lock from where we stand.

        PLAN 1.9/1.11: a lock inside the hand reach (targeting.in_hand_reach: scan.attack_range steps) is
        attacked by hand - rc13.7: ONE hold + drag on the box with the attack cursor, kept until the fight ends
        (the game follows a walking monster) - and spells only join
        when ``_spell_why`` allows (MP >= scan.spell_min_mp_pct, danger, a crowd). Outside the hand reach only
        spells reach it (the aiming ellipse is required); none ready = wait, never a click. A hold that makes the
        PICTURE move more than RANGE_WALK_STEPS on RANGE_WALK_READS reads in a row (every HOLD_DRIFT_SEC) is let go at
        once, our feet are clicked, the steps go to the walk offset, the spot is banned HOLD_WALK_BAN_SEC, events
        ``hold_walk`` + ``range_walk``. Ends on a kill line, the
        box gone, the lock out of reach (PLAN 1.7) or the fight cap."""
        self.last_outcome = None
        pre = self._ring_pre(target, ring)
        skills, interval = self.active_skills(), self.character.skill_interval
        anchor = target.local
        if not skills and not self._hand_reach(anchor, char, rect, ring, keep=False):
            # PLAN 0.44: no enabled attack skill = a caster standing still can do NOTHING to this monster.
            # v21rc5 aimed in silence for the whole cap (20261127_101929_hunt: 68 fights, 0 spells, no record of
            # why). Say it once, hit by hand what is already next to us, and leave the rest alone.
            return self._no_spell(target, rect, char, anchor)
        self._note_lock(anchor)
        self._fight_start = started = box_t = time.time()
        self._still_proof = False
        self._reset_clicks(started)
        self._clicks = 0  # rc12.3: attack clicks / holds of this fight
        if started - self._reach_t >= REACH_QUIET_SEC:
            self._raise_reach("quiet", started)  # rc11.1: no range_walk for 3 min - give some reach back
        self._kill_lines(during=False)
        self._dist, self._melee = math.hypot(char[0] - anchor[0], char[1] - anchor[1]), False
        self._box_gone, self._cursor_last, self._signal = 0.0, None, "box"
        self._spells, self._skipped = 0, {}
        last_skill = 0.0
        ring_t, ring_strikes = started, 0
        stand = not self.account.scan.move_range and not self.account.scan.roam  # rc12.3: never a step
        no_sword, spot, hand, last_try, hand_said = 0, 0, False, 0.0, False
        switch_t = started
        damage_t = started  # rc13.3: last sign of damage (a fired spell); none for LOCK_NO_DAMAGE_SEC = drop it
        follow = {"follow_px": RANGED_FOLLOW_PX} if isinstance(self.targeting, TargetingFeature) else {}
        self._cluster, self._refresh_t = False, started  # rc13.10
        # rc13.11.9: near scan / ring times, recast key, out-of-reach reads, far-stall clock, the open no-attack gap
        self._near_scan_t = self._near_ring_t = started
        self._plan_t, self._still_n = 0.0, 0  # rc13.11.10
        self._recast, self._oor, self._stall_t, self._stall_ref, self._gap = None, 0, None, None, None
        self._oor_t = None  # rc13.11.30 F
        # rc13.4: keep the lock until it dies (wizard unchanged); rc13.6: the weapon picked on the Main tab
        kind = getattr(self.account, "weapon_kind", None)
        bow = kind() == "bow" if callable(kind) else getattr(self.character, "key", None) == "elf"
        moved_from = anchor
        # rc13.6 (mSKCU724/203819: 3 bow fights cut at 5.8 s by scan.melee_max_sec 5): a bow ignores the melee cap
        melee_max = RANGED_CAP_BOW_SEC if bow else min(self.account.melee_cap(), RANGED_CAP_SEC)
        if pre is not None and self._drag_to_chat(*target.screen, why="ring_now", cursor=pre):
            hand = True  # rc13.11.2: the ring read was the attack cursor on this spot - no hover first
        elif (pre is None and not ring and self._fresh(target.local)
              and self._hand_reach(target.local, char, rect, ring, keep=False)
              and self._drag_to_chat(*target.screen)):
            hand = True  # rc13.11.8 B5: the probe just proved it - drag now, no detect wait / hover first
            self._kill_next()
            if stand:  # move_range 0: the drag may have started a walk (as in the loop below)
                braked = self._brake(rect, char, anchor)
                if braked is not None:
                    return self._finish(target, "brake", anchor,
                                        f"walk started at {self._dist:.0f}px ({braked:.1f} steps), stopped")
        while self.ctx.running and time.time() - started < melee_max:
            poll_escape(self.ctx)
            if not self.ctx.running:
                break
            rect = self.ctx.rect()
            char = self.ctx.char_pos(rect)
            self.ctx.state["fight_until"] = time.monotonic() + FIGHT_HINT_SEC
            self._beats += 1  # rc13.7: fight loop rate (fight_end hz, summary fight_hz)
            if self.cure:
                self.cure.tick(rect)
            if self.health and self.health.check_death(rect):
                return self._finish(None, "town" if getattr(self.health, "returned", False) else "char_dead")
            if getattr(self, "_name_reject", None):  # rc13.10.2: the hover's name is no monster of this zone
                return self._finish(target, "name_reject", anchor, self._name_reject)
            self._buff_in_fight(rect)
            self._sync_hold()  # rc13.7: a key after the drop - cast_after_drop on the next probe
            if self._recast is not None and self._dragged is not None and self._hand_reach(anchor, char, rect, ring):
                self._redrag_after_key(rect, anchor)  # rc13.11.9 A2: before the beat's sleep
            # rc13.10 (225311: fight_hz 2.0, probe 457-489 ms = the 0.3 s wait for a new detection every beat): once
            # dragged the game does the attack - the beat uses the newest detection without waiting for one
            time.sleep(BURST_INTERVAL)
            self._check_mp_pending(rect)
            if self._dragged is not None and follow:  # a TargetingFeature (test doubles take no wait)
                follow = dict(follow, wait=0.0)
            updated = self.targeting.track_current(rect, anchor, char=char, **follow) if self.targeting else None
            now = time.time()
            if updated is not None:
                anchor, box_t = updated.local, now
                self._note_lock(anchor)
                px = math.hypot(anchor[0] - moved_from[0], anchor[1] - moved_from[1])
                if px > LOCK_MOVE_PX:
                    self._event("lock_move", px=round(px), to=list(anchor))
                    moved_from = anchor
            self._dist = math.hypot(char[0] - anchor[0], char[1] - anchor[1])
            kf = self._kill_first()
            if not hand and now - damage_t >= LOCK_NO_DAMAGE_SEC:  # rc13.4: spell fights only
                self.targeting.block(anchor, ttl=NO_DAMAGE_BAN_SEC)
                return self._finish(target, "no_damage_lock", anchor,
                                    f"{now - damage_t:.0f}s without a sign of damage, {self._clicks} clicks")
            self._box_gone = round(now - box_t, 1)
            kills = self._kill_lines()
            if kills:
                kill_name(self.ctx, kills[-1][1] or "")
                learned = self.account.scan.attack_range_px_learned
                if hand and learned and self._dist > learned:
                    self._raise_reach("kill_far")  # rc11.1: hit and killed from farther out than the reach
                return self._finish(target, "chat_kill", anchor, kills[-1][1] or "", lines=len(kills))
            dead = self._dead_after_drag(rect, anchor, now, box_t, updated, ring)
            if self._probe_to is not None:  # rc13.8: the probe followed the monster that walked
                anchor, box_t, self._probe_to = self._probe_to, now, None
                self._note_lock(anchor)
            if dead:
                return self._finish(target, *dead)
            if self._leader_far(now, started):
                return self._finish(target, "leader_far", anchor, "the leader walked out of the move range")
            if ring:
                # PLAN 0.46 B2.3: no box to lose - the cursor at the spot decides. A ranged class does not hold
                # the mouse there, so the spot is re-hovered (one hover, ~20 ms) every RING_CHECK_SEC.
                if now - ring_t >= RING_CHECK_SEC:
                    ring_t = now
                    ring_strikes = (0 if self._lock_alive(rect) or self._ring_box(anchor)
                                    else ring_strikes + 1)
                    if ring_strikes >= self._ring_strikes():
                        moved = self._ring_chase(rect, anchor)  # rc13.11.2: ring_gone only when nothing is around
                        if moved is None:
                            return self._finish(target, "ring_gone", anchor,
                                                f"{ring_strikes} cursor reads without the attack cursor (sword/bow)")
                        anchor, ring_strikes, hand = moved, 0, hand or self._dragged is not None
                        continue
            elif kf and getattr(self, "_oor_t", None) is not None and updated is None:
                return self._fled(target, char, anchor, now)  # rc13.11.30 F: out of the reach and its box gone = it left
            elif bow and updated is None and now - box_t >= BOX_GONE_FAST and (
                    self._die_near(anchor) or (now - box_t >= self._gone_sec(keep=True)
                                               and not self._lock_alive(rect))):
                self._signal = "box" if self._die_near(anchor) else "cursor"
                gone =self._chat_readable() and self.account.loot.mode == "auto"
                return self._finish(target, "gone" if gone else "vanished", anchor,
                                    f"box gone {now - box_t:.1f}s, no attack cursor (sword/bow)")
            elif (not bow and updated is None and now - box_t >= BOX_GONE_FAST
                  and (self._dead_signal(rect, anchor) if now - box_t < self._gone_sec()
                       else not self._near_hold(rect, anchor, char, now - box_t))):
                gone = self._chat_readable() and self.account.loot.mode == "auto"
                return self._finish(target, "gone" if gone else "vanished", anchor, f"box gone {now - box_t:.1f}s")
            # PLAN 1.7: the lock left the hunt range or the reach - rc13.7: the KEEP reach (targeting.REACH_KEEP)
            kf = self._kill_first()
            if self.targeting.out_of_range(anchor, char, keep=True):
                if kf:  # rc13.11.30 F: out of reach FLED_SEC before it is left
                    if self._oor_leave(rect, char, now):
                        return self._fled(target, char, anchor, now)
                    continue
                if bow and hand:  # rc13.11.9 A3: the game would walk after it
                    return self._out_of_reach(target, rect, char, anchor, now - started)
                return self._finish(target, "lost", anchor, f"out of range at {self._dist:.0f}px")
            if kf and self._hand_reach(anchor, char, rect, ring):
                self._oor_t = None
            if not kf and now - switch_t >= SWITCH_CHECK_SEC:
                switch_t = now  # rc13.9: the only ways off a living lock (plus leader_far above)
                switched = self._switch(target, rect, char, anchor, now - started)
                if switched is not None:
                    return switched
            near = self._near_scan(rect, char, anchor, now) if not ring and not kf else None  # rc13.11.9 A1
            if near is not None:
                return self._leave_for(target, anchor, char, near, "near_threat", now - started)
            in_reach = self._hand_reach(anchor, char, rect, ring)
            self._gap_watch(now, in_reach)  # rc13.11.9 A5
            if in_reach:
                self._oor = 0
            if bow and self._dragged is not None and self._far_stall(now, FAR_STALL_KILL_SEC if kf else FAR_STALL_SEC):
                return self._finish_far_stall(target, rect, char, anchor, now)
            if in_reach and self._dragged is not None:
                # rc13.7: dragged - the game follows the monster (it walking sends nothing); standing = walk check
                walked = self._hold_walk(rect, now, stand) if (stand or ring or self._dist > NEAR_KEEP) else None
                if walked is not None:
                    self._stop_hold_walk(rect, char, anchor, walked, ring)
                    return self._finish(target, "range_walk", anchor,
                                        f"{walked:.1f} steps walked at {self._dist:.0f}px, stopped")
                if self.ctx.state.get("reach_probe") and time.time() - self._hold_t >= PROBE_STAND_SEC:
                    self._probe_result(walked=False)  # rc13.10.4: shooting from where we stand
                if not ring:
                    anchor = self._keep_attacking(rect, char, anchor, now)  # rc13.10 self_active / crowd
                    self._plan_tick(rect, char, anchor, now)  # rc13.11.10 item 6
            elif in_reach and now - last_try >= HOVER_RETRY_SEC:
                # rc13.7: hover the newest box's spots for the attack cursor, then ONE drag into the chat
                last_try = now
                sword, spot = self._hover_box(rect, anchor, char, spot)
                if sword == "corpse":
                    return self._finish(target, "corpse_cursor", anchor)
                if not sword and ring:
                    moved = self._ring_chase(rect, anchor)  # rc13.11.2: it stepped away - look around, drag there
                    if moved is not None:
                        anchor, ring_strikes, hand = moved, 0, hand or self._dragged is not None
                        continue
                if not sword:
                    no_sword += 1
                    self._skipped["no_sword"] = self._skipped.get("no_sword", 0) + 1
                    if bow and no_sword >= NO_SWORD_LOCK_N:
                        self.targeting.block(anchor, ttl=NO_SWORD_BAN_SEC)
                        return self._finish(target, "no_sword_lock", anchor,
                                            f"{no_sword} hovers without the attack cursor")
                    if not bow and no_sword >= HAND_NO_SWORD:
                        return self._finish(target, "lost", anchor,
                                            f"{no_sword} hovers without the attack cursor, no drag")
                    continue  # Giai đoạn A: no attack cursor = no drag, not even next to us (it can walk)
                no_sword = 0
                point = (anchor[0] + HOVER_SPOTS[spot][0], anchor[1] + HOVER_SPOTS[spot][1])
                # rc12.5: the cursor is read again right before the button goes down (a monster that died /
                # stepped away leaves the ground under the mouse, and a press on the ground is a walk)
                if self._drag_to_chat(*rect.to_screen(*point), why=self._last_release if hand else "first"):
                    hand = True  # rc12.6: a bow / staff drag, not melee - fight_end "melee" stays False
                    self._kill_next()
                    if not hand_said:
                        hand_said = True
                        self._event("melee_attack", dist=round(self._dist), target=list(anchor),
                                    steps=self.targeting.attack_steps())
                    if stand:
                        braked = self._brake(rect, char, anchor)
                        if braked is not None:
                            return self._finish(target, "brake", anchor,
                                                f"walk started at {self._dist:.0f}px ({braked:.1f} steps), stopped")
            elif not in_reach and hand:
                # rc12.1: the monster we were hitting left the hand reach - drop it, no follow
                if not bow:
                    return self._finish(target, "lost", anchor, f"left the attack range at {self._dist:.0f}px")
                self._oor += 1 if updated is not None else 0
                if kf:  # rc13.11.30 F: FLED_SEC out of the reach, not two detections
                    if self._oor_leave(rect, char, now):
                        return self._fled(target, char, anchor, now)
                elif self._oor >= OUT_REACH_READS:  # rc13.11.9 A3: two detections out of the keep reach
                    return self._out_of_reach(target, rect, char, anchor, now - started)
            paused = now < self.ctx.state.get("skill_pause_until", 0.0)
            if paused:
                self._skipped["paused"] = self._skipped.get("paused", 0) + 1
            if not skills or paused or now - last_skill < interval:
                continue
            key, mp = self._pick_skill(skills, rect, self._dist, now, in_reach=in_reach)
            if key is None:
                continue  # nothing castable now (or the hand is enough): stand and wait / keep hitting
            last_skill = now
            slot = self.account.attack(key)
            if not self.ctx.can_cast(slot.skill_id, rect) or not mana.ok(self.ctx, slot.page, key, slot.mp_need):
                self._skipped["mp_empty"] = self._skipped.get("mp_empty", 0) + 1
                continue
            anchor, fired, _hold = self._cast_at_target(key, rect, char, anchor, mp_before=mp)
            if fired:
                self._kill_next()
                damage_t = time.time()  # rc13.3: a spell that went off is damage
            self._note_lock(anchor)
        return self._finish(target, "cap" if self.ctx.running else "stopped", anchor if self.ctx.running else None)

    def _dead_after_drag(self, rect, anchor, now, box_t, updated, ring):
        """rc13.7: the death signs after the drag, whichever comes first -> (outcome, anchor, detail) or None:
        hover_probe corpse / ground everywhere GONE_HOLD_SEC (rc13.8), the HUD EXP % ticking, the box gone BOX_GONE_SEC with no
        probe seeing the attack cursor since (safety net)."""
        if self._dragged is None:
            return None
        verdict = self._probe(rect, anchor, now)
        laps = getattr(self, "_laps", None)
        if laps is not None:
            laps.mark("dead.probe")  # rc13.11.34 (2): the hover probe apart from the EXP read
        if verdict == "corpse":
            return "corpse_cursor", anchor, "hover_probe"
        gone = "gone" if self._chat_readable() and self.account.loot.mode == "auto" else "vanished"
        if self._exp_tick(rect, anchor, now):  # rc13.9: read before "gone" - an EXP tick is a kill
            return "exp_tick", anchor, "HUD EXP changed"
        if self._guard() and now - box_t < self._lost_sec():
            return None  # rc13.11.36: lost only after lock_lost_sec without a box at its predicted spot
        if verdict == "gone":
            self._signal = "cursor"
            return gone, anchor, f"hover_probe: ground everywhere {GONE_HOLD_SEC:.1f}s"
        if (updated is None and not ring and now - box_t >= BOX_GONE_SEC and not self._probe_alive(now)
                and now - self._hold_t >= BOX_GONE_SEC):
            self._signal = "box"
            return gone, anchor, f"box gone {now - box_t:.1f}s, no attack cursor since"
        return None

    def _leader_far(self, now, started, anchor=None):
        """rc13.11.25 (user: "while fighting follow the leader at once too"): the fight ends as soon as the follow rule
        says FOLLOW (LeaderHome.want_follow: the crown past leader_stop_px + 20 px for 0.3 s; the crown is read on every
        fight detection) - no grace, no move_range slack; the beat then walks after the crown (event leader_follow
        during_fight)."""
        lead = getattr(self.targeting, "leader", None)
        if lead is None or not callable(getattr(lead, "want_follow", None)) or not lead.wanted():
            return False
        if self.ctx.state.get("melee_guard"):
            return False  # rc13.11.35: a guarding sword fights to the death, melee_guard follows when the zone is clean
        zl = getattr(self.targeting, "zone_lead", None)
        zone = zl() if callable(zl) and anchor is not None else None
        if zone is not None and zone.in_guard(anchor):
            return False  # rc13.11.30 (6): a lock in the (walking) zone is killed first - it dies or flees, then we follow
        blocked = self.ctx.state.get("follow_blocked_until")
        if blocked is not None:  # session._follow_blocked: the follow is paused / held - the fight goes on
            mono, (steps0, hold_until) = time.monotonic(), blocked[1]
            steps = lead.steps()
            if mono < blocked[0] or (mono < hold_until and steps is not None and steps0 is not None
                                     and abs(steps - steps0) < 2.0):
                return False
        frame = getattr(self.targeting, "last_frame", None)
        w = frame.shape[1] if frame is not None else None
        if not lead.want_follow(w):
            return False
        err = lead.off_ring(w) if callable(getattr(lead, "off_ring", None)) else None
        if err is not None and err < 0:
            return False  # rc13.11.31: too CLOSE to the leader is no reason to leave a living lock (e2e f: 60 px of 80)
        self._event("leader_follow", dist=round(lead.steps() or 0.0, 1), px=round(lead.px(w) or 0),
                    src=getattr(lead, "src", None), during_fight=True, fight_s=round(now - started, 2))
        return True

    def _switch(self, target, rect, char, anchor, held):
        """rc13.9: switch_rule on the newest boxes -> the finished fight (outcome "switch") or None. The other box is
        hover-confirmed first (a party member next to us is no threat); near_threat / stall skip the old lock
        SWITCH_BAN_SEC. Events near_threat_switch / stall_switch / hit_switch."""
        tg = self.targeting
        drop = getattr(self.health, "hp_drop", None)
        lead = getattr(tg, "leader", None)
        others = [p for p in getattr(tg, "last_monsters", ())
                  if math.hypot(p[0] - anchor[0], p[1] - anchor[1]) > LOCK_FOLLOW_RADIUS and not in_self(p, char)
                  and not tg._recent_miss(p) and not tg.is_blocked(p)]
        st, now = self.ctx.state, time.time()
        left = [p for p, t in st.get("hit_left", ()) if now - t < HIT_BACK_SEC]
        # rc13.11.9 B5: HP under survival.LOW_HURT_PCT and falling - the monster hitting us first, no switch pause
        low = (st.get("hp") or 100) < LOW_HURT_PCT and self._hurt()
        coming_fn = getattr(tg, "approaching", None)
        coming = [p for p in others if callable(coming_fn) and coming_fn(p, char)]
        recent = [p for p, t in st.get("approach_left", ()) if now - t < APPROACH_BACK_SEC]
        rule = switch_rule(char, anchor, others, held, drop() if callable(drop) else 0,
                           getattr(lead, "point", None),
                           quiet=not low and now - st.get("hit_switch_t", 0.0) < HIT_SWITCH_GAP_SEC,
                           left=left, melee_max=0.0 if low else getattr(self.account, "melee_cap", lambda: None)(),
                           coming=coming, recent=recent)
        if rule is None or not self._confirm_switch(rect, rule[1]):
            return None
        return self._leave_for(target, anchor, char, rule[1], rule[0], held)

    def _leave_for(self, target, anchor, char, point, why, held):
        """The switch itself: events <why>_switch, the next lock = ``point``. rc13.11.9 A4: a lock we shot is
        remembered as wounded (targeting.wound); a near_threat lock is no longer blocked (it is taken back later)."""
        tg, st, now = self.targeting, self.ctx.state, time.time()
        to_d = math.hypot(point[0] - char[0], point[1] - char[1])
        if why == "hit":  # rc13.11.8 B3
            self._switch_note(anchor)
        elif why == "near_threat":
            st["hit_switch_t"] = now
        elif why == "rescue":
            pass  # rc13.11.30 F1: the old lock is wounded (taken back after), never blocked
        elif why == "approach":  # rc13.11.10: no block - it is wounded and taken back later
            st["approach_left"] = [(p, t) for p, t in st.get("approach_left", ())
                                   if now - t < APPROACH_BACK_SEC] + [(tuple(anchor), now)]
        else:
            tg.block(anchor, ttl=SWITCH_BAN_SEC)
        self._wound(anchor)
        self._switch_t = time.perf_counter()  # rc13.11.8 B5: switch_ms = this -> the first drag on the new lock
        self._event(f"{why}_switch", held_s=round(held, 1), from_dist=round(self._dist), to_dist=round(to_d))
        tg.next_points = [tuple(point)]
        return self._finish(target, "switch", anchor, f"{why}: {point} at {to_d:.0f}px, lock {self._dist:.0f}px")

    def _plan_tick(self, rect, char, anchor, now):
        """rc13.11.10 item 6: the lock is dragged (button up, the game shoots) - hover the first PLAN_N candidates not
        tried under targeting.PLAN_FRESH_SEC, one read, one every PLAN_HOVER_SEC; the attack cursor -> targeting.plan."""
        tg = self.targeting
        if self._guard():  # rc13.11.40 M: melee_guard's mark_tick hovers the next ones
            return
        if not isinstance(tg, TargetingFeature) or char is None or now - self._plan_t < (
                3 * PLAN_HOVER_SEC if (self.ctx.state.get("cpu_pct") or 0) > CPU_BUSY else PLAN_HOVER_SEC):
            return
        self._plan_t = now
        tried = [e for e in tg.plan if now - e[1] <= _tg.PLAN_FRESH_SEC]
        tg.plan = tried
        cands = [p for p in tg.pick_order(getattr(tg, "last_monsters", None) or (), char)
                 if math.hypot(p[0] - anchor[0], p[1] - anchor[1]) > LOCK_FOLLOW_RADIUS and not in_self(p, char)
                 and not tg.is_banned(p) and not tg.is_blocked(p) and not tg.out_of_range(p, char)][:PLAN_N]
        p = next((p for p in cands if not any(math.hypot(p[0] - e[0][0], p[1] - e[0][1]) <= _tg.PLAN_MATCH_PX
                                              for e in tried)), None)
        if p is None:
            return
        p = (int(p[0]), int(p[1]))
        self.input.move(*rect.to_screen(*p))
        time.sleep(self.account.scan.hover_settle)
        cursor = CursorProbe.current_hash()
        ok = self.ctx.cursors.is_attack(cursor) and not tg._not_target(p, rect)
        self.input.move(*self._chat_drop(rect))
        tg.plan.append((p, time.time(), cursor if ok else None))
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.count("plan_hover")

    def _wound(self, anchor):
        """rc13.11.9 A4: a lock dragged in this fight and left alive."""
        if self._clicks and hasattr(self.targeting, "wound"):
            self.targeting.wound(anchor, time.time() - self._fight_start)

    def _near_scan(self, rect, char, anchor, now):
        """rc13.11.9 A1: the lock is past NEAR_THREAT_PX - is a monster next to us? Every NEAR_SCAN_SEC the newest boxes
        and one crop detect around us within NEAR_THREAT_PX (hovered on HOVER_SPOTS), every NEAR_RING_SEC a ring of
        NEAR_RING_N points. -> the point with the attack cursor or None; event near_scan {boxes, ring_hit}."""
        if char is None or self._dist <= NEAR_THREAT_PX or not isinstance(self.targeting, TargetingFeature):
            return None
        boxes, hit, ring_hit = [], None, False
        rec, prev = getattr(self.ctx, "recorder", None), getattr(self, "_near_beat_t", now)
        self._near_beat_t = now
        if rec and 0 < now - prev < 1.0 and any(
                math.hypot(p[0] - char[0], p[1] - char[1]) <= NEAR_THREAT_PX and not in_self(p, char)
                for p in getattr(self.targeting, "last_monsters", None) or ()):
            rec.count("near_missed_s", now - prev)  # summary near_missed_s: a box next to us, the lock far
        if now - self._near_scan_t >= NEAR_SCAN_SEC:
            self._near_scan_t = now
            boxes = self._near_boxes(rect, char, now)
            for p in boxes[:NEAR_SCAN_BOXES]:
                sword, spot = self._hover_box(rect, p, char, 0)
                q = (p[0] + HOVER_SPOTS[spot][0], p[1] + HOVER_SPOTS[spot][1])
                if sword is True and not self.targeting._not_target(q, rect):
                    hit = q
                    break
                self._near_fail = [(f, t) for f, t in getattr(self, "_near_fail", []) if now - t < NEAR_FAIL_SEC]
                self._near_fail.append((tuple(p), now))
        if hit is None and now - self._near_ring_t >= NEAR_RING_SEC:
            self._near_ring_t = now
            hit = self._near_ring(rect, char)
            ring_hit = hit is not None
        if boxes or ring_hit:
            self.input.move(*self._chat_drop(rect))
            self._event("near_scan", boxes=len(boxes), ring_hit=ring_hit, found=hit is not None)
        if hit is not None:
            self.targeting.confirmed = (tuple(hit), time.time(), CursorProbe.last_print)
        return hit

    def _near_boxes(self, rect, char, now):
        """Boxes within NEAR_THREAT_PX of us: the newest detection, the near crop's extras and one crop detect here."""
        tg = self.targeting
        fail = [f for f, t in getattr(self, "_near_fail", []) if now - t < NEAR_FAIL_SEC]
        pts = list(getattr(tg, "last_monsters", None) or ()) + list(getattr(tg, "last_near", None) or ())
        pts += self._crop_detect(rect, char, NEAR_THREAT_PX, every=0.0) or []
        out = []
        for p in pts:
            p = (int(p[0]), int(p[1]))
            if (math.hypot(p[0] - char[0], p[1] - char[1]) <= NEAR_THREAT_PX and not in_self(p, char)
                    and not tg.is_banned(p) and not self._on_player(p) and not any(math.hypot(p[0] - f[0], p[1] - f[1]) < 20 for f in fail)
                    and not any(math.hypot(p[0] - q[0], p[1] - q[1]) < 20 for q in out)):
                out.append(p)
        return sorted(out, key=lambda p: math.hypot(p[0] - char[0], p[1] - char[1]))

    def _near_ring(self, rect, char):
        """NEAR_RING_N points around us, alternating NEAR_RING_RADII, one cursor read each -> the attack point or None."""
        settle = self.account.scan.hover_settle
        for i in range(NEAR_RING_N):
            a, r = 2 * math.pi * i / NEAR_RING_N, NEAR_RING_RADII[i % len(NEAR_RING_RADII)]
            p = (int(char[0] + r * math.cos(a)), int(char[1] + r * math.sin(a)))
            if in_self(p, char) or self.targeting.is_banned(p) or self._on_player(p):
                continue
            self.input.move(*rect.to_screen(*p))
            time.sleep(settle)
            if self.ctx.cursors.is_attack(CursorProbe.current_hash()) and not self.targeting._not_target(p, rect):
                return p
        return None

    def _redrag_after_key(self, rect, anchor):
        """rc13.11.9 A2 (155800: F5 x 14 in fights, the next drag 1.3-9.3 s later): a key in the fight stops the game's
        auto attack - drag the lock again now. Event recast_drag {key, ms} (key press -> drag done)."""
        key, self._recast = self._recast, None
        self._dragged = None
        if self._drag_to_chat(*rect.to_screen(*anchor), why="recast"):
            self._event("recast_drag", key=key[0], ms=round(1000 * (time.monotonic() - key[1])))
        # else: no attack cursor there - _dragged stays None and the hover branch drags it again

    def _out_of_reach(self, target, rect, char, anchor, held):
        """rc13.11.9 A3: a bow lock out of the keep reach on two detections - the game would walk after it. Our feet
        are clicked (no walk), the lock is wounded, the next box is picked at once."""
        self._end_attack("out_of_reach")
        self.input.click_at(*rect.to_screen(*char))
        self._wound(anchor)
        self._event("out_of_reach_drop", dist=round(self._dist), held_s=round(held, 1))
        if self.targeting is not None:
            self.targeting.preselect_next(anchor, char)
        return self._finish(target, "lost", anchor, f"out of the reach at {self._dist:.0f}px (2 detections)")

    def _far_stall(self, now, sec=FAR_STALL_SEC):
        """rc13.11.9 B2: True = a lock FAR_STALL_PX or farther showed no sign of a hit for FAR_STALL_SEC since the first
        drag (coming FAR_STALL_APPROACH_PX nearer is a sign)."""
        if self._stall_t is None:
            self._stall_t, self._stall_ref = self._hold_t, self._dist
        if self._dist <= self._stall_ref - FAR_STALL_APPROACH_PX:
            self._stall_t, self._stall_ref = now, self._dist
        return self._dist >= FAR_STALL_PX and now - self._stall_t >= sec

    def _finish_far_stall(self, target, rect, char, anchor, now):
        self.targeting.block(anchor, ttl=FAR_STALL_BAN_SEC)
        vec = (anchor[0] - char[0], anchor[1] - char[1])
        name = _tg.SECTORS[_tg.sector(vec)]
        n = self.ctx.state.setdefault("far_stall_n", {})
        n[name] = n.get(name, 0) + 1
        cut = None
        if n[name] >= FAR_STALL_SECTOR_N and self._sectors():
            n[name] = 0
            _d, bound = self.targeting.sector_bound(anchor, char, rect.w)
            cap = self.ctx.state.setdefault("sector_cap", {})
            cap[name] = cut = int(FAR_STALL_SECTOR_CUT * bound)
            self._event("reach_sector", dir=name, px=cut, far_stall=True)
        self._event("far_stall", dist=round(self._dist), seconds=round(now - self._stall_t, 1), dir=name, cut=cut)
        return self._finish(target, "far_stall", anchor,
                            f"{now - self._stall_t:.1f}s at {self._dist:.0f}px without a sign of a hit")

    def _gap_watch(self, now, in_reach, end=False):
        """rc13.11.9 A5: no drag and our sprite still (self_active, calibrated) for GAP_SEC = a gap; it closes on the next
        sign of shooting / drag or at the fight's end -> event no_attack_gap {s, why}."""
        sa = self._self()
        last = max(self._fight_start, sa.last_active or 0.0) if self._dragged is None or sa.calibrated() else now
        gap = getattr(self, "_gap", None)
        if gap is not None and (end or now - last < GAP_SEC):
            self._gap = None
            self._event("no_attack_gap", s=round((now if end else last) - gap[0], 1), why=gap[1])
        elif gap is None and not end and now - last >= GAP_SEC:
            key = self._last_key()
            why = ("cast" if key is not None and time.monotonic() - key[1] < GAP_CAST_SEC else
                   "out_of_range" if not in_reach else "pick" if self._dragged is None else "probe")
            self._gap = (last, why)

    def _switch_quiet(self, point):
        """rc13.11.8 B3: a switch went out under HIT_SWITCH_GAP_SEC ago, or ``point`` is a lock left for one."""
        st, now = self.ctx.state, time.time()
        return now - st.get("hit_switch_t", 0.0) < HIT_SWITCH_GAP_SEC or any(
            math.hypot(point[0] - p[0], point[1] - p[1]) <= HIT_BACK_PX
            for p, t in st.get("hit_left", ()) if now - t < HIT_BACK_SEC)

    def _switch_note(self, anchor):
        st, now = self.ctx.state, time.time()
        st["hit_switch_t"] = now
        st["hit_left"] = [(p, t) for p, t in st.get("hit_left", ()) if now - t < HIT_BACK_SEC] + [(tuple(anchor), now)]
        self._switch_t = time.perf_counter()

    def _hand_reach(self, anchor, char, rect, ring, keep=True):
        """rc12.4: a ring spot was found by hovering next to us - the bow reaches it (r235802: 8 ring fights ended
        "no_spell" at 90 px); out of arrows still means no hand attack."""
        if ring and not self.ctx.state.get("out_of_arrows"):
            return True
        return self.targeting.in_hand_reach(anchor, char, rect, keep=keep)

    def _kill_next(self):
        """rc12.2: the first click on a new monster - log how long after the last death it came. rc13.11.33 C4: and
        after the last LOSS (the lock gone / stuck / unreachable): event switch_after_loss {ms, why}."""
        loss = self.ctx.state.pop("loss", None)
        if loss is not None:
            self._event("switch_after_loss", ms=round(1000 * (time.time() - loss[0])), why=loss[1])
        death = self.ctx.state.pop("death", None)
        if death is None:
            return
        ms = round(1000 * (time.time() - death[0]))
        self.log(f"kill→next {ms} ms (tín hiệu: {death[1]})")
        after = self.ctx.state.get("next_after")  # rc13.11.39 F: melee_guard's last step (fight / pull / follow / stuck)
        self._event("kill_next", ms=ms, signal=death[1], **({"after": after} if after else {}))

    def _dead_signal(self, rect, anchor):
        """rc12.2: the box is gone BOX_GONE_FAST s - is there a second sign that it died? Sets self._signal."""
        if self._die_near(anchor):
            self._signal = "box"
            return True
        if self._keeping():
            return False  # rc13.2: a cursor read without the sword is no death sign on a slow detector
        if self.targeting is not None and not self._lock_alive(rect):
            self._signal = "cursor"
            return True
        return False

    def _hover_box(self, rect, anchor, char, first):
        """rc11: hover the box's spots, starting with the one that showed the sword last, until the cursor is the
        sword (or a corpse). -> (True / False / "corpse", spot index)."""
        classify = getattr(self.ctx.cursors, "classify", None)
        order = [(first + i) % len(HOVER_SPOTS) for i in range(len(HOVER_SPOTS))]
        tried = False
        for i in order:
            x, y = anchor[0] + HOVER_SPOTS[i][0], anchor[1] + HOVER_SPOTS[i][1]
            if in_self((x, y), char) and (tried or i != order[-1]):
                continue  # on our own character: its cursor is never the monster's
            tried = True
            self.input.move(*rect.to_screen(x, y))
            time.sleep(self.account.scan.hover_settle)
            cursor = CursorProbe.current_hash()
            self._cursor_last = (classify(cursor) if callable(classify) else None) or "unknown"
            if self.ctx.cursors.is_corpse(cursor):
                return "corpse", i
            if self.ctx.cursors.is_attack(cursor):
                weapon.note(self.ctx, cursor)
                return True, i
        return False, first

    def _brake(self, rect, char, anchor):
        """rc12.5: move_range 0 never takes a step. BRAKE_SEC after a hand click the picture is read again; the
        minimap moved >= BRAKE_STEPS (without the minimap: the ground BRAKE_GROUND) = the click started a walk ->
        a click on our own feet stops it, the monster is skipped DRIFT_SKIP_SEC, event ``brake``. -> steps or None."""
        before = self._grab(rect)
        if before is None:
            return None
        for _read in range(2):  # rc12.6: at BRAKE_SEC, then once more at 2 x BRAKE_SEC
            time.sleep(BRAKE_SEC)
            after = self._grab(rect)
            if after is None:
                return None
            mm = minimap.walked_steps(before, after, self.account.scan.step_mm)
            ground = drift_steps(before, after)
            moved = mm if mm is not None else ground
            if moved is not None and moved >= (BRAKE_STEPS if mm is not None else BRAKE_GROUND):
                break
        else:
            return None
        self._end_attack("brake")
        self.input.click_at(*rect.to_screen(*char))
        self.ctx.note_walk(char, anchor, rect, steps=moved, reason="brake")
        self.targeting.block(anchor, ttl=DRIFT_SKIP_SEC)
        self._event("brake", dist=round(self._dist), mm=None if mm is None else round(mm, 2),
                    ground=None if ground is None else round(ground, 2), cursor=self._cursor_last)
        self.log(f"brake: the click at {self._dist:.0f}px started a walk ({moved:.1f} steps in {BRAKE_SEC}s) - "
                 f"stopped on our own feet, monster skipped {DRIFT_SKIP_SEC:.0f}s")
        self._learn_reach(self._dist, point=anchor, char=char)  # rc13.6: a click that walks = out of reach
        self._note_drift(self._dist, False)
        return moved

    def _note_drift(self, dist, ring):
        """rc12.1: a hand attack walked - remembered for the out-of-arrows check only (rc12.4: no reach cap)."""
        now = time.time()
        self.ctx.state.setdefault("drift_log", []).append(now)
        self._check_arrows(now)

    def _walked(self, prev, frame):
        """rc12.4: steps walked between two grabs - the ground (vision/drift), vetoed by the minimap when it
        matches and says under MM_STILL steps. None = no answer."""
        if prev is None or frame is None:
            return None
        ground = drift_steps(prev, frame)
        if ground is None or ground < RANGE_WALK_STEPS:
            return ground
        mm = minimap.walked_steps(prev, frame, self.account.scan.step_mm)
        return mm if mm is not None and mm < MM_STILL else ground

    def _watch_damage(self, outcome):
        """rc12.1: caps next to us without a kill line = no damage (out of arrows, wrong weapon)."""
        st, now = self.ctx.state, time.time()
        if outcome in KILL_OUTCOMES:
            st["kill_t"] = now
        elif outcome == "cap" and (self._dist or 1e9) <= NEAR_KEEP:
            st.setdefault("near_caps", []).append(now)
            if not st.get("no_damage") and sum(t > st.get("kill_t", 0.0) for t in st["near_caps"]) >= NO_DAMAGE_CAPS:
                st["no_damage"] = True
                self._event("no_damage", caps=NO_DAMAGE_CAPS)
                self.log(f"WARNING: {NO_DAMAGE_CAPS} fights next to the character hit the cap with no kill line - "
                         f"no damage dealt (out of arrows / wrong weapon?)")
            self._check_arrows(now)

    def _check_arrows(self, now):
        """rc12.1 item 5: out of arrows, a click on a monster walks to it. Seen as DRIFT_CAP_N walks and
        NO_DAMAGE_CAPS near caps within ARROWS_WINDOW -> no hand attack until the hunt is started again."""
        st = self.ctx.state
        steps = getattr(self.targeting, "attack_steps", None)  # targeting doubles may not have it
        if st.get("out_of_arrows") or steps is None or (steps() or 1) <= 1:
            return
        walks = sum(now - t <= ARROWS_WINDOW for t in st.get("drift_log", ()))
        caps = sum(now - t <= ARROWS_WINDOW for t in st.get("near_caps", ()))
        if walks >= DRIFT_CAP_N and caps >= NO_DAMAGE_CAPS:
            st["out_of_arrows"] = True
            self._event("out_of_arrows", walks=walks, near_caps=caps)
            self.log(f"WARNING: out of arrows? {walks} walks + {caps} fights with no damage in "
                     f"{ARROWS_WINDOW:.0f} s - hand attacks stopped, reload arrows and start again")

    def _class_reach(self):
        """The set reach in px: rc13.8 - the measured px, else the weapon's default (targeting.hand_reach_px)."""
        tg = self.targeting
        bow = tg.bow() if hasattr(tg, "bow") else True
        return set_reach_px(tg.attack_steps(), self.ctx.rect().w, self.account.scan, bow=bow)

    def _reach_now(self):
        """rc13.10: the reach in use (isometric px): learned in this hunt, else the set reach."""
        return self.account.scan.attack_range_px_learned or self._class_reach()

    def _reach_shot(self, d, way="h"):
        """rc13.10: a kill shot from ``d`` isometric px standing - the reach in use grows to d (never shrinks here).
        rc13.10.4: ``way`` "v" = the vertical axis (_dir_learn)."""
        steps = getattr(self.targeting, "attack_steps", None)  # targeting doubles may not have it
        if steps is None or steps() <= 1 or self._sword_fighter():
            return
        if self._sectors():
            return self._sector_learn(getattr(self, "_drag_vec", None))  # rc13.11.8 B1
        if way == "v":
            return self._dir_learn(d, walked=False)
        d = min(d, SHOT_RAISE_MAX * self._class_reach())  # rc13.10: never past the measure x 1.2
        if d > self._reach_now():
            self._set_reach(int(d), "shot_standing", time.time(), dist=round(d))
        self._event("reach_learn", d=round(d), walked=False, new_reach=round(self._reach_now()))

    def _sectors(self):
        """rc13.11.8 B1: a bow without a hand measure - the reach is per screen sector (targeting.sector_reach)."""
        tg = self.targeting
        return hasattr(tg, "bow") and _tg.sector_mode(self.account.scan, tg.bow())

    def _sector_learn(self, vec):
        """rc13.11.8 B1: a standing kill / probe at ``vec`` (dx, dy client px from us) raises its sector to that
        distance, at most the SECTOR_MAX ellipse (saved: scan.reach_sectors); a walk cap there this hunt goes."""
        if not vec:
            return
        f = self.ctx.rect().w / 1280.0
        v = (vec[0] / f, vec[1] / f)
        name = _tg.SECTORS[_tg.sector(v)]
        d = min(math.hypot(*v), _tg.ellipse_toward(v, _tg.SECTOR_MAX_H, _tg.SECTOR_MAX_V))
        cap = self.ctx.state.get("sector_cap") or {}
        if cap.get(name) and d * f > cap[name]:
            cap.pop(name)
        scan = self.account.scan
        if d * f <= _tg.sector_reach(vec, scan, self.ctx.rect().w):
            return
        scan.reach_sectors = dict(scan.reach_sectors or {}, **{name: int(d)})
        self._event("reach_sector", dir=name, px=int(d))
        self.log(f"bow reach {name} -> {int(d)} px (standing kill)")

    def _sector_walk(self, vec):
        """rc13.11.8 B1: a hand shot at ``vec`` walked us - that sector is capped at REACH_WALK_SHARE x d this hunt."""
        if not vec:
            return
        d = math.hypot(*vec)
        name = _tg.SECTORS[_tg.sector(vec)]
        bound = _tg.sector_reach(vec, self.account.scan, self.ctx.rect().w)
        if d < WALK_LEARN_SHARE * bound:
            self._event("reach_hold", dist=round(d), why="short_walk")
            return
        cap = self.ctx.state.setdefault("sector_cap", {})
        cap[name] = min(cap.get(name) or 1e9, int(REACH_WALK_SHARE * d))
        self._event("reach_sector", dir=name, px=cap[name], walked=True)

    def _reach_v(self):
        h = self._reach_now()
        return self.ctx.state.get("reach_v") or default_v(h, self.account.scan)

    def _dir_learn(self, d, walked):
        """rc13.10.4: the vertical axis (targeting.reach_v) - a walk = REACH_WALK_SHARE x d (floor as the horizontal),
        a standing shot = d, at most the set reach in screen px (2 x iso)."""
        cur, h = self._reach_v(), self._class_reach()
        if walked:
            new = max(int(REACH_WALK_SHARE * d), int(0.6 * h) - 20)
            if new < cur:
                self.ctx.state["reach_v"] = new
        elif d > cur:
            self.ctx.state["reach_v"] = int(min(d, 2 * h))
        self._event("reach_learn", d=round(d), walked=walked, new_reach=round(self._reach_v()), dir="v")

    def _probe_result(self, walked, now=None):
        """rc13.10.4: the reach probe (targeting._reach_probe) ended - standing = its axis grows to the probe's d,
        a walk = _dir_ban. Event reach_probe {d, dir, walked}."""
        st = self.ctx.state
        probe = st.pop("reach_probe", None)
        if probe is None:
            return False
        banned = False
        d, way = probe["d"], probe["dir"]
        if probe.get("sector") is not None and self.ctx.char_pos(self.ctx.rect()):
            char = self.ctx.char_pos(self.ctx.rect())  # rc13.11.8 B1: a probe in sector mode
            vec = (probe["p"][0] - char[0], probe["p"][1] - char[1])
            self._sector_walk(vec) if walked else self._sector_learn(vec)
            self._event("reach_probe", d=round(d), dir=_tg.SECTORS[probe["sector"]], walked=bool(walked))
            return False
        if walked:
            self._dir_ban(way, d)
            banned = True
        elif way == "v":
            self._dir_learn(d, walked=False)
        elif d > self._reach_now():
            self._set_reach(int(min(d, SHOT_RAISE_MAX * self._class_reach())), "probe", time.time(), dist=round(d))
        self._event("reach_probe", d=round(d), dir=way, walked=bool(walked),
                    new_reach=round(self._reach_v() if way == "v" else self._reach_now()))
        return banned

    def _dir_ban(self, way, d):
        """rc13.10.4: no hand shot at or past ``d`` (isometric) toward ``way`` for DIR_BAN_SEC (targeting.dir_banned)."""
        self.ctx.state.setdefault("dir_ban", {})[way] = (d, time.monotonic() + DIR_BAN_SEC)
        self._event("dir_ban", dir=way, d=round(d), sec=DIR_BAN_SEC)

    def _set_reach(self, px, why, now, **data):
        scan = self.account.scan
        was = self._reach_now()
        # rc13.10: may pass the set reach (a standing shot from farther); the same value = back to the set reach
        scan.attack_range_px_learned = 0 if px == round(self._class_reach()) else px
        self._reach_t = now
        self._event("reach_learned", px=px, was=round(was), why=why, **data)
        self.log(f"hand reach {round(was)} -> {px} px ({why})")

    def _no_proof(self, point, char, attack):
        """rc13.2 (152244: range_walks on our own body / a member / a pet): why a walk after this click says
        nothing about the reach, or None."""
        if not attack:
            return "no_attack_hover"
        if char is not None and in_self(point, char):
            return "self"
        try:
            team = party_bars.members(self._grab(self.ctx.rect()), char)
        except Exception:
            team = []
        if any(math.hypot(point[0] - mx, point[1] - my - MEMBER_DY) <= MEMBER_PX for mx, my in team):
            return "member"
        return None

    def _kill_first(self):
        """rc13.11.29 D / F (user: "the one you hit must die"): every hand class but the wizard leaves a LIVING lock
        only when it cannot hurt it, it fled out of reach / the zone FLED_SEC, or we go to town / die."""
        return getattr(self.account, "character_class", None) != "wizard"

    def _rescue_point(self, char, anchor, now=None):
        """rc13.11.30 F1 (sword fighters only): the leader's party bar under scan.rescue_hp_pct and a monster at its
        feet (leader.on_leader) that is not our lock -> that monster, at most once per RESCUE_AGAIN_SEC; else None."""
        if not self._sword_fighter():
            return None
        tg, now = self.targeting, time.time() if now is None else now
        zl = getattr(tg, "zone_lead", None)
        lead = zl() if callable(zl) else None
        hp = getattr(lead, "hp_now", None)
        if (lead is None or hp is None or hp >= self.account.scan.rescue_hp_pct
                or now - getattr(self, "_rescue_t", -1e9) < RESCUE_AGAIN_SEC):
            return None
        w = self.ctx.rect().w
        at = [p for p in self.ctx.state.get("mobs_seen") or ()  # every box: F6's other half too
              if lead.on_leader(p, w) and math.hypot(p[0] - anchor[0], p[1] - anchor[1]) > LOCK_FOLLOW_RADIUS
              and not in_self(p, char)]
        return min(at, key=lambda p: lead.guard_dist(p, w)) if at else None

    def _fled_hold(self, anchor, char, dist, dmg_t, melee_max, now):
        """rc13.11.32 (005742: three locks left "out of the zone" at 55 / 32 / 135 px, still fighting us): why a living
        lock out of the zone is NOT fled - "near" within scan.lock_keep_near_px of us, "hit" hitting us / the leader /
        a member (its feet within leader.LEADER_HIT_PX of theirs), "damage" our damage sign within melee_max_sec;
        None = it really ran off."""
        tg, w = self.targeting, self.ctx.rect().w
        k = w / 1280.0
        if dist <= getattr(self.account.scan, "lock_keep_near_px", 150) * k:
            return "near"
        zl = getattr(tg, "zone_lead", None)
        lead = zl() if callable(zl) else None
        hit_px = LEADER_HIT_PX * k
        if (tg.hitting_us(anchor, char) or (lead is not None and lead.on_leader(anchor, w))
                or any(math.hypot(anchor[0] - mx, anchor[1] - my) <= hit_px for mx, my in getattr(tg, "_team", ()))):
            return "hit"
        if dmg_t is not None and now - dmg_t < melee_max:
            return "damage"
        return None

    def _oor_leave(self, rect, char, now):
        """rc13.11.30 F: a bow lock out of the keep reach - the first read stops the game walking after it (our feet
        clicked, the lock kept: the hover re-drags it when it comes back), True once it stayed out FLED_SEC."""
        if getattr(self, "_oor_t", None) is None:
            self._oor_t = now
            self._end_attack("out_of_reach")
            self.input.click_at(*rect.to_screen(*char))
            self._event("out_of_reach_wait", dist=round(self._dist))
        return now - self._oor_t >= FLED_SEC

    def _fled(self, target, char, anchor, now):
        """rc13.11.30 F: the lock stayed out of the reach FLED_SEC - left alive (wounded), the next box at once."""
        self._wound(anchor)
        if self.targeting is not None:
            self.targeting.preselect_next(anchor, char)
        return self._finish(target, "fled", anchor, f"out of the reach {now - self._oor_t:.1f}s")

    def _sword_fighter(self):
        """rc13.10: a sword walks to its monster - no range_walk / brake / reach learning."""
        tg = self.targeting
        return tg is not None and hasattr(tg, "tank") and tg.tank()

    def _learn_reach(self, dist, now=None, point=None, char=None, attack=True):
        """rc11.1: a range_walk at ``dist`` px. The reach drops only on the second one LEARN_GAP_SEC after an
        earlier one (another fight), by at most LEARN_DROP_MAX, never under the floor."""
        if self._sword_fighter():
            return
        now = time.time() if now is None else now
        why = self._no_proof(point, char, attack) if point is not None else None
        if why:
            self._event("reach_hold", dist=round(dist), why=why)
            return
        if not self.account.scan.learn_reach:
            # rc13.10 (user): the shot walked us -> the reach in use = REACH_WALK_SHARE x its isometric distance,
            # for this hunt (targeting.hand_reach_px keeps it >= 60 % of the set reach - 20)
            if self.targeting.attack_steps() > 1:
                if self._sectors():  # rc13.11.8 B1: the sector of that shot, this hunt
                    self._probe_result(walked=True)
                    return self._sector_walk((point[0] - char[0], point[1] - char[1])
                                             if point is not None and char is not None else None)
                d = iso_dist(point, char) if point is not None and char is not None else dist
                banned = self._probe_result(walked=True)
                way = reach_dir(point, char) if point is not None and char is not None else "h"
                if d >= WALK_LEARN_SHARE * self._class_reach() and not banned:
                    self._dir_ban(way, d)  # rc13.10.4 (a short walk is no proof: no ban either)
                if way == "v":
                    return self._dir_learn(d, walked=True)  # rc13.10.4: the vertical axis alone
                if d < WALK_LEARN_SHARE * self._class_reach():
                    # rc13.2 / rc13.6 (023102: one walk at 129 px of 340 -> 389 skips): a short walk is no proof
                    self._event("reach_hold", dist=round(d), why="short_walk")
                    return
                px = int(REACH_WALK_SHARE * d)
                if px < self._reach_now():
                    self._set_reach(px, "range_walk", now, dist=round(d))
                self._event("reach_learn", d=round(d), walked=True, new_reach=round(self._reach_now()))
            return
        if dist < SHORT_WALK_SHARE * self._class_reach():
            self._event("reach_hold", dist=round(dist), why="short_walk")
            return
        earlier = [d for t, d in self._range_walks if now - t >= LEARN_GAP_SEC]
        self._range_walks = [(t, d) for t, d in self._range_walks if now - t < LEARN_GAP_SEC] + [(now, dist)]
        self._reach_t = now
        if not earlier:
            self._event("reach_hold", dist=round(dist), why="one range_walk is not proof")
            return
        floor = max(REACH_FLOOR_PX if self.targeting.attack_steps() > 1 else MELEE_DIST,
                    int(LEARN_MIN_SHARE * self._class_reach()))
        cur = self.account.scan.attack_range_px_learned or self._class_reach()
        px = max(int(LEARN_SHARE * max(earlier[-1], dist)), int(cur * (1 - LEARN_DROP_MAX)), floor)
        self._range_walks = []
        if px < cur:
            self._set_reach(px, "range_walk_x2", now, dists=[round(earlier[-1]), round(dist)])

    def _raise_reach(self, why, now=None):
        """rc11.1: +REACH_RAISE of a learned reach, up to the class reach."""
        learned = self.account.scan.attack_range_px_learned
        if learned and self.account.scan.learn_reach:
            now = time.time() if now is None else now
            self._set_reach(min(round(self._class_reach()), int(learned * (1 + REACH_RAISE)) + 1), why, now)

    def _no_spell(self, target, rect, char, anchor):
        """PLAN 0.44: "stay put" without a usable attack spell and nothing in the hand reach. Warn once and end the
        fight at once instead of aiming at nothing for 10 s (rc12.6: never a held-button melee for this class)."""
        self.ctx.state["no_attack_skill"] = True
        if not self._no_skill_said:
            self._no_skill_said = True
            self.log("WARNING: stay-put hunting but no attack skill is enabled - assign one in the skill setup "
                     "(only monsters next to the character can be fought by hand)")
        self._dist = math.hypot(char[0] - anchor[0], char[1] - anchor[1])
        self._skipped = {"no_skill": 1}
        # rc12.6: no hold+drag melee for a ranged class any more - holding the button walks after the monster
        self._melee, self._box_gone, self._spells = False, 0.0, 0
        self._fight_start = time.time()
        self._still_proof = False  # rc13.11.41 N: set per beat by the guarding melee loop only
        self._clicks = 0  # rc12.3: attack clicks / holds of this fight
        return self._finish(target, "no_spell", anchor, f"{self._dist:.0f}px, no attack skill enabled")

    def _keeping(self):
        keep = getattr(self.targeting, "lock_keep", None)
        return bool(keep and keep())

    def _gone_sec(self, keep=False):
        """Seconds without the lock's box before the fight ends as gone: BOX_GONE_SEC, or with lock_keep
        GONE_DETECTS real detection periods of this fight (never under GONE_MIN_SEC)."""
        if not (keep or self._keeping()):
            return BOX_GONE_SEC
        period = getattr(self.targeting, "detect_period", lambda: None)()
        return min(GONE_MAX_SEC, max(GONE_MIN_SEC, GONE_DETECTS * period)) if period else GONE_MIN_SEC

    def _ring_strikes(self):
        return RING_STRIKES_KEEP if self._keeping() else RING_CHECK_STRIKES

    def _ring_box(self, anchor):
        """lock_keep: a box of the newest detection on the lock point - the ring target is still there."""
        if not self._keeping():
            return False
        return any(math.hypot(x - anchor[0], y - anchor[1]) <= LOCK_FOLLOW_RADIUS
                   for x, y in (self.targeting.last_monsters or ()))

    def _reach_hit(self, anchor, char, rect):
        reach = getattr(self.targeting, "reach_melee", None)
        return bool(reach and reach() and self.targeting.in_hand_reach(anchor, char, rect, keep=True))

    def _event(self, kind, **data):
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.event(kind, **data)
            rec.count(kind)

    def _start_follow_watch(self, anchor, char):
        """PLAN 1.7: after a pull we walk home and wait PULL_FOLLOW_SEC for the monster to arrive. Remember the
        spot (in offset coordinates, so it survives the walk) and how many trips it has already cost."""
        ox, oy = self.ctx.offset()
        spot = (anchor[0] - char[0] + ox, anchor[1] - char[1] + oy)
        state = self.ctx.state
        old = state.get("pull") or {}
        tries = old.get("tries", 0) + 1 if self._same_spot(old.get("spot"), spot) else 1
        state["pull"] = {"spot": spot, "tries": tries, "until": None}
        state["go_home"] = True

    @staticmethod
    def _same_spot(old, new, radius=PULL_HOME_PX):
        return bool(old) and math.hypot(old[0] - new[0], old[1] - new[1]) <= radius

    def pulling(self, anchor, char):
        """PLAN 1.7: this fight is a PULL trip - walk out, hit it so it follows, come back.

        Off without a hunt range, for a ranged class, or when the monster is already next to the start (then it
        followed us home and is simply killed).
        """
        tg = self.targeting
        scan = self.account.scan
        if not (scan.pull_mode and scan.move_range and tg is not None):
            return False
        if getattr(tg, "ranged", None) is not None and tg.ranged():
            return False
        away = tg.from_home(anchor, char)
        if away is None:
            return False
        if away <= PULL_HOME_PX:
            # It is at the start point: it followed us home (or was always here) - kill it where we stand.
            pull = self.ctx.state.get("pull")
            if pull:
                self._event("pull_follow_ok", tries=pull.get("tries", 1), dist=round(away))
                self.ctx.state["pull"] = None
            return False
        return True

    def _pull_danger(self):
        """A pull trip is abandoned (walk home, never a flight): PLAN 1.7 HP falling; PLAN 0.50 with the lure
        (monsters following us hit us on purpose) only HP under scan.pull_abort_hp. A crowd is no reason."""
        if self.lure is not None:
            hp = getattr(self.health, "last_hp", None)
            return f"hp {hp}%" if hp and hp < self.account.scan.pull_abort_hp else ""
        if self.health is not None and getattr(self.health, "hp_falling", bool)():
            return "hp falling"
        return ""

    def _lure_hit(self, anchor, char):
        """A pull hit landed: the 1.7 trip goes home and waits for it; the lure (0.50) decides whether to go on."""
        if self.lure is None:
            self._start_follow_watch(anchor, char)
        else:
            self.lure.after_hit(getattr(self.health, "last_hp", None))

    def _track_px(self, rect):
        """rc13.11.33 C1: scan.lock_track_px in client px."""
        return (getattr(self.account.scan, "lock_track_px", 60) or 60) * rect.w / 1280.0

    def _wall_ban_sec(self):
        if self._guard():  # rc13.11.45 C: a guarding sword's bad spot (melee_guard escalates its own skip)
            return float(getattr(self.account.scan, "bad_spot_sec", 3.0))
        return float(getattr(self.account.scan, "wall_ban_sec", 3.0))

    def _guard_shift(self, sh):
        """rc13.11.40 bosung2: melee_guard's held leader feet follow our walk inside a fight too."""
        f = self.ctx.state.get("guard_shift") if self._guard() else None
        if f is not None:
            f(sh)

    def _guard(self):
        """rc13.11.36: a sword guarding its leader (features/melee_guard on) - the fight-to-death rules."""
        return bool((getattr(self.ctx, "state", None) or {}).get("melee_guard")) and self._sword_fighter()

    def _lost_sec(self):
        return getattr(self.account.scan, "lock_lost_sec", 1.0) or 1.0

    def _walk_mode(self):
        """rc13.11.34 B: a sword walks to its target by ground clicks (scan.melee_approach "walk")."""
        return (self._sword_fighter() and getattr(self.account.scan, "melee_approach", "drag") == "walk"
                and not getattr(self, "_force_drag", False))  # rc13.11.35: every zone monster stuck = drag, the game walks

    @staticmethod
    def _foot_dist(char, p, client_w):
        """rc13.11.34: our feet (the char point) to the monster's feet (leader.mob_foot), screen px."""
        f = mob_foot(p, client_w=client_w)
        return math.hypot(f[0] - char[0], f[1] - char[1])

    def _walk_point(self, char, anchor, w):
        """rc13.11.34 B1: the ground point melee_stop_short_px before the lock's feet on our line to it, moved off
        every sprite (a box, a member, a player) - sideways first, then back toward us. None = no clear ground."""
        k, tg = w / 1280.0, self.targeting
        scan = self.account.scan
        f = mob_foot(anchor, client_w=w)
        dx, dy = f[0] - char[0], f[1] - char[1]
        d = math.hypot(dx, dy) or 1.0
        ux, uy = dx / d, dy / d
        short = getattr(scan, "melee_stop_short_px", 30) * k
        lead = getattr(tg, "leader", None) if self._guard() else None
        c = lead.zone_center(w) if lead is not None and callable(getattr(lead, "zone_center", None)) else None
        if c is not None:  # rc13.11.39 E3: OUR side of it, melee_engage_px off (less 20: the walk ends inside engage)
            short = max(short, (getattr(scan, "melee_engage_px", 70) - 20) * k)
        base = (f[0] - ux * short, f[1] - uy * short)
        bodies = list(getattr(tg, "last_monsters", None) or ()) + [tuple(anchor)]
        on_player = getattr(tg, "on_player", None)

        def clear(q):
            if any(abs(q[0] - b[0]) <= WALK_BODY_W * k and abs(q[1] - b[1]) <= WALK_BODY_H * k for b in bodies):
                return False
            return not (callable(on_player) and on_player(q) is not None)
        side = WALK_SIDE_PX * k
        avoid = (getattr(scan, "leader_avoid_px", 35) or 0) * k
        if c is not None and avoid > 0 and math.hypot(base[0] - c[0], base[1] - c[1]) < avoid:
            # rc13.11.39 E3 (122124 f_00294: the click behind the wizard, the way shut by the party): turn the point round
            # the monster +-45 / +-90 deg, the nearest to us outside the leader's avoid circle
            vx, vy = base[0] - f[0], base[1] - f[1]
            turned = [(f[0] + vx * math.cos(a) - vy * math.sin(a), f[1] + vx * math.sin(a) + vy * math.cos(a))
                      for a in (math.pi / 4, -math.pi / 4, math.pi / 2, -math.pi / 2)]
            turned = sorted((q for q in turned if math.hypot(q[0] - c[0], q[1] - c[1]) >= avoid),
                            key=lambda q: math.hypot(q[0] - char[0], q[1] - char[1]))
            for q in turned:
                if math.hypot(q[0] - char[0], q[1] - char[1]) >= 10 * k and clear(q):
                    return q
        tries = [base, (base[0] - uy * side, base[1] + ux * side), (base[0] + uy * side, base[1] - ux * side)]
        tries += [(base[0] - ux * WALK_BACK_PX * k * i, base[1] - uy * WALK_BACK_PX * k * i) for i in range(1, 5)]
        for q in tries:
            if math.hypot(q[0] - char[0], q[1] - char[1]) >= 10 * k and clear(q):
                return q
        return None

    def _detour_point(self, char, anchor, rect):
        """rc13.11.41 R: the side point of the group - scan.detour_r_px off the leader's feet, square to our line to them,
        on the side nearer the monster's feet; None without a leader / detour_r_px 0."""
        k = rect.w / 1280.0
        r = (getattr(self.account.scan, "detour_r_px", 120) or 0) * k
        gc = self.ctx.state.get("guard_center")
        c = gc(rect.w) if callable(gc) else None
        if r <= 0 or c is None:
            return None
        dx, dy = char[0] - c[0], char[1] - c[1]
        n = math.hypot(dx, dy)
        ux, uy = (dx / n, dy / n) if n >= 1.0 else (0.0, 1.0)
        f = mob_foot(anchor, client_w=rect.w)
        sides = [(c[0] - uy * r, c[1] + ux * r), (c[0] + uy * r, c[1] - ux * r)]
        q = min(sides, key=lambda q: math.hypot(q[0] - f[0], q[1] - f[1]))
        clip = lambda p: (min(rect.w - 20 * k, max(140 * k, p[0])), min(730 * rect.h / 960.0, max(40 * k, p[1])))  # noqa
        # rc13.11.42 bosung (020142 t 72.7 / 76.7: the detour clicks moved us 0 px - a click on a body selects that person,
        # it walks nowhere): a point on a body / a box / a minimap wall moves to free ground nearby, DETOUR_SHIFTS tries
        vx, vy = q[0] - c[0], q[1] - c[1]
        tries = [q] + [(c[0] + vx * math.cos(a) * g - vy * math.sin(a) * g, c[1] + vx * math.sin(a) * g + vy * math.cos(a) * g)
                       for a, g in DETOUR_SHIFTS]
        for i, p in enumerate(tries):
            p = clip(p)
            if self._ground_free(p, anchor, k):
                self._detour_shift = i
                return p
        self._detour_shift = -1
        return clip(q)

    def _cap_check(self, anchor, held):
        """rc13.11.45 bosung2 (3): melee_max_sec without progress - ONE hover of the lock. The attack cursor on a monster
        (targeting.probe: no person / blue name) = dragged again, None (fight on); else "ground" / "corpse" / "person" /
        "no_target" (the fight ends as "cap", melee_guard skips the spot)."""
        tg, rect = self.targeting, self.ctx.rect()
        if tg is None or not hasattr(tg, "probe"):
            return "no_probe"
        tg.last_reject = None
        t = tg.probe([(int(anchor[0]), int(anchor[1]))], rect, spots=False)
        seen, rj = getattr(tg, "last_cursor", None), getattr(tg, "last_reject", None)
        cur = self.ctx.cursors
        why = (None if t is not None else "corpse" if seen is not None and getattr(cur, "is_corpse", lambda c: False)(seen)
               else ("person" if rj and str(rj[0]).startswith("player_") else "no_target") if cur.is_attack(seen)
               else "ground")
        self._event("cap_check", result=why or "attack", s=round(held, 2), point=[round(anchor[0]), round(anchor[1])])
        if why is None:
            self._dragged = None
            self._drag_to_chat(*t.screen, why="cap_check")
        return why

    def _near_since(self, fd, now):
        """rc13.11.46 Fix 2: since when the lock got no nearer - its first order (walk click or drag), then the last time
        its feet came PROGRESS_PX nearer than ever before this fight, over the walks and the drags (the fight clocks
        restart at arrival / after a walk: rc13.11.38)."""
        if getattr(self, "_order_t", None) is None:
            self._order_t = now
        if getattr(self, "_prog_best", None) is None or fd < self._prog_best - PROGRESS_PX:
            self._prog_best, self._prog_t = fd, now
        return max(self._order_t, self._prog_t)

    def _near_switch(self, char, anchor, rect, since, now):
        """rc13.11.46 Fix 2 (231700 t 18.8: the lock 162 px off at the field's edge, an orc 49 px from us, 3.2 s to
        approach_stuck): a guarding sword's lock not hit yet (``_near_ok``) that got no nearer scan.approach_stuck_sec since
        ``since`` (the order / the last progress), with a zone monster (melee_guard's guard_near_b) whose feet are within
        scan.melee_reach_px of ours -> (its point, feet px) - the fight on the lock ends "near_switch", melee_guard fights
        that one at once. None otherwise (no monster there = the .45.2 walk / detour / approach_stuck)."""
        if not getattr(self, "_near_ok", False):
            return None
        if now - since < (getattr(self.account.scan, "approach_stuck_sec", 1.5) or 1.5):
            return None
        fn = self.ctx.state.get("guard_near_b")
        nb = fn(char, anchor, rect) if callable(fn) else None
        if nb is not None:
            self._near_b = nb[0]
            self._event("near_switch", frm=[round(anchor[0]), round(anchor[1])], to=[round(nb[0][0]), round(nb[0][1])],
                        foot=round(nb[1]), s=round(now - since, 2))
        return nb

    def _hit_lost(self, rect, anchor, now):
        """rc13.11.46 bosung (1) (user: "the one you hit must die"): a hit lock whose box is gone lock_lost_sec / whose
        cap check read ground. A box within lock_track_px of the lock = it ("alive", that point); else one hover at the
        lock: the attack cursor = alive (dragged again), a corpse = dead; ground with no box round it for lock_lost_sec
        from the first such read = gone (outcome "gone_hit"). -> None (wait), ("alive", point) or (outcome, anchor,
        detail)."""
        box = self._box_near(anchor, self._track_px(rect))
        if box is not None:
            self._hit_ground_t = None
            self._event("hit_lost", result="box", point=[round(box[0]), round(box[1])])
            self._dragged = None
            self._drag_to_chat(*rect.to_screen(*box), why="hit_lost")
            return "alive", box
        kind = self._probe_at(rect, anchor)
        self.input.move(*self._chat_drop(rect))
        if kind == "corpse":
            self._event("hit_lost", result="corpse")
            return "corpse_cursor", anchor, "hit_lost: corpse at the lock"
        if kind == "attack":
            self._hit_ground_t = None
            self._alive_t = now
            self._event("hit_lost", result="attack")
            self._dragged = None
            self._drag_to_chat(*rect.to_screen(*anchor), why="hit_lost")
            return "alive", anchor
        if self._hit_ground_t is None:
            self._hit_ground_t = now
            self._event("hit_lost", result=kind or "none")
        if now - self._hit_ground_t >= self._lost_sec():
            self._signal = "box"
            return "gone_hit", anchor, f"hit lock: {kind or 'no'} cursor at it and no box within " \
                                       f"{self._track_px(rect):.0f}px for {now - self._hit_ground_t:.1f}s"
        return None

    def _no_reach(self, target, anchor, dist, fdist, held):
        """rc13.11.45 bosung2 (2): a guarding sword's lock in melee_reach_px that no order brought nearer -> "unreachable"
        (melee_guard: a bad spot, the next one now)."""
        self._event("no_reach", dist=round(dist), foot=round(fdist), s=round(held, 2),
                    detoured=bool(getattr(self, "_detoured", False)))
        if self.targeting is not None and hasattr(self.targeting, "ban"):
            self.targeting.ban(anchor, ttl=max(0.01, self._wall_ban_sec()))
        self._loss_t = time.time()
        return self._finish(target, "unreachable", anchor, f"{dist:.0f}px, no nearer for {held:.1f}s after the order")

    def _ground_free(self, q, anchor, k):
        """rc13.11.42 bosung: a walk click at ``q`` lands on free ground - no box / person under it, no minimap wall."""
        tg = getattr(self, "targeting", None)  # bare test doubles have none
        for b in list(getattr(tg, "last_monsters", None) or ()) + [tuple(anchor)]:
            if abs(q[0] - b[0]) <= WALK_BODY_W * k and abs(q[1] - b[1]) <= WALK_BODY_H * k:
                return False
        on_player = getattr(tg, "on_player", None)
        if callable(on_player) and on_player(q) is not None:
            return False
        if any(math.hypot(q[0] - m[0], q[1] - m[1]) <= MEMBER_HIT_PX * k for m in getattr(tg, "_team", None) or ()):
            return False
        mm, char = getattr(tg, "minimap", None), getattr(tg, "char", None)
        if mm is not None and char is not None and hasattr(mm, "walkable"):
            m = mm.to_mm(char, q)
            if mm.inside(m) and not mm.walkable(m):
                return False
        return True

    def _walk_better(self, anchor, char, w):
        """rc13.11.34 B3: while walking, a box hitting us or scan.near_switch_px nearer (feet to feet) than the lock,
        that targeting would take -> (point, why), else None."""
        if self._guard():  # rc13.11.45 B: a guarding sword never switches its lock
            return None
        tg = self.targeting
        sk = getattr(tg, "skip_why", None)
        lock_d = self._foot_dist(char, anchor, w)
        gap = getattr(self.account.scan, "near_switch_px", 60) * w / 1280.0
        best = None
        for p in getattr(tg, "last_monsters", None) or ():
            if (math.hypot(p[0] - anchor[0], p[1] - anchor[1]) <= LOCK_FOLLOW_RADIUS or in_self(p, char)
                    or (callable(sk) and sk(p, char) is not None)):
                continue
            hit = tg.hitting_us(p, char) if hasattr(tg, "hitting_us") else False
            skipped = self.ctx.state.get("guard_skip")
            if callable(skipped) and skipped(p):
                continue  # rc13.11.35: a zone box melee_guard skips (walled in) stays skipped
            d = self._foot_dist(char, p, w)
            if (hit or d < lock_d - gap) and (best is None or (hit, -d) > (best[2], -best[1])):
                best = (p, d, hit)
        return None if best is None else ((int(best[0][0]), int(best[0][1])), "hit" if best[2] else "nearer")

    def _walk_approach(self, target, rect, char, anchor, stop_px=None, handoff=False, detour=False):
        """rc13.11.34 B (user: "a drag from afar walks slowly - click the ground next to it, then attack"): ground
        clicks toward the lock's feet (_walk_point) every scan.walk_reclick_sec until our feet are within
        scan.melee_engage_px of its feet -> ("go", anchor, (sx, sy)). On the way: the lock lost (lock_lost_sec) = "gone"
        at once, a box near_switch_px nearer / hitting us = the new lock (event walk_switch), no nearer
        approach_stuck_sec after the first click = approach_stuck -> ("end", the _finish result). No clear ground /
        WALK_MAX_SEC = "go" (the drag walks the rest). rc13.11.38 ``handoff`` (the fight's first walk, a guarding sword):
        clicks that do not move us DRAG_STILL_SEC (in reach: approach_stuck_sec) = "go" too: never left without a drag.
        rc13.11.41 R ``detour`` (the walk after a drag that did not walk us): clicks that stand too = once round the group
        (_detour_point), then "go"."""
        scan, tg = self.account.scan, self.targeting
        k = rect.w / 1280.0
        engage = getattr(scan, "melee_engage_px", 70) * k if stop_px is None else stop_px
        lost_sec = self._lost_sec()
        stuck_sec = getattr(scan, "approach_stuck_sec", 1.5) or 1.5
        reclick = getattr(scan, "walk_reclick_sec", 0.35)  # rc13.11.36: the least gap between two clicks only
        guard = self._guard()
        self._walk_stalled = False
        t0 = box_t = best_t = time.time()
        click_t, last_pt, clicks = -1e9, None, 0
        best = self._foot_dist(char, anchor, rect.w)
        # rc13.11.36: the ground's slide (vision/drift) moves the lock's predicted spot and tells a stop / a stuck walk;
        # ground point = screen point - slide.pos
        slide, walked = Slide(), 0.0
        stop_ref, stop_t, stuck_ref, stuck_t, lock_g = (0.0, 0.0), t0, (0.0, 0.0), t0, None
        while self.ctx.running and time.time() - t0 < WALK_MAX_SEC:
            poll_escape(self.ctx)
            if not self.ctx.running:
                break
            self._beats += 1
            rect = self.ctx.rect()
            char = self.ctx.char_pos(rect)
            if self.health and self.health.check_death(rect):
                return "end", self._finish(None, "town" if getattr(self.health, "returned", False) else "char_dead")
            sh = slide.update(self._grab(rect))
            now = time.time()
            if sh is not None:
                anchor = (anchor[0] + sh[0], anchor[1] + sh[1])
                walked += math.hypot(sh[0], sh[1])
                self._guard_shift(sh)
            pos = slide.pos
            if sh is None or math.hypot(pos[0] - stop_ref[0], pos[1] - stop_ref[1]) > WALK_STOPPED_PX * k:
                stop_ref, stop_t = pos, now  # no match = no proof we stopped
            if sh is None or math.hypot(pos[0] - stuck_ref[0], pos[1] - stuck_ref[1]) > STUCK_MOVE_PX * k:
                stuck_ref, stuck_t = pos, now
            try:
                # rc13.11.38: a guarding sword takes the nearest box whichever way it walks (t 56.9: 41 px sideways = lost)
                upd = tg.track_current(rect, anchor, char=char, wait=WALK_TRACK_WAIT_SEC,
                                       **({"follow_px": self._track_px(rect)} if guard else {}))
            except Exception:
                upd = None
            if upd is not None and getattr(tg, "lock_live", True) and getattr(tg, "det_new", True) and math.hypot(
                    upd.local[0] - anchor[0], upd.local[1] - anchor[1]) <= self._track_px(rect) * max(
                    1.0, (now - box_t) / LOCK_TRACK_REF_SEC) + (walked if guard else 0.0):
                anchor = upd.local  # rc13.11.36: a new detection only (an old one is behind the slide)
                self._note_lock(anchor)
                box_t, walked = now, 0.0
            fd = self._foot_dist(char, anchor, rect.w)
            if fd <= engage:
                break
            if now - box_t >= lost_sec:
                self._signal, self._loss_t = "box", box_t
                return "end", self._finish(target, "gone", anchor, f"lock lost while walking to it, {fd:.0f}px")
            better = self._walk_better(anchor, char, rect.w)
            if better is not None:
                self._event("walk_switch", frm=[round(anchor[0]), round(anchor[1])], to=list(better[0]),
                            why=better[1], dist=round(fd))
                anchor, box_t, best_t, click_t, last_pt = better[0], now, now, -1e9, None
                walked, lock_g, stuck_ref, stuck_t = 0.0, None, pos, now
                self._order_t, self._prog_best = now, None  # rc13.11.46 Fix 2: another lock, its own clock
                best = self._foot_dist(char, anchor, rect.w)
                self._note_lock(anchor)
                continue
            if fd < best - PROGRESS_PX:
                best, best_t = fd, now
            nb = self._near_switch(char, anchor, rect, self._near_since(fd, now), now)
            if nb is not None:  # rc13.11.46 Fix 2: walking to it got no nearer, a zone monster stands next to us
                return "end", self._finish(target, "near_switch", anchor, f"{fd:.0f}px, walked no nearer "
                                                                          f"{now - best_t:.1f}s, monster {nb[1]:.0f}px from us")
            if handoff and guard and clicks and now - stuck_t >= DRAG_STILL_SEC:
                # rc13.11.39 E2 (122124: 17 approach_stuck "walked no nearer 1.6 s" round the wizard): clicks that do not
                # move us = the drag at once, whatever the distance (the game finds the way)
                self._event("walk_no_move", dist=round(fd), s=round(now - stuck_t, 2), clicks=clicks)
                dp = None if (not detour or getattr(self, "_detoured", True)) else self._detour_point(char, anchor, rect)
                if dp is not None:
                    # rc13.11.41 R (235529 t 357-361: the monster behind the wizard and 2 members, 9 left alive): round
                    # the group once - a point detour_r_px off the leader's feet on the monster's side - then the drag
                    self._detoured = True
                    self.input.click_at(*rect.to_screen(*dp))
                    self.ctx.note_walk(char, dp, rect, reason="detour")
                    self._ground_clicks += 1
                    p0, d0_t, arrived = slide.pos, time.time(), False
                    while self.ctx.running and time.time() - d0_t < DETOUR_SEC:
                        self.ctx.sleep(FIGHT_MIN_BEAT_SEC)
                        sh = slide.update(self._grab(rect))
                        if sh is not None:
                            anchor, dp = (anchor[0] + sh[0], anchor[1] + sh[1]), (dp[0] + sh[0], dp[1] + sh[1])
                            self._guard_shift(sh)
                        if math.hypot(dp[0] - char[0], dp[1] - char[1]) <= DETOUR_ARRIVE_PX * k:
                            arrived = True
                            break
                        if (time.time() - d0_t >= DETOUR_STILL_SEC
                                and math.hypot(slide.pos[0] - p0[0], slide.pos[1] - p0[1]) <= STUCK_MOVE_PX * k):
                            break  # this click does not move us either
                    moved = math.hypot(slide.pos[0] - p0[0], slide.pos[1] - p0[1])
                    self._event("detour", point=[round(dp[0]), round(dp[1])], moved=round(moved), arrived=arrived,
                                shift=getattr(self, "_detour_shift", 0),
                                s=round(time.time() - d0_t, 2), dist=round(self._foot_dist(char, anchor, rect.w)))
                    if moved > STUCK_MOVE_PX * k:
                        break  # it moved us: the drag from here (a drag that stands again = approach_stuck)
                self._walk_stalled = True
                break
            if clicks and ((guard and now - stuck_t >= stuck_sec) or (not guard and now - best_t >= stuck_sec)):
                held = now - (stuck_t if guard else best_t)
                self._event("approach_stuck", dist=round(fd), s=round(held, 2), attacked=False, mode="walk")
                if hasattr(tg, "ban"):
                    tg.ban(anchor, ttl=max(0.01, self._wall_ban_sec()))
                self._loss_t = now
                return "end", self._finish(target, "approach_stuck", anchor, f"{fd:.0f}px, walked no nearer for "
                                                                             f"{held:.1f}s")
            if self._leader_far(now, t0, anchor):
                return "end", self._finish(target, "leader_far", anchor, "the leader walked out of the move range")
            # rc13.11.36 (user: "move smoothly"): ONE click to the stop point; again only when the lock moved
            # WALK_LOCK_MOVED_PX on the ground since that click or we stopped WALK_STOPPED_SEC - no fixed pace
            ag = (anchor[0] - pos[0], anchor[1] - pos[1])
            again = (last_pt is None or (lock_g is not None and math.hypot(ag[0] - lock_g[0], ag[1] - lock_g[1])
                                         > WALK_LOCK_MOVED_PX * k) or now - stop_t >= WALK_STOPPED_SEC)
            if again and now - click_t >= reclick:
                pt = self._walk_point(char, anchor, rect.w)
                if pt is None:
                    break  # no clear ground on the way: the drag walks us there
                self.input.click_at(*rect.to_screen(*pt))
                self.ctx.note_walk(char, pt, rect, reason="attack_walk")
                if not clicks:
                    best_t = stuck_t = now  # stuck counts from the first click
                clicks, last_pt, click_t, lock_g = clicks + 1, pt, now, ag
                self._ground_clicks += 1
                stop_ref, stop_t = pos, now
            self.ctx.sleep(FIGHT_MIN_BEAT_SEC)
        self._walk_clicks = clicks
        rect = self.ctx.rect()
        return "go", anchor, rect.to_screen(*anchor)

    def engage(self, target, rect, char, force_melee=False, ring=False):
        """Attack until death/lost/stop. Always hold+drag on entry.

        ``ring`` (PLAN 0.46 B2.3): the target came from the cursor ring, not from a box - the box rules are
        replaced by the cursor rule (see RING_CHECK_SEC)."""
        if self._shoot_only() and not force_melee:
            try:
                return self.engage_ranged(target, rect, char, ring=ring)
            finally:
                self.input.release_left()  # PLAN 1.9: it may hold the button for a hand attack
        self.last_outcome = None
        pre = self._ring_pre(target, ring)
        watch = DeathWatch()
        skills = self.active_skills()
        interval = self.character.skill_interval
        anchor = target.local
        screen_x, screen_y = target.screen
        self._note_lock(anchor)

        self._fight_start = time.time()
        self._still_proof = False  # rc13.11.41 N: set per beat by the guarding melee loop only
        self._detoured = False  # rc13.11.41 R: one detour round the group a fight
        self._clicks = 0  # rc12.3: attack clicks / holds of this fight
        self._ground_clicks, self._exp_hit = 0, False  # rc13.11.38
        # rc13.11.46: a guarding sword's lock is "hit" (EXP tick / our swing / MELEE_DIST next to its live box for
        # redrag_no_hit_sec) = fought to its death (hit_lost, no approach_stuck / no_reach / cap on ground); before
        # that Fix 2 may leave it for a monster next to us (near_switch)
        self._near_ok, self._order_t, self._near_b = self._guard(), None, None
        self._prog_best, self._prog_t = None, None  # rc13.11.46 Fix 2: the lock's nearest feet px so far, since when
        self._skipped = {}
        self._reset_clicks(self._fight_start)
        self._kill_lines(during=False)
        self._dist, self._melee = math.hypot(char[0] - anchor[0], char[1] - anchor[1]), False
        self._box_gone, self._cursor_last, self._signal = 0.0, None, "box"
        melee_seen = False
        sw, fled_t, fled_note = self._kill_first(), None, False  # rc13.11.29 D / F: every hand class kills its lock first
        entry_char, entry_anchor = tuple(char), tuple(anchor)  # PLAN 1.10 B8: where the chase started
        # PLAN 1.7: a pull trip hits the monster PULL_HITS times and goes home; it is not fought to death.
        pull, pull_hits = self.pulling(anchor, char), 0
        if pull:
            self._event("pull_start", anchor=list(anchor), dist=round(self._dist),
                        steps=round((self.targeting.from_home(anchor, char) or 0) / self.targeting.step_px(), 1))
        melee_max = self.account.scan.melee_max_sec or MELEE_NO_DAMAGE_SEC  # rc13.11.30: seconds without damage
        hard_cap = getattr(self.account.scan, "melee_hard_cap_sec", 40.0) or 40.0
        # rc13.7: a hold must not walk - rc13.10: a sword fighter walks to its monster (004836: 2 fights let go)
        stand = not self.account.scan.move_range and not self.account.scan.roam and not self._sword_fighter()
        keep = self._keeping() and not pull  # rc13.5: every hand class keeps its lock until it dies
        # PLAN 0.29 / 1: the chat kill line names the monster; compare with the one we lock (when readable).
        locked_name = self.targeting.read_name(anchor) if self.targeting is not None else None
        # PLAN 0.40: the minimap says there is no way to this monster (behind a fence / hut / watchtower) ->
        # never click: blacklist the spot (60 s, minimap coordinates) and look for another target.
        # rc13.11.31 (231455: 18 of 63 fights "wall" in 0.1 s, e.g. 289 px inside the leader's zone): a monster in the
        # guard zone or coming at the leader is walked to whatever the minimap says - a real fence ends it as
        # unreachable (SWORD_UNREACH_SEC); a wall spot is skipped scan.wall_ban_sec only
        zl = getattr(self.targeting, "zone_lead", None) if self.targeting is not None else None
        zone = zl() if callable(zl) else None
        trusted = zone is not None and (zone.in_guard(anchor) or (hasattr(zone, "approaching")
                                                                   and zone.approaching(anchor)))
        if (self.targeting is not None and self._dist >= WALL_MIN_DIST and not trusted
                and self.targeting.route(anchor)[0] == "blocked"):
            self.targeting.block(anchor, ttl=max(0.01, self._wall_ban_sec()))
            mm = getattr(self.targeting, "minimap", None)
            why = mm.why_blocked(char, anchor) if mm is not None and hasattr(mm, "why_blocked") else None
            return self._finish(target, "wall", anchor, f"{self._dist:.0f}px, no way on the minimap"
                                + (f" {why}" if why else ""))
        self._detour_if_blocked(rect, char, target)
        self._kill_next()
        # rc13.11.34 B: approach_ms (the pick -> the first hit) and the walk clicks of this target
        phase = getattr(self.targeting, "last_phase", None)
        phase = phase if isinstance(phase, dict) else {}
        pick_t = phase.get("start_t") if (phase.get("start_t") or 0) >= self._fight_start - 5.0 else None
        self._approach = {"t": pick_t or self._fight_start, "d0": round(self._foot_dist(char, anchor, rect.w))}
        self._walk_clicks = 0
        # rc13.11.37: drag mode too - a sword walks to a monster past scan.drag_direct_px and drags it only within it
        stop = getattr(self.account.scan, "melee_engage_px" if self._walk_mode() else "drag_direct_px",
                       70 if self._walk_mode() else 150) * rect.w / 1280.0
        if (self._sword_fighter() and not getattr(self, "_force_drag", False) and not pre and not ring and not pull
                and self._foot_dist(char, anchor, rect.w) > stop):
            walk = self._walk_approach(target, rect, char, anchor, stop_px=stop, handoff=True)
            if walk[0] == "end":
                return walk[1]
            _go, anchor, (screen_x, screen_y) = walk
            rect = self.ctx.rect()
            char = self.ctx.char_pos(rect)
            self._dist = math.hypot(char[0] - anchor[0], char[1] - anchor[1])
            entry_char, entry_anchor = tuple(char), tuple(anchor)
        self._approach["mode"] = "walk" if self._walk_clicks else "drag"
        self._approach["clicks"] = self._walk_clicks
        # rc13.2: a reach melee class (prince / knight with a bow) on a lock "in reach" - the ground now, to see
        # at melee whether the hold walked us there (event reach_too_far, learn_reach)
        reach_frame = (self._grab(rect) if getattr(self.targeting, "reach_melee", lambda: False)()
                       and self._dist > MELEE_DIST and self.targeting.in_hand_reach(anchor, char, rect) else None)
        reach_dist = self._dist
        self._drag_to_chat(screen_x, screen_y, why="ring_now" if pre else "first", cursor=pre)
        drag0 = time.time()
        if self._order_t is None:  # rc13.11.46 Fix 2: approach_stuck_sec from the FIRST order (a walk click or this)
            self._order_t = drag0

        last_skill = 0.0
        self._spells = 0
        bursts = 0
        # PLAN 0.27: progress toward the lock (unreachable) and how long the box has been gone (kill vs gone).
        progress_t = time.time()
        best = math.hypot(char[0] - anchor[0], char[1] - anchor[1])
        detours = 0
        # rc13.11.38 (t 85.78: 2.3 s walked there, then "box gone 2.3s" on the first beat): the clocks start at arrival
        started = fight_progress_t = box_t = sword_t = drag0 if self._ground_clicks else self._fight_start
        self._cluster, self._refresh_t = False, started  # rc13.10: self_active / crowd, melee too
        sidestepped = False
        ring_t, ring_strikes = self._fight_start, 0
        dmg_t = started  # rc13.11.30: the last damage sign
        scan = self.account.scan
        stuck_sec = getattr(scan, "approach_stuck_sec", 1.5) or 1.5  # rc13.11.33 (8) / C2
        lost_sec = self._lost_sec()  # rc13.11.33 C1
        beat_t, frozen_t = 0.0, 0.0
        laps = _Laps(getattr(self.ctx, "recorder", None))
        # rc13.11.34 (2): one picture per beat for every reader (vision.capture.BeatGrabber), the slow checks every
        # scan.fight_slow_every beats, the detection read without waiting (the detector works while the beat does)
        beat = getattr(self.ctx.grabber, "begin", None)
        slow_every = max(1, int(getattr(scan, "fight_slow_every", 1) or 1))
        reach_px = getattr(scan, "melee_reach_px", 110) * rect.w / 1280.0
        attacked = False
        g = self._guard()  # rc13.11.36: fight to death (see STUCK_MOVE_PX)
        slide, slid_px = Slide(), 0.0  # the ground's slide this fight; our walk since the lock's box was last seen
        pos_ref, pos_t = (0.0, 0.0), drag0  # our ground position, since when it is there
        swung, redrags, redrag_t, walk_switches = False, 0, 0.0, 0  # rc13.11.37 (swung: see act below)
        melee_ever = False  # rc13.11.41 N: the fight's first melee_attack (never reset)
        prog_t, near, melee_seen_g = started, False, False  # rc13.11.45 D: the no-progress clock of a guarding sword
        cap_ok, near_t, near_walked = False, started, False  # rc13.11.45 bosung2: cap check passed / nearer / walked once
        hit_a, melee_since, self._hit_ground_t = False, None, None  # rc13.11.46 (see _near_ok above)
        redrag_hit = float(getattr(scan, "redrag_no_hit_sec", 2.0) or 2.0)
        try:
            while self.ctx.running and bursts < MAX_COMBAT_BURSTS:
                gap = FIGHT_MIN_BEAT_SEC - (time.time() - beat_t)  # rc13.11.33 A2: no fixed sleep, a floor only
                if gap > 0:
                    time.sleep(gap)
                beat_t = time.time()
                if callable(beat):
                    beat()
                laps.mark("pace")
                if self.__dict__.pop("_fresh_fail", False):  # rc13.11.33 B3: see _drag_to_chat
                    return self._finish(target, "no_sword_lock", anchor, "fresh next box: no attack cursor")
                if time.time() - started >= (hard_cap if melee_seen or g else MAX_FIGHT_SEC):
                    break
                if melee_seen and time.time() - dmg_t >= melee_max and not cap_ok:
                    if g and not ring:
                        # rc13.11.45 bosung2 (235812 t 193.8: a 28.9 s kill cut at 9.4 s, then another dragged): one hover
                        # of the lock - still a monster = fight on (orders every redrag_no_hit_sec) to death / hard_cap
                        cap_why = self._cap_check(anchor, time.time() - started)
                        if cap_why is None:
                            cap_ok, prog_t = True, time.time()
                            continue
                        if hit_a and cap_why in ("ground", "corpse"):
                            # rc13.11.46 bosung (2): a lock already hit is never capped - a corpse = it died; ground = the
                            # lost search (hit_lost: a box within lock_track_px, a hover, lock_lost_sec of nothing)
                            if cap_why == "corpse":
                                return self._finish(target, "corpse_cursor", anchor, "cap check: corpse at the lock")
                            cap_ok, prog_t = True, time.time()
                            lost = self._hit_lost(rect, anchor, time.time())
                            if lost is not None and lost[0] != "alive":
                                return self._finish(target, *lost)
                            continue
                        self._cap_why = cap_why
                    self._no_dmg_cap = True
                    break
                poll_escape(self.ctx)
                if not self.ctx.running:
                    break
                rect = self.ctx.rect()
                char = self.ctx.char_pos(rect)
                # PLAN 0.33: tells the detector thread a fight is running (play-area crop, lower rate).
                self.ctx.state["fight_until"] = time.monotonic() + FIGHT_HINT_SEC
                self._beats += 1  # rc13.7: fight loop rate (fight_end hz, summary fight_hz)
                slow = self._beats % slow_every == 0
                if g:  # rc13.11.36: the lock's predicted spot moves with the ground while we walk
                    sh = slide.update(self._grab(rect))
                    if sh is not None:
                        anchor = (anchor[0] + sh[0], anchor[1] + sh[1])
                        screen_x, screen_y = rect.to_screen(*anchor)
                        slid_px += math.hypot(sh[0], sh[1])
                        self._guard_shift(sh)
                    pos = slide.pos
                    if sh is None or math.hypot(pos[0] - pos_ref[0], pos[1] - pos_ref[1]) > STUCK_MOVE_PX * rect.w / 1280.0:
                        pos_ref, pos_t = pos, time.time()  # no match = no proof of a stop
                if slow and self.cure and self.cure.tick(rect):
                    self._rearm(screen_x, screen_y, why="cure")
                laps.mark("checks.cure")
                if self.health and self.health.check_death(rect):
                    return self._finish(None, "town" if getattr(self.health, "returned", False) else "char_dead")
                laps.mark("checks.health")

                if getattr(self, "_name_reject", None):  # rc13.10.2
                    return self._finish(target, "name_reject", anchor, self._name_reject)
                if self.health and getattr(self.health, "just_acted", False):
                    self._rearm(screen_x, screen_y, why="heal")
                if slow and self._buff_in_fight(rect):
                    self._rearm(screen_x, screen_y, why="buff")
                self._sync_hold()  # rc13.7: a key after the drop - cast_after_drop on the next probe
                # PLAN 0.50: danger no longer ends a fight - health heals / drinks and we keep hitting.
                if slow:
                    self._check_mp_pending(rect)
                laps.mark("checks.buff")
                if self._dragged is None:
                    # not dragged yet: the mouse sits on the lock
                    cursor = CursorProbe.current_hash()
                    sword = self.ctx.cursors.is_attack(cursor)
                    classify = getattr(self.ctx.cursors, "classify", None)
                    self._cursor_last = (classify(cursor) if callable(classify) else None) or "unknown"
                    if not sword and self.ctx.cursors.is_corpse(cursor):
                        return self._finish(target, "corpse_cursor", anchor)
                else:
                    sword = self._probe_alive(time.time())  # rc13.7: the mouse rests in the chat - the probes
                laps.mark("cursor")

                updated = None
                if self.targeting is not None:
                    try:
                        updated = self.targeting.track_current(rect, anchor, char=char, wait=FIGHT_TRACK_WAIT_SEC)
                    except Exception:
                        updated = None
                laps.mark("track")
                fresh_det = getattr(self.targeting, "det_new", True)

                if updated is not None:
                    jump = math.hypot(updated.local_x - anchor[0], updated.local_y - anchor[1])
                    # In melee the lock should barely move; a big jump means
                    # the tracker hopped to a neighbour.
                    in_melee = math.hypot(char[0] - anchor[0], char[1] - anchor[1]) <= MELEE_LOCK_DIST
                    real = getattr(self.targeting, "lock_live", True)
                    # rc13.11.33 C1: a real box farther than lock_track_px (per LOCK_TRACK_REF_SEC since the last one)
                    # is a neighbour, not the lock; rc13.11.36: + our walk since then (a guarding sword)
                    hop = (real and not ring and jump > self._track_px(rect) * max(
                        1.0, (time.time() - box_t) / LOCK_TRACK_REF_SEC) + (slid_px if g else 0.0))
                    if hop:
                        self._hop_t = time.time()
                    if (in_melee and jump > LOCK_FOLLOW_RADIUS) or hop:
                        updated = None
                    elif g and not fresh_det:
                        pass  # rc13.11.36: an old detection read again - still there, but behind the slide-corrected spot
                    else:
                        anchor = updated.local
                        screen_x, screen_y = updated.screen
                        self._note_lock(anchor)
                        # rc13.7: dragged = nothing sent (the game follows); not yet = drag it now
                        self._drag_to_chat(screen_x, screen_y, why=self._last_release)
                        if real and fresh_det:  # rc13.11.33 C1: a remembered track point (no box this read) is no
                            box_t, slid_px = time.time(), 0.0  # sign it lives; rc13.11.34: nor is the same detection

                dist = math.hypot(char[0] - anchor[0], char[1] - anchor[1])
                # PLAN 0.43: a lock held on a remembered point (the detector missed it, see targeting.lock_live)
                # keeps the fight, but only a REAL box counts as melee or as progress - a remembered point must
                # not change when a fight is written off (that is 0.40 / 0.42 wall territory).
                live = updated is not None and getattr(self.targeting, "lock_live", True)
                # PLAN 0.32: melee only while the box is in the newest detection; a stale anchor (own sprite, a pet)
                # used to hold the fight for the whole melee cap.
                # rc13.11.34 (1) (232611: 14 approach_stuck at 72-98 px with the attack cursor): the attack cursor on a
                # lock whose feet are within scan.melee_reach_px of ours is melee too
                fdist = self._foot_dist(char, anchor, rect.w)
                melee = sword and live and (dist <= MELEE_DIST or fdist <= reach_px)
                # rc13.11.36: a guarding sword counts a hit only with a swing of ours, or within MELEE_DIST while the swing
                # reader is not calibrated (g6: the attack cursor at 95 px behind a fence read as "hit", never stuck)
                if not attacked and ((melee and (not g or (self._damage_sign(time.time()) if self._self().calibrated()
                                                           else dist <= MELEE_DIST)))
                                     or (not g and self.targeting is not None and hasattr(self.targeting, "hitting_us")
                                         and self.targeting.hitting_us(anchor, char))):
                    attacked = True  # hit once = never approach_stuck again in this fight
                if melee and not melee_seen:  # PLAN 1.9: hand attacks against spells, per fight
                    self._event("melee_attack", dist=round(dist), target=list(anchor),
                                steps=getattr(self.targeting, "attack_steps", lambda: 1)())
                    ap = getattr(self, "_approach", None) or {}
                    self._event("approach", ms=round(1000 * (time.time() - ap.get("t", started))),
                                mode=ap.get("mode"), walk_clicks=ap.get("clicks", 0), d0=ap.get("d0"))
                    # PLAN 1.10 B8: hold+drag walked us to the monster. ctx.note_walk only ever saw the WANDER
                    # clicks and ctx.note_arrival (written for 1.7) had no caller at all, so a melee class
                    # accumulated no offset, read 0 steps from home and never walked back.
                    self.ctx.note_arrival(entry_char, entry_anchor, stop=dist)
                    walked = self._walked(reach_frame, self._grab(rect)) if reach_frame is not None else None
                    if walked is not None and walked >= RANGE_WALK_STEPS and not self._sword_fighter():
                        self._event("reach_too_far", dist=round(reach_dist), steps=self.targeting.attack_steps(),
                                    walked=round(walked, 1))
                        self._learn_reach(reach_dist, point=entry_anchor, char=entry_char, attack=True)
                melee_seen = melee_seen or melee
                melee_ever = melee_ever or melee
                self._dist, self._melee = dist, melee
                if not melee and dist > MELEE_DIST:  # rc13.11.30 (3 / 8): walking to it - detect at detect_fps_max
                    self.ctx.state["detect_boost_until"] = time.monotonic() + 0.6
                if melee and not g and self._damage_sign(time.time()):
                    dmg_t = time.time()
                if g and melee and not near:  # rc13.11.45 D: arrived next to it = progress (the redrag clock again)
                    prog_t = time.time()
                    if not melee_seen_g:  # the no-damage clock: from the first arrival, then EXP ticks only
                        melee_seen_g, dmg_t = True, prog_t
                near = melee
                if g and not hit_a:
                    # rc13.11.46: "hit" = our swing on it (attacked), an EXP tick with it alive while we stand within
                    # melee_reach_px of it, or MELEE_DIST next to its live box redrag_no_hit_sec
                    # the beat's own time (beat_t): no clock read of its own on every beat
                    melee_since = (melee_since or beat_t) if live and dist <= MELEE_DIST else None
                    if attacked or (getattr(self, "_exp_hit", False) and fdist <= reach_px) or (
                            melee_since is not None and beat_t - melee_since >= redrag_hit):
                        hit_a, self._near_ok = True, False
                        self._event("lock_hit", why="swing" if attacked else "exp" if self._exp_hit else "melee",
                                    s=round(beat_t - started, 2), dist=round(dist))

                kills = self._kill_lines()
                laps.mark("chat")
                if kills:
                    killed = kills[-1][1] or ""
                    match = "" if not locked_name else (" = locked" if killed == locked_name else
                                                         f" != locked {locked_name}")
                    kill_name(self.ctx, killed)  # PLAN 4.1: kills per monster
                    hard = getattr(self.ctx, "hard_case", None)
                    if not live and hard is not None:  # PLAN 0.46 / 5: killed what the detector had no box for
                        hard(rect, anchor, kind="chat_kill", src="chat")
                    return self._finish(target, "chat_kill", anchor, killed + match, lines=len(kills))
                now_d = time.time()
                self._laps = laps
                dead = self._dead_after_drag(rect, anchor, now_d, box_t, updated, ring)
                laps.mark("dead.exp")
                if self._probe_to is not None:  # rc13.8: the probe followed the monster that walked
                    anchor, box_t, self._probe_to = self._probe_to, now_d, None
                    self._note_lock(anchor)
                if g and not dead and not ring and self._dragged is not None:
                    # rc13.11.45 D (235812 t 153: 40 s without an order, the swing reader said "swinging" 94.8 %): no
                    # progress (the arrival next to it) redrag_no_hit_sec after the last order = the same lock dragged
                    # again. An EXP tick with the lock still alive (no death read) = damage (the no-damage clock again)
                    # AND the order at once - the box under the lock may be the neighbour of the one that died (rc13.11.38
                    # 003310); the same lock dragged again does no harm. The swing reader decides nothing here.
                    exp_hit, self._exp_hit = self._exp_hit, False
                    if exp_hit:
                        dmg_t = now_d
                        if not hit_a and fdist <= reach_px:
                            # rc13.11.46: an EXP tick with the lock alive and us in melee_reach_px of it = hit (231700 t 33.0:
                            # a tick 285 px off was a member's kill - A, behind the party, was never touched)
                            hit_a, self._near_ok = True, False
                            self._event("lock_hit", why="exp", s=round(now_d - started, 2), dist=round(dist))
                    sec = float(getattr(scan, "redrag_no_hit_sec", 2.0) or 0.0)
                    if exp_hit or (sec and now_d - max(prog_t, self._hold_t) >= sec):
                        why = "exp_tick" if exp_hit else "no_progress"
                        self._event("redrag", why=why, foot=round(fdist), dist=round(dist),
                                    s=round(now_d - self._hold_t, 2))
                        self._dragged = None
                        screen_x, screen_y = rect.to_screen(*anchor)
                        self._drag_to_chat(screen_x, screen_y, why=why)
                if not dead and self._leader_far(now_d, started, anchor):
                    return self._finish(target, "leader_far", anchor, "the leader walked out of the move range")
                laps.mark("body.leader")
                if dead and g and hit_a and dead[0] == "gone":
                    # rc13.11.46 bosung (1): a hit lock lost by the box rule goes through hit_lost below; the probe's
                    # "ground everywhere" (reanchor search + GONE_HOLD_SEC, box gone lock_lost_sec) is that check done
                    dead = None if str(dead[2]).startswith("box gone") else ("gone_hit",) + tuple(dead[1:])
                if dead:
                    return self._finish(target, *dead)
                if g and not ring and not hit_a and self._order_t is not None:
                    since = self._near_since(fdist, now_d)
                    nb = self._near_switch(char, anchor, rect, since, now_d)
                    if nb is not None:
                        return self._finish(target, "near_switch", anchor, f"{dist:.0f}px, no nearer "
                                            f"{now_d - since:.1f}s, monster {nb[1]:.0f}px from us")
                # alive = a probe AFTER the press saw the attack cursor (the press-time read is no proof it is still there)
                probed_alive = self._alive_t > self._hold_t + 1e-6 and self._probe_alive(now_d)
                miss_t = getattr(self, "_probe_miss_t", None)
                quick = miss_t is not None and miss_t > self._hold_t and miss_t >= box_t
                need = min(lost_sec, LOST_QUICK_SEC) if quick and not g else lost_sec
                if g and hit_a and not ring and self._dragged is not None and now_d - box_t >= lost_sec and not probed_alive:
                    lost = self._hit_lost(rect, anchor, now_d)  # rc13.11.46 bosung (1): search, hover, then gone
                    if lost is None or lost[0] == "alive":
                        if lost is not None:
                            anchor, box_t = lost[1], now_d
                            screen_x, screen_y = rect.to_screen(*anchor)
                        continue
                    return self._finish(target, *lost)
                if (not ring and self._dragged is not None and now_d - box_t >= need
                        and not probed_alive and now_d - self._hold_t >= need):
                    # rc13.11.33 C1 (161941: gone after 1.4-5.1 s): no box within lock_track_px for lock_lost_sec and no
                    # attack cursor on it since = lost, the next one now (quick_next takes the preselected box)
                    self._signal = "box"
                    self._loss_t = box_t
                    # "gone": not a kill (no proof it died), the next box is preselected
                    return self._finish(target, "gone", anchor, f"lock lost: no box within "
                                        f"{self._track_px(rect):.0f}px for {now_d - box_t:.1f}s")

                # Body stopped moving under the lock and the sword is gone: dead.
                if now_d - frozen_t >= FROZEN_SAMPLE_SEC:
                    frozen_t = now_d
                    crop = self.targeting.crop_gray_at(rect, anchor) if self.targeting is not None else None
                    body = watch.observe(crop)
                    if body == "dead" and not sword:
                        return self._finish(target, "frozen", anchor)
                laps.mark("body")

                now = time.time()
                self._box_gone = round(now - box_t, 1)
                if sword:
                    sword_t = now
                elif keep and dist <= MELEE_DIST and now - sword_t >= NO_SWORD_KEEP_SEC and not ring and not g:
                    self.targeting.block(anchor, ttl=NO_SWORD_BAN_SEC)
                    return self._finish(target, "no_sword_lock", anchor,
                                        f"no attack cursor (sword/bow) for {now - sword_t:.1f}s")
                elif not keep and dist <= MELEE_DIST and now - sword_t >= NO_SWORD_SEC and not ring and not g:
                    return self._finish(target, "lost", anchor, f"no attack cursor for {now - sword_t:.1f}s")
                if keep and not ring and not g and self.targeting.out_of_range(anchor, char, keep=True):
                    zl = getattr(self.targeting, "zone_lead", None)
                    if not sw or not (callable(zl) and zl() is not None):
                        # a standing sword (no zone) never follows a lock out of its hand reach: the game would walk
                        return self._finish(target, "lost", anchor, f"out of range at {dist:.0f}px")
                    held = self._fled_hold(anchor, char, dist, dmg_t if dmg_t > started else None, melee_max, now)
                    if held:  # rc13.11.32: next to us / hitting someone / taking our damage = never "fled"
                        fled_t = None
                        if not fled_note:
                            fled_note = True
                            self._event("fled_hold", why=held, dist=round(dist))
                    else:
                        fled_t = fled_t if fled_t is not None else now  # rc13.11.29 D: FLED_SEC out of the zone first
                    if fled_t is not None and now - fled_t >= FLED_SEC:
                        return self._finish(target, "fled", anchor, f"out of the zone {now - fled_t:.1f}s")
                else:
                    fled_t = None
                walked = self._hold_walk(rect, now, stand) if stand and dist > MELEE_DIST else None
                if walked is not None:  # rc13.7: move_range 0 - the hold walked us: let go, stop, ban 5 s
                    self._stop_hold_walk(rect, char, anchor, walked, ring)
                    return self._finish(target, "range_walk", anchor,
                                        f"{walked:.1f} steps walked at {dist:.0f}px, button let go")
                # rc13.11.41 N: stood still out of reach before the first hit = surely not swinging (read in _keep_attacking)
                self._still_proof = bool(g and not attacked and not melee_ever and fdist > reach_px
                                         and now - pos_t >= STILL_PROOF_SEC
                                         and now - self._fight_start >= SWING_CARRY_SEC)
                if self._dragged is not None and not pull and not ring:
                    # rc13.10 (mG1RN30H/20261204_010541: 6 of 18 sword fights a 15 s cap with the attack cursor,
                    # the prince standing still): our sprite still SELF_IDLE_SEC / a crowd 8 s = drag again
                    anchor = self._keep_attacking(rect, char, anchor, now)
                mk = self.ctx.state.get("guard_mark") if g and not ring and self._dragged is not None else None
                if callable(mk):  # rc13.11.39 bosung: melee_guard hovers the next zone monsters (no click)
                    mk(rect, char, anchor)
                laps.mark("rest.keep")
                if ring and now - ring_t >= RING_CHECK_SEC:
                    ring_t = now
                    ring_strikes = 0 if sword or self._ring_box(anchor) else ring_strikes + 1
                    if ring_strikes >= self._ring_strikes():
                        moved = self._ring_chase(rect, anchor)  # rc13.11.2
                        if moved is None:
                            return self._finish(target, "ring_gone", anchor,
                                                f"{ring_strikes} cursor reads without the attack cursor (sword/bow)")
                        anchor, ring_strikes = moved, 0
                        screen_x, screen_y = rect.to_screen(*moved)
                # rc13.10: the rc13.9 switch rules (near_threat / stall / hit) for melee too, every SWITCH_CHECK_SEC
                if not pull and not ring and not sw and now - getattr(self, "_melee_switch_t", 0.0) >= SWITCH_CHECK_SEC:
                    self._melee_switch_t, self._dist = now, dist
                    switched = self._switch(target, rect, char, anchor, now - started)
                    if switched is not None:
                        return switched
                # PLAN 0.39 / 6: leave a living lock only for a monster hitting us while the lock is not next to us
                # PLAN 0.43: being hit switches to anything within NEAR_KEEP, not only to a much nearer box.
                hurt = self.health is not None and getattr(self.health, "hp_falling", bool)()
                # PLAN 0.50: on a lure trip the monsters around us are the ones we gathered - never switch to them
                closer = (self.targeting.closer_than(anchor, char, hurt=hurt)
                          if self.targeting is not None and dist > MELEE_DIST
                          and not (pull and self.lure is not None) else None)
                rescue = self._rescue_point(char, anchor) if sw and not pull and not ring and slow and not g else None
                laps.mark("rest.switch")
                if rescue is not None:  # rc13.11.30 F1: the leader low + a monster at its feet = go there
                    self._left_why, self._rescue_t = "rescue", time.time()
                    return self._leave_for(target, anchor, char, rescue, "rescue", now - started)
                if closer is not None and sw and not pull:
                    if not self._kept_said:  # rc13.11.29 D: a sword kills its lock first, whatever comes nearer
                        self._kept_said = True
                        self._event("lock_kept", dist=round(dist), closer=round(math.hypot(closer[0] - char[0],
                                                                                         closer[1] - char[1])),
                                    hurt=bool(hurt))
                    closer = None
                if closer is not None and not pull and not (
                        hurt and math.hypot(closer[0] - char[0], closer[1] - char[1]) <= SWITCH_HURT_SHARE * dist):
                    closer = None  # rc13.7: kill the lock first; switch only when hit by one nearer than half
                    if not self._kept_said:
                        self._kept_said = True
                        self._event("lock_keep", dist=round(dist), hurt=bool(hurt))
                if closer is not None and not pull and self._switch_quiet(closer):
                    closer = None  # rc13.11.8 B3: one switch a HIT_SWITCH_GAP_SEC, never straight back
                if closer is not None and pull and not hurt and self._confirm_switch(rect, closer):
                    # PLAN 1.10 [a]: on a pull trip a nearer monster must not start a fight out in the field
                    # (20261128_123218: 3 of 4 trips cut at 13.2 / 18.7 / 38.1 s). Hit it once so it follows
                    # too, then carry on home. Only HP falling (the `hurt` branch below) fights on the spot.
                    sx2, sy2 = rect.to_screen(*closer)
                    self._end_attack("pull")
                    self._drag_to_chat(sx2, sy2, why="pull")
                    self.ctx.sleep(BURST_INTERVAL)
                    self._end_attack("pull")
                    self._event("pull_interrupt", why="closer", dist=round(
                        math.hypot(closer[0] - char[0], closer[1] - char[1])), lock_dist=round(dist),
                        hits=pull_hits)
                    self._lure_hit(closer, char)
                    return self._finish(target, "pulled", closer, f"closer monster pulled too, {pull_hits} hits")
                if closer is not None and self._confirm_switch(rect, closer):
                    # PLAN 0.31 / 2: always the nearest -> fight the one next to us; rehover_last confirms it.
                    self._switch_note(anchor)
                    self._finish(target, "switch", anchor, f"{closer} at "
                                 f"{math.hypot(closer[0] - char[0], closer[1] - char[1]):.0f}px, lock {dist:.0f}px")
                    self._note_lock(closer)
                    return target
                if closer is not None:
                    self._drag_to_chat(screen_x, screen_y)  # the hover said no monster there: stay on the lock
                if pull:
                    reason = self._pull_danger()
                    if reason:
                        if self.lure is not None:
                            self.lure.go_home("hp")
                        else:
                            self._event("pull_return", why="danger", detail=reason, hits=pull_hits)
                            self.ctx.state["go_home"] = True
                        return self._finish(target, "pull_danger", anchor, reason)
                    if melee:
                        pull_hits += 1
                        self._event("pull_hit", n=pull_hits, cursor=self._cursor_last, dist=round(dist))
                        if pull_hits >= PULL_HITS:
                            if self.lure is None:
                                self._event("pull_return", why="hits", detail="", hits=pull_hits)
                            self._lure_hit(anchor, char)
                            return self._finish(target, "pulled", anchor, f"{pull_hits} hits")
                # rc13.2: a reach melee class (bow) hits a lock in its hand reach from where it stands - that is
                # hitting too (153638: 9 "unreachable" after 1.5 s on locks it was shooting at)
                if melee or (sword and live and dist > MELEE_DIST and self._reach_hit(anchor, char, rect)):
                    fight_progress_t = progress_t = now  # hitting it: never no_progress / side step / unreachable
                stall = None
                if live:
                    if dist < best - PROGRESS_PX:
                        fight_progress_t = near_t = now  # closer = progress
                    if dist <= MELEE_DIST or dist < best - PROGRESS_PX:
                        best, progress_t = min(best, dist), now
                    elif g:
                        pass  # rc13.11.36: rule 3 below (our ground position), no screen-distance rule
                    elif (not melee_seen and not attacked and fdist > reach_px and self._dragged is not None
                          and not ring and now - max(progress_t, self._hold_t) >= stuck_sec):
                        # rc13.11.33 (8) / C2 (161941: "unreachable" after 6.2-6.3 s): the game walks us to it after the
                        # drag - no nearer in scan.approach_stuck_sec = stuck (a fence / a crowd), the next one; this spot
                        # is skipped scan.wall_ban_sec. rc13.11.34 (1): only on the way to it (feet past
                        # scan.melee_reach_px) and never once it was hit (232611: 38 of 114 fights, most of them hitting it)
                        held = now - max(progress_t, self._hold_t)
                        if self._sword_fighter() and walk_switches < WALK_SWITCH_MAX:
                            stall = held  # rc13.11.37: the drag did not walk us - ground clicks (below)
                        else:
                            self._event("approach_stuck", dist=round(dist), s=round(held, 2), attacked=bool(attacked),
                                        foot=round(fdist), reach=round(reach_px), mode="drag")
                            if self.targeting is not None and hasattr(self.targeting, "ban"):
                                self.targeting.ban(anchor, ttl=max(0.01, self._wall_ban_sec()))
                            self._loss_t = now
                            return self._finish(target, "approach_stuck", anchor,
                                                f"{dist:.0f}px, no nearer for {held:.1f}s")
                    elif now - progress_t > (SWORD_UNREACH_SEC if sw else UNREACH_SEC) and dist > best + 4 * PROGRESS_PX:
                        return self._finish(target, "fled" if sw else "lost", anchor, f"ran off to {dist:.0f}px")
                    elif now - progress_t > (SWORD_UNREACH_SEC if sw else NEAR_UNREACH_SEC
                                             if sword and dist <= NEAR_FIGHT_DIST else UNREACH_SEC):
                        if self.targeting is not None:
                            self.targeting.block(anchor)
                        return self._finish(target, "unreachable", anchor,
                                            f"{dist:.0f}px away for {now - progress_t:.1f}s")
                    elif now - progress_t > DETOUR_AFTER and detours < MAX_DETOURS and self._try_detour(rect, anchor):
                        detours += 1
                        progress_t = time.time()
                        self._drag_to_chat(screen_x, screen_y)

                act = drag_stall(fdist, reach_px) if g and not ring and now - pos_t >= DRAG_STILL_SEC else None
                if act and not swung:  # a swing read this fight (calibrated or not) = it is being hit
                    sa = self.ctx.state.get("self_active")
                    # rc13.11.39: from SWING_CARRY_SEC on - the last fight's swing is still on our sprite when a mark is
                    # dragged right after the kill (e2e g6: 40 s cap on a fenced one, the in-reach redrag rule never ran)
                    swung = isinstance(sa, SelfActive) and (getattr(sa, "last_swing", None) or 0.0) >= (
                        self._fight_start + SWING_CARRY_SEC)
                # rc13.11.45 bosung2 (e2e g14: a first drag that started nothing waited 2.8 s for the no-progress clock):
                # a guarding sword drags again here too, but never leaves for it (no no_sword_lock: rule 3 ends its fights)
                if act == "redrag" and not swung and (redrags < REDRAG_MAX or not g) and now - max(
                        pos_t, redrag_t) >= (REDRAG_GAP_SEC if redrags else DRAG_STILL_SEC):
                    # rc13.11.37 rule 4 (t 38.73: feet 55 px, reach 110, left as approach_stuck): in reach, no swing
                    # since the drag = drag it again; REDRAG_MAX times, then no_sword_lock
                    if redrags < REDRAG_MAX:
                        redrags, redrag_t = redrags + 1, now
                        self._event("redrag", why="in_reach", n=redrags, foot=round(fdist), dist=round(dist))
                        self._dragged = None
                        self._drag_to_chat(screen_x, screen_y, why="redrag")
                    elif now - redrag_t >= REDRAG_GAP_SEC:
                        if self.targeting is not None:
                            self.targeting.block(anchor, ttl=NO_SWORD_BAN_SEC)
                        return self._finish(target, "no_sword_lock", anchor, f"in reach {fdist:.0f}px, no swing after "
                                                                             f"{redrags} drags")
                if act == "walk" and not attacked and not hit_a and walk_switches < WALK_SWITCH_MAX:
                    stall = now - pos_t  # rc13.11.37 rule 2: the drag did not walk us - ground clicks, never dropped
                if (g and not ring and not attacked and not hit_a and stall is None and self._dragged is not None and fdist <= reach_px
                        and dist > MELEE_DIST and now - max(near_t, self._hold_t) >= stuck_sec):
                    # rc13.11.45 bosung2 (e2e g6: a fenced one in melee_reach_px fought to the 9 s cap 3 times): ordered,
                    # approach_stuck_sec no nearer, no swing of ours = not reachable. One walk (with the detour round the
                    # group when its clicks stand) first, then left - melee_guard skips the spot (bad spot) at once
                    if not swung:
                        sa = self.ctx.state.get("self_active")
                        swung = isinstance(sa, SelfActive) and (getattr(sa, "last_swing", None) or 0.0) >= (
                            self._fight_start + SWING_CARRY_SEC)
                    held = now - max(near_t, self._hold_t)
                    if not swung and not near_walked and walk_switches < WALK_SWITCH_MAX:
                        near_walked, stall = True, held
                    elif not swung:
                        return self._no_reach(target, anchor, dist, fdist, held)
                if stall is not None:
                    walk_switches += 1
                    self._event("drag_no_walk", dist=round(dist), foot=round(fdist), s=round(stall, 2), n=walk_switches)
                    walk = self._walk_approach(target, rect, char, anchor,
                                               stop_px=getattr(scan, "melee_engage_px", 70) * rect.w / 1280.0, handoff=g,
                                               detour=g)
                    if walk[0] == "end":
                        return walk[1]  # approach_stuck here = a real fence: the walk itself did not move us
                    _go, anchor, (screen_x, screen_y) = walk
                    if g and self._walk_stalled and near_walked:
                        return self._no_reach(target, anchor, dist, fdist, time.time() - pos_t)
                    if g and self._walk_stalled:
                        # rc13.11.39 E2: the drag stood AND the clicks stood = stuck (skipped zone_stuck_ban_sec)
                        held = time.time() - pos_t
                        self._event("approach_stuck", dist=round(dist), s=round(held, 2), attacked=False,
                                    foot=round(fdist), reach=round(reach_px), mode="both")
                        if self.targeting is not None and hasattr(self.targeting, "ban"):
                            self.targeting.ban(anchor, ttl=max(0.01, self._wall_ban_sec()))
                        self._loss_t = time.time()
                        return self._finish(target, "approach_stuck", anchor, f"{dist:.0f}px, neither the drag nor "
                                                                              f"the clicks moved us ({held:.1f}s)")
                    self._approach["mode"] = "walk"
                    self._approach["clicks"] = self._approach.get("clicks", 0) + self._walk_clicks
                    rect = self.ctx.rect()
                    char = self.ctx.char_pos(rect)
                    self._note_lock(anchor)
                    self._dragged = None
                    self._drag_to_chat(screen_x, screen_y, why="walk_drag")
                    drag0 = time.time()
                    box_t = progress_t = fight_progress_t = near_t = drag0
                    slid_px, best = 0.0, math.hypot(char[0] - anchor[0], char[1] - anchor[1])
                    slide, pos_ref, pos_t = Slide(), (0.0, 0.0), drag0  # the walk's slide is in the anchor already
                    continue
                if g and not attacked and not hit_a and not ring and fdist > reach_px and now - pos_t >= stuck_sec:
                    # rc13.11.36 rule 3, rc13.11.37: only after WALK_SWITCH_MAX walks handed back to the drag
                    held = now - pos_t
                    self._event("approach_stuck", dist=round(dist), s=round(held, 2), attacked=False,
                                foot=round(fdist), reach=round(reach_px), mode="drag", rule="odometry")
                    if self.targeting is not None and hasattr(self.targeting, "ban"):
                        self.targeting.ban(anchor, ttl=max(0.01, self._wall_ban_sec()))
                    self._loss_t = now
                    return self._finish(target, "approach_stuck", anchor, f"{dist:.0f}px, we did not move for "
                                                                          f"{held:.1f}s")
                if dist > MELEE_DIST and now - fight_progress_t > NO_PROGRESS_SEC and not g:
                    if self.targeting is not None:
                        self.targeting.block(anchor)
                    return self._finish(target, "no_progress", anchor,
                                        f"{now - fight_progress_t:.1f}s, sword={'yes' if sword else 'no'}")
                if dist > MELEE_DIST and now - fight_progress_t > SIDESTEP_AFTER and not sidestepped:
                    sidestepped = True
                    self._sidestep(rect, char, anchor)
                    self._drag_to_chat(screen_x, screen_y)

                if updated is None:
                    if self._die_near(anchor):
                        return self._finish(target, "die_box", anchor)
                    if (now - box_t >= BOX_GONE_FAST and not sword and not ring and dist <= NEAR_FIGHT_DIST
                            and now - box_t < BOX_GONE_SEC and not self._keeping() and not g):
                        # rc12.2: the mouse is on the lock - no box AND no attack cursor there = it died
                        self._signal = "cursor"
                        gone = self._chat_readable() and self.account.loot.mode == "auto"
                        return self._finish(target, "gone" if gone else "vanished",
                                            anchor, f"box gone {now - box_t:.1f}s, no attack cursor")
                    if (now - box_t >= max(self._gone_sec(), lost_sec if g else 0.0) and not ring and not (g and hit_a)
                            and not (sword if keep else self._near_hold(rect, anchor, char, now - box_t, sword=sword))):
                        # PLAN 0.32: no box for a second ends the fight even with the sword up (a stale attack
                        # cursor kept 16 fights of 092741 standing for 25 s). Auto-to-bag server with a readable
                        # chat: every kill writes a kill line, none came -> it walked off. Drop servers write no
                        # kill line: the fall IS the kill (its place feeds the loot walk, PLAN 0.30 / 3).
                        gone = self._chat_readable() and self.account.loot.mode == "auto"
                        return self._finish(target, "gone" if gone else "vanished",
                                            anchor, f"box gone {now - box_t:.1f}s")

                now = time.time()
                paused = now < self.ctx.state.get("skill_pause_until", 0.0)  # PLAN 0.29: "마법 사용: 실패"
                if skills and not paused and now - last_skill >= interval:
                    reach = (self.targeting.in_hand_reach(anchor, char, rect)
                             if getattr(self.targeting, "in_hand_reach", None) is not None else None)
                    key, mp = self._pick_skill(skills, rect, self._dist, now, in_reach=reach)
                    if key is not None:
                        last_skill = now
                        slot = self.account.attack(key)
                        if self.ctx.can_cast(slot.skill_id, rect) and mana.ok(self.ctx, slot.page, key, slot.mp_need):
                            anchor, fired, hold = self._cast_at_target(key, rect, char, anchor, mp_before=mp)
                            if fired:
                                screen_x, screen_y = hold
                                # the same monster again (hand or the next spell); no "lost" while the hold restarts
                                sword_t = max(sword_t, time.time() + CAST_GRACE)
                            self._note_lock(anchor)
                            self._drag_to_chat(screen_x, screen_y)
                        else:
                            self._skipped["mp_empty"] = self._skipped.get("mp_empty", 0) + 1
                laps.mark("rest.skill")
                bursts += 1

            if self.ctx.running and not melee_seen and self.targeting is not None:
                self.targeting.block(anchor)  # PLAN 0.40: 10 s next to it without ever touching it = a wall
            why = (f"no damage sign for {melee_max:.0f}s" if getattr(self, "_no_dmg_cap", False) else
                   f"hard cap {hard_cap:.0f}s" if melee_seen else None)
            cw = self.__dict__.pop("_cap_why", None)
            why = f"{why}, {cw} at the lock" if why and cw else why
            self._no_dmg_cap = False
            return self._finish(target, "cap" if self.ctx.running else "stopped",
                                anchor if self.ctx.running else None, *((why,) if why and self.ctx.running else ()))
        finally:
            self.input.release_left()
            self._laps = None
            end = getattr(self.ctx.grabber, "end", None)
            if callable(end):
                end()
        return target

    def park(self, rect, char):
        px, py = park_point(char[0], char[1])
        self.input.move(*rect.to_screen(px, py))

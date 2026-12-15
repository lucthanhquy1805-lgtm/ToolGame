"""Find something worth attacking.

Acquire is YOLOX box centers (one frame), then the sword cursor confirms.
While fighting, track_current follows the locked YOLOX box. Far from the
character it prefers the box that slid toward the character over one sitting
on the stale last-hover pixel. In melee it only follows a 32px wobble.
"""

import math
import os
import time
from dataclasses import dataclass

import cv2

from .. import hunt_maps
from ..characters.base import HOTKEYS, CombatStyle
from ..skills.policy import is_auto_enabled
from ..vision.drift import STEP_PX, reach_px, screen_steps
from ..vision.geometry import DEFENSE_RADIUS, play_max_radius
from ..vision.motion_watch import roi_motion_score
from ..vision import minimap, party_bars, yolox_mobs, zone_label
from ..vision.yolox_mobs import detect_centers
from ..winapi.cursor import CursorProbe
from ..winapi.hotkeys import poll_escape
from . import weapon
from .base import Feature
from .leader import LEADER_HIT_PX, MOB_FOOT_DY, LeaderHome, mob_foot, standing

MOTION_SETTLE = 0.05
# Gap between the two frames of the (legacy) motion grab.
FRAME_GAP = 0.08
MOVE_THRESHOLD = 4.0
CROP_HALF = 40
# Radius around the current corpse skipped by find_alternate.
EXCLUDE_CURRENT_RADIUS = 48
MOTION_DEDUPE = 18
# While locked in melee the box may only wobble this far before the lock is
# considered to have jumped to a neighbour.
LOCK_FOLLOW_RADIUS = 32
# How far along the char<-lock lane a chased box may be.
CHASE_RADIUS = 180
# Lock closer than this to the character counts as melee.
MELEE_LOCK_DIST = 64
# Max sideways distance from the lane for a chased box.
LANE_PERP_MAX = 28
# A box slightly behind the last lock (away from the character) is still ok.
ALONG_BACK = -24
# Boxes that advanced less than this toward the character are "stale".
STALE_ALONG = 20
# A missed hover point skips new candidates within this many pixels.
MISS_RADIUS = 20  # rc13.8: a hovered spot is cached +-20 px for scan.miss_ttl (corpses, party members)
# PLAN 0.27: a target the character could not walk to is skipped this long / this close.
BLOCK_TTL_WORLD = 60.0  # s, position kept in minimap odometry coordinates (PLAN 0.39: 40 -> 60)
BLOCK_TTL_LOCAL = 8.0  # s, no minimap: client coordinates, dropped as soon as the bot walks
BLOCK_RADIUS = 48  # client px
# PLAN 0.43: a monster written off while it stood within NEAR_KEEP of the character is right there, so the
# spot is only skipped for a moment (the user: near monsters must not be ignored). Far spots keep 60 s.
BLOCK_TTL_NEAR = 1.0
# rc12.7: a wall / unreachable spot is banned this long within BAN_PX, near or far (011014: the same wall box was
# picked 56 times in 11 s by the walk home; 011015: 5 unreachable in a row on one monster ~100 px away).
BAN_SEC = 15.0
BAN_PX = 40
# A YOLOX "die" box this close to a detection = the corpse itself, never a target (PLAN 0.27 / 7).
CORPSE_SKIP_RADIUS = 20
# PLAN 0.29: a "마법 사용: 실패" chat line pauses the attack skills this long.
SKILL_PAUSE_SEC = 5.0
# PLAN 0.35: that many chat failures -> the click order is wrong for this client, so try the other one once
# (hover_key_click puts the mouse on the body before the key, which selects the target first).
SPELL_FAIL_STRIKES = 3
# PLAN 1.10: the client keeps a targeted spell armed until it is clicked or cancelled, and while it is armed
# every hover reads as the aiming ellipse, so no monster can ever be confirmed by the sword cursor.
# 20261128_121828 (G1RN30H): 1916 hovers in a row read "cast" (hash fc92..., over empty ground too),
# hover_confirm_rate 0, 0 fights with 118 boxes within 230 px. This many "cast" reads in a row with no cast of
# ours running = the client is stuck: right-click to cancel (ESC is the stop key, a left click would walk).
CAST_STUCK_READS = 5
# PLAN 0.50: a box this close to the character on a lure trip is a monster following us (lure.following)
FOLLOW_PX = 150
# PLAN 0.31: a box centred this close to the character is the character itself (223510: 22 fights "sword=no" there).
# PLAN 0.33: 30, not 25 — 112040 switched 4 times to a box 26 px from the character (its own sprite).
SELF_R = 30
# rc13.2 (elf m6TSP63T/20261201_152244: locks 45 px over the char point = our own body, clicked -> a walk): our
# own sprite is an ellipse, +-SELF_W across, from SELF_DOWN under the char point (the feet) to SELF_UP over it.
SELF_W, SELF_UP, SELF_DOWN = 30, 70, 15


def in_self(p, char):
    """rc13.2: a point on our own character's body (replaces the SELF_R circle for targets)."""
    cy, ry = char[1] + (SELF_DOWN - SELF_UP) / 2, (SELF_UP + SELF_DOWN) / 2
    return ((p[0] - char[0]) / SELF_W) ** 2 + ((p[1] - cy) / ry) ** 2 <= 1.0
# Monsters this close to the character are never skipped (miss / blacklist) and come first, whatever the minimap says.
NEAR_KEEP = 100
# rc13.5: nearest first - a box farther than this from the character is taken only when none is within it
# (elf 214113 / 222441 / 154040: 4-6 fights of 46-85 took a box > 60 px farther than the nearest), and a melee guard
# always fights a box this close, even outside the guard zone (it is walking into the group).
NEAR_FIRST_PX = 150
# Extra rescans (instead of wandering off) while something stays detected within NEAR_KEEP.
NEAR_RESCANS = 3
# Another monster under this share of the lock's distance, inside MELEE_DIST, is fought first (combat switches).
SWITCH_SHARE = 0.5
# rc13.11.8 B2 (user): 1. boxes within NEAR_GROUP_PX of us, 2. boxes coming at us (nearer by APPROACH_PX than their
# match in the detection before, not farther than the one before that), 3. the rest - each nearest first.
NEAR_GROUP_PX = 120
APPROACH_PX = 6
# rc13.11.11 B2 (211703: 1 approach switch in 319 s): a box is matched to the previous detection within APPROACH_MATCH_PX
# (a walking orc moves 40-60 px between two fight detections), and two detections are enough (no third-frame check).
APPROACH_MATCH_PX = 60
# rc13.11.9 A4 (155800: 14 near_threat switches left a lock shot 1.1-13.3 s): a lock left alive is taken again (after the
# boxes next to us, before the others) while a box stands within WOUNDED_PX of where it was, for WOUNDED_SEC
NEAR_SPOTS = ((0, -18), (0, -34), (-14, -10), (14, -10))  # combat.HOVER_SPOTS less the centre
WOUNDED_SEC = 20.0
# rc13.11.10 item 1 (180121 t 8.98 / 111.8: a box 33-50 px from us, under / on our sprite, read ground on its centre; the bot
# took a 346-377 px box and near_threat came 1.5-2 s later): a box within NEAR_FOOT_PX is hovered on the side AWAY from
# us (outer edge, its sides, top) - at most FOOT_SPOTS_N reads; still no attack cursor while HP falls = dragged on the
# outer edge anyway (force_drag); spots this close are never cached as misses nor saved as negative hard cases.
NEAR_FOOT_PX = 70
FOOT_SPOTS_N = 6
# rc13.11.10 items 2 / 6: a candidate the fight confirmed (combat._plan_tick) is good this long; a plan point follows its
# box within PLAN_MATCH_PX; with no queue the boxes of a detection under QUEUE_FRAME_SEC old are hovered at once
PLAN_FRESH_SEC = 1.0
CLUSTER_BONUS_STEPS = 2  # rc13.11.33 (8, hằng số nội bộ): a box with a neighbour within pull_cluster_px costs 2 steps less
PLAN_MATCH_PX = 40
QUEUE_FRAME_SEC = 0.3
QUEUE_HOVERS = 2
WOUNDED_PX = 80
MELEE_DIST = 70
# rc12.3: a party member's body this close to a monster = it is fighting it (an elf / wizard takes it last)
TEAM_PX = 80
# rc13.2 party members (party_bars.members, melee classes only). mG1RN30H/20261201_153638: 46 of 51 "ground"
# hovers sat within 60 px of a member, 37-44 px UNDER members()' anchor (the member's own box), while 12 of 35
# "attack" hovers were that close too (a monster on the member) -> no box is dropped for being near a member:
# a "ground" hover within MEMBER_HIT_PX of one bans THAT member (followed frame to frame) MEMBER_BAN_SEC, and a box
# within MEMBER_NEAR_PX of a member's box centre (anchor + MEMBER_DY) is probed last (banned: not at all).
# Replayed on 153638 (tests/test_rc13_2.py): 46 -> 13 probes on a member, 0 attack hovers lost.
MEMBER_PX = 40  # a home click lands at least this far from a member's body (exploration._off_members)
MEMBER_DY = 40
MEMBER_NEAR_PX = 30
MEMBER_HIT_PX = 60
MEMBER_BAN_SEC = 10.0
# rc13.10.2 (해적섬, catalog strict_names): a hovered name that is no listed monster (작은 상자, a pet, an NPC) or any
# unread name inside a "Safety zone" (2 label reads in a row) -> the spot is banned this long, event name_reject
NAME_BAN_SEC = 30.0
SAFETY_READS = 2
# rc13.8: the HUD column on the left of the client (party panel, buttons) holds no monster, and the leader's
# crown over a player's head reads as a box.
# shortcut: the left HUD column is dropped whole, so a monster standing in the leftmost 130 px of the play area
# is not hovered either; widen the party panel's own band instead if a ground ever puts monsters there.
HUD_LEFT_PX = 130
CROWN_PX = 40
MEMBER_FOLLOW_PX = 80  # a banned member is the nearest member of the next frame within this
HOME_FIGHT_PX = 160  # rc12.4: session._home_fight - boxes this close are fought on a stuck walk home
# rc13.11.11 B1 (mG1RN30H/20261206_211703: 7 near_threat switches to (690, 380), 50 px right of us = the leader's HP bar
# under its crown - Lineage shows the ATTACK cursor on players; 1.5-2.6 s lost each): no hover / drag within PLAYER_PX
# of a player's HP bar + head (the crown / the bar down PLAYER_HEAD_PX) - only the top: the monsters hitting a player
# stand by its legs (e2e d: 4 orcs 30-36 px from the leader's feet). A player standing on us (its feet within
# PLAYER_ON_US_PX of ours, 211703 f_00007: a member 38 px under us) is left out, or the monsters at our feet would be.
# rc13.11.15 (101410 32x / pc03 36x target_reject player_member: the pictures show real boars 30-45 px beside a member):
# the column of a member is MEMBER_COL_PX to each side of its bar's middle, of the leader PLAYER_PX; a hover that reads the
# attack cursor and a monster's name is fought even inside it (_not_target, good for NAME_OK_SEC within NAME_OK_PX).
PLAYER_PX = 30
MEMBER_COL_PX = 22
NAME_OK_SEC = 1.5
WALK_STEPS = 0.5  # rc13.11.15 self_walk_s: steps between two minimap reads
NAME_OK_PX = 40
NAME_PROOF_LEN = 3
PLAYER_HEAD_PX = 55
PLAYER_ON_US_PX = 60


# rc13.7 (mSKCU724/225134: 26 fights picked at 239 px and dropped at 241-252 px "out of range" in 0.2-0.4 s,
# 1754 out_of_range_skips with the nearest box at 248/287/326 px q25/50/75): a box is PICKED within the reach in use
# x REACH_PICK and KEPT until it is past x REACH_KEEP (240 px -> pick <= 276, drop > 324).
REACH_PICK = 1.15
REACH_KEEP = 1.35
# rc13.8 (20261203_024358: 40 of 49 picks were the FARTHEST box in reach, 350-396 px with boxes at 183/235/296;
# 055832 dragged at 45-456 px): the reach is the MEASURED px of the Hunt tab, never steps x 20.
# rc13.10 (m6TSP63T/20261203_225311: measured by hand 487 px, rc13.9 used 260 and a 300 px pick cap -> 289
# out_of_range_skips at 302-520 px, 70 s idle with boxes): no sanity cap, no pick cap - the measure is the reach,
# corrected in the hunt by combat._learn_reach / _reach_shot (event reach_learn).
BOW_REACH_PX = 260  # nothing measured yet
SWORD_REACH_PX = 90
# rc13.10 (mG1RN30H/20261204_004836 prince: "attack range 9 steps / 176 px" with a sword): a sword reach only says
# "we are next to it" - never more than this, never learned; a sword fighter walks to anything in the guard radius
SWORD_MAX_PX = 120
REMEASURE_PX = 700  # rc13.10: a measure past this is a mistake - the Hunt tab says "Đo tầm lại" (orange)
SHOT_RAISE_MAX = 1.2  # rc13.10: a standing kill shot raises the reach in use to at most the measure x this


def iso_dist(a, b):
    """rc13.10: the hand reach is compared on the isometric ground - a screen dy counts double (a cell is 40 x 20)."""
    return math.hypot(a[0] - b[0], 2 * (a[1] - b[1]))


# rc13.10.4 (m6TSP63T/20261205_003436 elf, measured 487 px: 16.2 s idle with a box at dx -200 dy 297 = iso 627 > 559):
# the reach has two axes - horizontal (the set / learned reach above) and vertical (ctx.state["reach_v"], isometric
# px, learned in this hunt from standing shots and walks, combat._dir_learn). A point between them gets the ellipse.
# shortcut: a hand measure near horizontal (|2 dy| < H_MEASURE_SHARE x |dx|) says nothing about the vertical, which
# then starts at the measure in SCREEN px (2 x iso) until a walk lowers it; no dxy saved = the old iso circle.
H_MEASURE_SHARE = 0.5
# rc13.10.4: idle PROBE_IDLE_SEC with nothing in reach -> the nearest box within PROBE_SHARE x the reach toward it is
# dragged once as a probe (ctx.state["reach_probe"], combat._probe_result: standing = that axis grows, a walk = no
# probe at or past that distance again this hunt). Live for PROBE_TTL s.
PROBE_IDLE_SEC = 1.5
PROBE_SHARE = 1.4
PROBE_TTL = 8.0


def reach_dir(local, char):
    """rc13.10.4: "v" when the isometric vector to the point is more vertical than horizontal, else "h"."""
    return "v" if abs(2 * (local[1] - char[1])) > abs(local[0] - char[0]) else "h"


def reach_toward(local, char, h, v):
    """rc13.10.4: the isometric reach toward ``local`` on the ellipse of axes h (horizontal) and v (vertical)."""
    dx, dy2 = local[0] - char[0], 2 * (local[1] - char[1])
    d = math.hypot(dx, dy2)
    if d == 0 or h <= 0 or v <= 0:
        return h
    return 1.0 / math.hypot(dx / d / h, dy2 / d / v)


def default_v(h, scan):
    """rc13.10.4: the vertical axis before anything is learned (see H_MEASURE_SHARE)."""
    dxy = scan.attack_range_dxy or []
    if len(dxy) == 2 and abs(2 * dxy[1]) < H_MEASURE_SHARE * abs(dxy[0]):
        return 2 * h
    return h


# rc13.11.8 B1 (mG1RN30H/20261206_034115 prince bow, reach 400 typed, no hand measure: boxes at 296-348 px = iso
# 472-643 skipped 15 times; 93 old bow records killed at (376, -238) / (343, 235) / +-390-420 across, 445 px at most):
# a bow WITHOUT a hand measure (scan.attack_range_dxy empty) uses a SCREEN-px reach, never iso: per 8 sectors the
# largest of the ellipse BOW_H x BOW_V toward the point, the sector's kills in old records (SECTOR_DEFAULT, from
# tests/eval_bow_reach.py) and what this account learned (scan.reach_sectors, combat._sector_learn), capped by the
# ellipse SECTOR_MAX_H x SECTOR_MAX_V.
SECTORS = ("E", "NE", "N", "NW", "W", "SW", "S", "SE")
BOW_H, BOW_V = 440, 300
SECTOR_MAX_H, SECTOR_MAX_V = 560, 380
SECTOR_DEFAULT = (471, 445, 371, 491, 489, 451, 354, 492)  # tests/eval_bow_reach.py: max kill px a sector, 109 records


def sector(d):
    """0..7 (SECTORS) of the screen vector ``d`` = (dx, dy), y down."""
    return round(math.degrees(math.atan2(-d[1], d[0])) / 45.0) % 8


def ellipse_toward(d, h, v):
    """Screen px from the centre to the ellipse of axes h / v along ``d``."""
    n = math.hypot(*d)
    return h if n == 0 else 1.0 / math.hypot(d[0] / n / h, d[1] / n / v)


def sector_reach(d, scan, client_w=1280):
    """rc13.11.8 B1: the screen-px bow reach toward ``d`` (dx, dy from the character) without a hand measure."""
    f = client_w / 1280.0
    d = (d[0] / f, d[1] / f)
    s = sector(d)
    learned = (getattr(scan, "reach_sectors", None) or {}).get(SECTORS[s], 0)
    r = max(ellipse_toward(d, BOW_H, BOW_V), SECTOR_DEFAULT[s], learned)
    return min(r, ellipse_toward(d, SECTOR_MAX_H, SECTOR_MAX_V)) * f


def sector_mode(scan, bow):
    """A bow with no hand measure (attack_range_dxy) -> the sector reach, not the iso circle / ellipse."""
    return bow is True and len(getattr(scan, "attack_range_dxy", None) or []) != 2


def set_reach_px(steps, client_w, scan, bow=True):
    """rc13.8: the reach as it is SET (no learned value): 1 step = the melee rule, more = the measured px (rc13.10:
    isometric, see iso_dist), else the weapon's default."""
    if steps <= 1:
        return MELEE_DIST
    px = scan.attack_range_px or (BOW_REACH_PX if bow else SWORD_REACH_PX)
    if bow is False:  # a sword (None = the wizard: no weapon, no cap)
        px = min(px, SWORD_MAX_PX)
    return max(MELEE_DIST, px * client_w / 1280)


def hand_reach_px(steps, client_w, scan, bow=True):
    """Screen px (isometric, rc13.10) a hand attack of ``steps`` reaches (the Hunt tab shows this as "in use").

    1 step = MELEE_DIST. Beyond that: the reach learned in this hunt (scan.attack_range_px_learned, rc13.10: 0.9 x a
    shot that walked, up to a shot that hit standing - may pass the set reach), else the set reach."""
    reach = set_reach_px(steps, client_w, scan, bow)
    if steps <= 1:
        return reach
    learned = scan.attack_range_px_learned
    if not learned or bow is False:  # rc13.10: a sword reach is never learned
        return reach
    # rc13.6: never under 60 % of the set reach - 20, whatever an old config saved
    return max(MELEE_DIST, learned, int(0.6 * reach) - 20)


# PLAN 1.7: a caster / archer (wizard, elf) with a hunt range shoots from the start point and never walks to a
# monster; this is the farthest a spell is ever aimed on screen, whatever the range in steps says.
IN_PLACE_SHOT_PX = 350
# PLAN 0.43: a monster is remembered for TRACK_MISSES scans in a row without it, so one frame the detector
# misses does not lose the lock (recall is ~80%). Matching is nearest box within TRACK_MATCH_PX.
# shortcut: a remembered point does not move with the character, which is fine for the ~1.5 s it survives;
# only following the lock uses the remembered points, never picking a new target or counting a crowd.
HOVER_READS_MAX = 2  # rc13.11.8 B5: a hover reads the cursor at most this often (scan.hover_reads 4 cost 0.16 s a miss)
TRACK_MATCH_PX = 48
TRACK_MISSES = 3
# Longest wait in a fight beat for the detector thread's next result.
DETECT_WAIT = 0.3
CHAT_FAIL_LOG = 10.0  # s between two "chat not read" log lines
CHAT_FAIL_PNGS = 3


def pick_chase_center(last_xy, hits, char_xy=None, chase_radius=None):
    """Pick the locked monster center from YOLOX hits, or None."""
    if not hits:
        return None
    if chase_radius is None:
        chase_radius = CHASE_RADIUS
    lx, ly = int(last_xy[0]), int(last_xy[1])
    if char_xy is None:
        return hits[0]

    cx, cy = int(char_xy[0]), int(char_xy[1])
    to_char = math.hypot(cx - lx, cy - ly)
    if to_char <= MELEE_LOCK_DIST:
        for x, y in hits:
            if math.hypot(x - lx, y - ly) <= LOCK_FOLLOW_RADIUS:
                return int(x), int(y)
        return None

    inv = 1.0 / to_char
    ux, uy = (cx - lx) * inv, (cy - ly) * inv
    accepted = []
    for x, y in hits:
        dx, dy = x - lx, y - ly
        along = dx * ux + dy * uy
        perp = abs(dx * uy - dy * ux)
        if perp <= LANE_PERP_MAX and ALONG_BACK <= along <= chase_radius:
            accepted.append((along, perp, int(x), int(y)))
    if not accepted:
        return None
    moving = [item for item in accepted if item[0] > STALE_ALONG]
    pool = moving if moving else accepted
    pool.sort(key=lambda item: (item[1], item[0]))
    return pool[0][2], pool[0][3]


def pick_nearest(last_xy, hits, radius):
    """rc13.3: the hit nearest ``last_xy`` within ``radius`` px, or None."""
    best = min(hits, key=lambda p: math.hypot(p[0] - last_xy[0], p[1] - last_xy[1]), default=None)
    if best is None or math.hypot(best[0] - last_xy[0], best[1] - last_xy[1]) > radius:
        return None
    return int(best[0]), int(best[1])


def pick_retarget_stage(near_hit, full_hit):
    """Prefer a near living hit; otherwise use the full-window living hit."""
    return near_hit if near_hit is not None else full_hit


@dataclass(frozen=True)
class Target:
    """A confirmed monster position, in both local and screen coordinates."""

    local_x: int
    local_y: int
    screen_x: int
    screen_y: int

    @property
    def local(self):
        return self.local_x, self.local_y

    @property
    def screen(self):
        return self.screen_x, self.screen_y

    def distance_to(self, point):
        return math.hypot(self.local_x - point[0], self.local_y - point[1])


def seg_dist(p, a, b):
    """Distance from p to the segment a-b."""
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    vx, vy = bx - ax, by - ay
    n = vx * vx + vy * vy
    t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - ax) * vx + (p[1] - ay) * vy) / n))
    return math.hypot(p[0] - ax - t * vx, p[1] - ay - t * vy)


class TargetingFeature(Feature):
    key = "targeting"

    def __init__(self, ctx, clock=time.time):
        super().__init__(ctx)
        self.clock = clock
        self.lure = None  # PLAN 0.50: LureFeature (session) - sets the melee range while gathering
        self.last_scan_points = 0
        self.last_monsters = []
        self.last_reasons = []  # rc13.5: (px, why) of the boxes the last scan did not take
        self.last_out_points = []
        self.last_near = []  # PLAN 0.46 B2.1: extra candidates from the native-resolution near crop
        self.last_figures = []
        self.last_dies = []
        self._corpse = None
        self._last_lock = None
        self.miss_streak = 0
        self.last_skipped = 0
        self._misses = []  # (local_x, local_y, expires_at)
        # PLAN 0.27: what the last grab showed besides boxes.
        self.last_frame = None
        self.minimap = None  # vision.minimap.Minimap or None (minimap turned off in game)
        self.odo = minimap.Odometry()
        self.leader = LeaderHome(ctx, clock=self.clock)  # 3.0-L v2: the hunt start = the party leader's crown
        # rc13.11.31: the guard zone counts only boxes this targeting would really take (LeaderHome.protect)
        self.leader.real_box = lambda p: self.skip_why(p, zone=False) in (None, "self")
        self.leader.fightable = lambda p: self.skip_why(p) in (None, "self")  # on us = a threat (e2e f)
        self._zone_busy_t = self.clock()  # rc13.11.31: last time a box INSIDE the zone was a target (band_open)
        self._band_pts = []  # rc13.11.31: band points out_of_range let through this scan
        self.last_reason_subs = []  # rc13.11.31: the sub reason of every last_reasons entry (idle_reason.why)
        self.last_range_why = None
        self.char = None
        self.kill_watch = None  # vision.name_reader.KillWatcher, set by the session (zones with chat pictures)
        self.name_reader = None  # vision.name_reader.NameReader (names over monsters), set by the session
        self.chat_kills = []  # (time, name) of kill lines seen since the last pop_kills()
        self._blocked = []  # (x, y, expires_at, epoch or None for client coordinates)
        self._bans = []  # rc12.7: same shape, BAN_PX / BAN_SEC, honoured next to the character too
        self._name_bans = []  # rc13.10.2: name_gate refusals (NAME_BAN_SEC), not dropped by reset_misses
        self.detector = None  # runtime.detector.DetectorThread (PLAN 0.31), set by the session; None = detect inline
        self.confirmed = None  # rc13.11.8 B5: (local, time.time(), attack cursor hash) of the last probe that proved one
        self.last_phase = None  # rc13.11.8 B5: {detect_ms, probe_ms, frame_t, why} of the last pick (combat engage_phase)
        self._frame_t = None
        self._seen_seq = 0
        self._near_hit = False
        self._tracks = []  # PLAN 0.43: [x, y, scans missed in a row]
        self.tracked = []  # hits + the points still remembered
        self._cast_reads = 0  # PLAN 1.10: hovers in a row that read the aiming ellipse
        self.lock_live = True  # the lock's last position came from a real box, not a remembered one
        self._chat_fail_t = -CHAT_FAIL_LOG
        self._chat_fail_pngs = 0
        self.next_points = []  # rc12.2: picked during the last fight (combat), hovered first when it ends
        self.plan = []  # rc13.11.10: (point, time, attack hash or None) hovered while the last fight ran
        self.queue_after = None  # rc13.11.10: (the ended lock or None, time) - quick_next logs queue_hit / queue_miss
        self.force_drag = None  # rc13.11.10: (point, time, cursor) a foot box dragged without the attack cursor

    @property
    def scan(self):
        return self.ctx.account.scan

    def _note_miss(self, local_xy):
        """Hovered without an attack cursor: skip this spot for scan.miss_ttl."""
        self._misses.append((int(local_xy[0]), int(local_xy[1]), self.clock() + self.scan.miss_ttl))

    def _recent_miss(self, local_xy):
        now = self.clock()
        self._misses = [m for m in self._misses if m[2] > now]
        return any(
            math.hypot(local_xy[0] - mx, local_xy[1] - my) < MISS_RADIUS
            for mx, my, _ in self._misses
        )

    def _update_tracks(self, hits):
        """PLAN 0.43: hits plus the monsters the detector just stopped seeing (dropped after TRACK_MISSES)."""
        taken = [False] * len(hits)
        for tr in self._tracks:
            best, best_d = None, TRACK_MATCH_PX
            for i, (x, y) in enumerate(hits):
                if taken[i]:
                    continue
                d = math.hypot(x - tr[0], y - tr[1])
                if d <= best_d:
                    best, best_d = i, d
            if best is None:
                tr[2] += 1
            else:
                taken[best] = True
                tr[0], tr[1], tr[2] = hits[best][0], hits[best][1], 0
        self._tracks = [tr for tr in self._tracks if tr[2] < TRACK_MISSES]
        self._tracks += [[x, y, 0] for i, (x, y) in enumerate(hits) if not taken[i]]
        return list(hits) + [(tr[0], tr[1]) for tr in self._tracks if tr[2] > 0]

    def should_rescan(self):
        """Detections were seen but none confirmed, fewer than N times in a row (more while one is next to us)."""
        limit = self.scan.misses_before_wander + (NEAR_RESCANS if self._near_hit else 0)
        return 0 < self.miss_streak < limit

    def reset_misses(self):
        """Before wandering: the view shifts, so local miss spots are stale."""
        self.miss_streak = 0
        self._misses = []
        self._tracks, self.tracked = [], []  # the view shifts: remembered points are stale too
        self._blocked = [b for b in self._blocked if b[3] is not None]
        self._bans = [b for b in self._bans if b[3] is not None]

    def see(self, frame, char):
        """Everything read from one grab besides the boxes: minimap + odometry, chat kill / buff lines."""
        self.last_frame = frame
        self.char = char
        self._read_zone(frame)
        self.see_home(frame, char)
        watch = self.kill_watch
        if watch is not None and frame is not None:
            names = watch.update(frame)
            for name in names:
                self.chat_kills.append((self.clock(), name))
            rec = self.ctx.recorder
            if rec:
                rec.count("chat_frames")
            if not watch.readable:
                self._chat_fail(frame, watch.fail_reason)
            if names and rec:
                rec.count("chat_kill_lines", len(names))  # every kill line seen, to compare with the fights
            if watch.magic_fail:
                watch.magic_fail = 0
                self._magic_fail()
            if getattr(watch, "no_mp", 0):
                watch.no_mp = 0
                from . import mana  # rc13.10: the chat says no MP - the spell just pressed failed
                mana.chat_no_mp(self.ctx)
            if getattr(watch, "no_arrows", 0):
                watch.no_arrows = 0
                if not self.ctx.state.get("out_of_arrows"):
                    # rc12.5: the chat says so - no hand attack (a click would walk), the UI's red line
                    self.ctx.state["out_of_arrows"] = True
                    self.ctx.log("WARNING: the chat says out of arrows - hand attacks stopped, reload and start again")
                    if self.ctx.recorder:
                        self.ctx.recorder.event("out_of_arrows", source="chat")
            # PLAN 2.1b: "<buff>: ... ran out" chat lines; BuffFeature.tick recasts those skills at once.
            gone = watch.pop_buff_gone()
            if gone:
                self.ctx.state.setdefault("buff_gone", []).extend(gone)

    def see_home(self, frame, char):
        """Minimap + odometry + the leader's crown from one grab. rc12.5: the walk home calls it after every click
        too (021013: odometry stood still for whole walks home, scan after scan)."""
        self.minimap = minimap.read(frame)
        self.odo.update(self.minimap)
        self._count_walk()
        self.ctx.state["minimap"] = self.minimap is not None  # PLAN 0.32: the UI warns while it is off
        if frame is not None:
            self.leader.update(frame, frame.shape[1], minimap_on=self.minimap is not None, char=char, odo=self.odo)

    def _chat_fail(self, frame, reason):
        """PLAN 0.31: chat not read -> one log line per CHAT_FAIL_LOG s; the first CHAT_FAIL_PNGS lossless
        chat pictures go to the recording (raw/chat_fail_*.png) to compare with its JPEG frames."""
        rec = self.ctx.recorder
        if rec:
            rec.count("chat_unreadable")
        now = self.clock()
        if now - self._chat_fail_t < CHAT_FAIL_LOG:
            return
        self._chat_fail_t = now
        self.log(f"chat not read: {reason}")
        if rec and not getattr(rec, "light", False) and self._chat_fail_pngs < CHAT_FAIL_PNGS:
            from ..winapi.cursor import save_png

            self._chat_fail_pngs += 1
            h = frame.shape[0]
            save_png(os.path.join(rec.path, "raw", f"chat_fail_{self._chat_fail_pngs}.png"), frame[int(0.75 * h):])

    def _magic_fail(self):
        """PLAN 0.29: "마법 사용: 실패! 올바른 대상이 아니거나 취소함" in the chat -> pause attack skills, name the key.

        PLAN 0.35: the line proves the spell DID arm and was then cancelled, so it also votes on the click
        order: SPELL_FAIL_STRIKES of them switch the account from key_click to hover_key_click, once."""
        last = getattr(self.input, "last_key", None)
        ago = f"{last[0]} pressed {time.monotonic() - last[1]:.1f}s before" if last else "no key pressed yet"
        self.ctx.state["skill_pause_until"] = self.clock() + SKILL_PAUSE_SEC
        strikes = self.ctx.state.get("spell_fail_strikes", 0) + 1
        self.ctx.state["spell_fail_strikes"] = strikes
        order = self.account.cast_order
        self.log(f"chat: 마법 사용: 실패 ({ago}, #{strikes}) -> attack skills paused {SKILL_PAUSE_SEC:.0f}s")
        switched = ""
        if strikes >= SPELL_FAIL_STRIKES and order == "key_click":
            self.account.cast_order = switched = "hover_key_click"
            self.ctx.state["spell_fail_strikes"] = 0
            self.log(f"{strikes} chat failures: cast order {order} -> {switched}")
        rec = self.ctx.recorder
        if rec:
            rec.count("magic_fail")
            rec.event("spell_fail_chat", last_key=last[0] if last else None, strikes=strikes,
                      order=order, switched_to=switched or None)

    def read_name(self, local):
        """Name over the monster at a client point from the last grab (None when unreadable / no pictures)."""
        reader = self.name_reader
        if reader is None or not reader.available or self.last_frame is None:
            return None
        plate = reader.read_near(self.last_frame, (int(local[0]), int(local[1])))
        return plate["name"] if plate else None

    def pop_kills(self):
        """Kill lines seen since the last call (and forget them)."""
        out, self.chat_kills = self.chat_kills, []
        return out

    def world(self, local):
        """Odometry position of a client point, or None without the minimap."""
        if self.char is None:
            return None
        return self.odo.world(self.minimap, self.char, local)

    def step_mm(self):
        """Minimap px of one character step: measured on the game PC (scan.step_mm) or the default."""
        return self.scan.step_mm or minimap.STEP_MM

    def step_px(self, rect=None):
        """PLAN 1.7: client px of one character step (one game cell)."""
        return self.ctx.step_px(rect)

    def from_home(self, local, char=None):
        """PLAN 1.7: client px between the hunt start and a point on screen.

        The camera keeps the character in the middle, so the start sits at ``char - offset``: a point's
        distance from the start is |(local - char) + offset|. Works with the minimap off.
        """
        char = char or self.char
        if char is None:
            return None
        ox, oy = self.ctx.offset()
        return math.hypot(local[0] - char[0] + ox, local[1] - char[1] + oy)

    def range_mm(self):
        """PLAN 1.2: the hunt range in minimap px, or None (no range chosen / no minimap).

        Never smaller than melee reach, so "stay put" (1 step) still hits whatever walks into us."""
        steps = self.scan.move_range
        if not steps or self.minimap is None:
            return None
        return max(steps * self.step_mm(), MELEE_DIST / self.minimap.scale)

    def steps_from_home(self):
        """PLAN 1.7: steps between the character and the hunt start, from the accumulated walk offset.

        The minimap odometry is only a cross-check now (logged by ``home_drift``), because on 27/11 its noise
        alone read 3.3-7 steps off and sent the bot walking back and forth.
        """
        ox, oy = self.ctx.offset()
        return math.hypot(ox, oy) / self.step_px()

    def home_drift(self):
        """Steps between what the offset says and what the minimap odometry says, or None."""
        home, pos = self.ctx.state.get("home"), self.odo.pos
        if home is None or pos is None or self.minimap is None:
            return None
        odo = math.hypot(pos[0] - home[0], pos[1] - home[1]) / self.step_mm()
        return odo - self.steps_from_home()

    def in_place(self):
        """PLAN 1.7 / Giai đoạn A: a caster / archer never walks to a monster - it shoots from where it stands
        (move_range 0: never a step at all; more: only back to the leader). Only the old free hunt (scan.roam)
        lets it walk to its targets."""
        return not self.scan.roam and self.ranged()

    def guard(self):
        """Giai đoạn A: a melee class guards the leader (else the start) within move_range."""
        return not self.scan.roam and self.scan.move_range > 0 and not self.ranged()

    def shot_reach(self):
        """PLAN 1.7b: how far this character really aims - the largest "range px" of its enabled attack slots,
        or IN_PLACE_SHOT_PX when none is set. The hunt range in steps does NOT shorten it."""
        account = self.ctx.account
        account.ensure_skill_maps()
        ranges = [account.attack(key).range_px for key in HOTKEYS
                  if account.attack(key).enabled and account.attack(key).skill_id
                  and account.attack(key).range_px]
        return max(ranges) if ranges else IN_PLACE_SHOT_PX

    def has_spell(self):
        """An attack slot combat would cast (same test as CombatFeature.active_skills)."""
        account = self.ctx.account
        return any(s.enabled and s.skill_id and is_auto_enabled(s.skill_id)
                   for s in map(account.attack, account.attack_skills))

    def ranged(self):
        """A class that hits from afar (wizard spells, elf bow) - everything but the melee classes."""
        character = getattr(self.ctx, "character", None)  # replay doubles may carry no class / no style
        return getattr(character, "style", CombatStyle.MELEE) != CombatStyle.MELEE

    def attack_steps(self):
        """PLAN 1.9: steps the character hits from by hand without walking (scan.attack_range, else the class)."""
        return self.scan.attack_range or getattr(self.character, "attack_range", 1) or 1

    def reach_melee(self):
        """rc13.2: a melee class that hits from afar (prince / knight with a bow: attack_steps > 1)."""
        if getattr(self.ctx, "character", None) is None:
            return False  # replay doubles without a class
        return not self.ranged() and self.attack_steps() > 1

    def lock_keep(self):
        """rc13.2: keep the lock until it dies (AccountSettings.lock_keep_on; test doubles: off)."""
        on = getattr(self.ctx.account, "lock_keep_on", None)
        return bool(on and on())

    def in_hand_reach(self, local, char=None, rect=None, keep=False):
        """PLAN 1.9: a hand attack (click / hold) on this point hits from where we stand. rc13.7: a bow's reach x
        REACH_PICK to take a target, x REACH_KEEP (``keep``) for the lock of the fight under way.

        One step = the melee rule (MELEE_DIST: an adjacent monster's box sits up to ~1.5 cells away on screen);
        more = the bow, a circle of ``steps`` * 20 px measured on a real hunt (vision/drift.reach_px)."""
        char = char or self.char
        if char is None:
            return False
        steps = self.attack_steps()
        if steps <= 1:
            return math.hypot(local[0] - char[0], local[1] - char[1]) <= MELEE_DIST
        if self.ctx.state.get("out_of_arrows"):
            return False  # rc12.1: a click would walk to it
        if self.dir_banned(local, char):
            return False  # rc13.10.4: a shot this far that way walked us under DIR_BAN_SEC ago
        rect = rect or self.ctx.rect()
        bow = self.bow()
        if sector_mode(self.scan, bow):
            d, bound = TargetingFeature.sector_bound(self, local, char, rect.w)  # (test doubles copy this method)
            if keep:
                bound *= REACH_KEEP / REACH_PICK  # the bound is a kill already seen: no pick margin, a keep one
            probe = self.probe_live()
            if probe is not None and probe.get("sector") == sector((local[0] - char[0], local[1] - char[1])):
                bound = max(bound, probe["d"] * (REACH_KEEP if keep else 1.0))
            return d <= bound
        reach = hand_reach_px(steps, rect.w, self.scan, bow=bow)
        if reach > MELEE_DIST:  # the melee rule itself is never stretched
            if bow is not False:  # rc13.10.4: the reach toward the point (a sword stays a circle)
                reach = reach_toward(local, char, reach, self.reach_v(reach))
            if self.scan.attack_range_px_learned:  # a walk proved the reach in use: never picked past it
                reach *= REACH_KEEP / REACH_PICK if keep else 1.0
            else:
                reach *= REACH_KEEP if keep else REACH_PICK
            probe = self.probe_live()
            if probe is not None and reach_dir(local, char) == probe["dir"]:
                reach = max(reach, probe["d"] * (REACH_KEEP if keep else 1.0))  # the probe under way
        return iso_dist(local, char) <= reach  # rc13.10: isometric

    def sector_bound(self, local, char, client_w=None):
        """rc13.11.8 B1: (screen px to ``local``, the sector reach toward it) - a walk this hunt caps a sector
        (ctx.state["sector_cap"], combat._sector_walk)."""
        d = (local[0] - char[0], local[1] - char[1])
        bound = sector_reach(d, self.scan, client_w or self.ctx.rect().w)
        cap = (self.ctx.state.get("sector_cap") or {}).get(SECTORS[sector(d)])
        return math.hypot(*d), min(bound, cap) if cap else bound

    def dir_banned(self, local, char):
        """rc13.10.4: combat._dir_ban - a walk at d toward this point's direction under DIR_BAN_SEC ago, d <= here."""
        ban = (self.ctx.state.get("dir_ban") or {}).get(reach_dir(local, char))
        return ban is not None and time.monotonic() < ban[1] and iso_dist(local, char) >= ban[0]

    def reach_v(self, h):
        """rc13.10.4: the vertical axis of the hand reach in use (learned in this hunt, else default_v)."""
        return self.ctx.state.get("reach_v") or default_v(h, self.scan)

    def probe_live(self, now=None):
        """rc13.10.4: the reach probe under way (ctx.state["reach_probe"]) or None."""
        probe = self.ctx.state.get("reach_probe")
        now = time.monotonic() if now is None else now
        return probe if probe is not None and now - probe["t"] < PROBE_TTL else None

    def _reach_probe(self, rect, char):
        """rc13.10.4: see PROBE_IDLE_SEC - the box to probe the reach on, or None."""
        st, now = self.ctx.state, time.monotonic()
        if (self.attack_steps() <= 1 or self.bow() is not True or self.tank() or st.get("fight_until", 0.0) > now
                or st.get("out_of_arrows") or standing(self)):  # rc13.11.23: a probe past the reach may walk
            return None
        sectors = sector_mode(self.scan, True)
        if sectors:  # rc13.11.11 B3 (211703 t 170: probe at 506 px > 440 = a walk): the sectors learn from standing kills
            return None
        busy = max(getattr(self, "_kept_t", 0.0), st.get("fight_end_t", 0.0))
        if now - busy < PROBE_IDLE_SEC:
            return None
        h = hand_reach_px(self.attack_steps(), rect.w, self.scan, bow=True)
        v = self.reach_v(h)
        best = None
        for p in self.last_out_points:
            d, way = iso_dist(p, char), reach_dir(p, char)
            lim = reach_toward(p, char, h, v)
            if (d > PROBE_SHARE * lim or self.dir_banned(p, char) or self.is_banned(p)
                    or self._recent_miss(p) or self.is_blocked(p) or self._not_monster(p, rect)):
                continue
            if best is None or d < best[0]:
                best = (d, p, way)
        if best is None:
            return None
        st["reach_probe"] = {"p": best[1], "d": best[0], "dir": best[2], "t": now,
                             "sector": None}
        return best[1]

    def bow(self):
        """rc13.6/13.8: the weapon of the Main tab, the class style when none is set."""
        kind = getattr(self.ctx.account, "weapon_kind", None)
        if callable(kind):
            k = kind()
            return None if k is None else k == "bow"  # rc13.10: None = the wizard (no sword cap)
        return bool(self.ranged())

    def reach_in_use(self, rect=None):
        """The hand reach the hunt really uses, in client px (the Hunt tab's "in use")."""
        rect = rect or self.ctx.rect()
        return hand_reach_px(self.attack_steps(), rect.w, self.scan, bow=self.bow())

    def out_of_range(self, local, char=None, keep=False):
        """True = not a target here (see _range_why: ``last_range_why`` says which rule)."""
        why = _range_why(self, local, char, keep)
        self.last_range_why = why
        return why is not None

    def band_open(self):
        """rc13.11.31 (231455 t 79.4-83.6: a monster standing 267-285 px off for 4 s, outside the 250 zone, under the
        290 lure gap - nobody took it): nothing inside the zone to fight for scan.band_wait_sec = the band
        [zone, zone + pull_min_gap_px] is fought like the zone."""
        t = getattr(self, "_zone_busy_t", None)
        return t is not None and self.clock() - t >= getattr(self.scan, "band_wait_sec", 1.5)

    def is_band(self, p):
        return any(math.hypot(p[0] - q[0], p[1] - q[1]) <= 1.0 for q in getattr(self, "_band_pts", ()))

    def _note_zone_skip(self, p):
        """rc13.11.32: idle_reason zone_d - how far a box skipped as "zone" stood from the zone centre of THIS decision."""
        zl = getattr(self, "zone_lead", None)
        lead = zl() if callable(zl) else None
        if lead is None:
            return
        w = self.ctx.rect().w
        c, d = lead.zone_center(w), lead.guard_dist(p, w)
        if self.last_zone is None:
            self.last_zone = ([round(c[0]), round(c[1])] if c else None, [])
        if d is not None:
            self.last_zone[1].append(round(d))

    def note_zone_busy(self):
        self._zone_busy_t = self.clock()

    def skip_why(self, p, char=None, zone=True):
        """rc13.11.31: why targeting would never take the box ``p`` (None = it would): self / wall_ban / member /
        the out_of_range sub reason (zone, crown, hand_reach, ...). ``zone`` False = everything but the range."""
        char = char or self.char
        if char is not None and in_self(p, char):
            return "self"
        if self.is_banned(p):
            return "wall_ban"
        # a box on a member's own body (anchor + MEMBER_DY) or a member-banned one: never a reason to guard (231455:
        # member_ban 20 x, the member's box at the leader's feet held "leader_hit"); acquire still probes it last
        # (231455 f_00049-63: the member box at 716,378 sat 38 px OVER the anchor 721,416 - both sides are checked)
        team = [m for m, _u in getattr(self, "_member_bans", [])] + list(getattr(self, "_team", []))
        if any(math.hypot(p[0] - mx, abs(p[1] - my) - MEMBER_DY) <= MEMBER_NEAR_PX for mx, my in team):
            return "member"
        if self.on_player(p) is not None:
            return "member"
        if zone and self.out_of_range(p, char):
            return self.last_range_why or "zone"
        return None


    def guard_zone(self):
        """rc13.5: a melee guard with the leader's crown in sight measures its targets from the crown in screen px."""
        lead = getattr(self, "leader", None)
        return (self.guard() and lead is not None and lead.active() and not self.ctx.state.get("leader_lost")
                and not (self.lure is not None and self.lure.active))

    def guard_px(self, rect=None):
        rect = rect or self.ctx.rect()
        return self.scan.guard_px * rect.w / 1280.0

    def _limit_name(self):
        """rc12.3: which rule out_of_range applied, for the skip event ("steps" alone read as the attack range)."""
        if self.in_place():
            return "shot_or_hand_reach" if self.has_spell() else "hand_reach"
        if self.zone_lead() is not None:
            return f"pull zone {self.scan.pull_zone_px}px around the leader"
        if standing(self):
            return "hand_reach (standing by the leader)"
        if self.tank() and (self.leader_body() is not None or not self.scan.move_range):
            return f"guard {self.scan.tank_guard_steps} steps around the group"
        if self.scan.roam:
            return "roam"
        if not self.scan.move_range:
            return "hand_reach"
        if self.guard_zone():
            return f"guard {self.scan.guard_px}px around leader"
        home = "leader" if self.leader.active() else "start"
        return f"move_range {self.scan.move_range} from {home}"

    def block(self, local, ttl=None):
        """PLAN 0.27: the character could not reach this target -> skip the spot for a while (rc12.1: ``ttl`` s
        when given, else by distance / minimap)."""
        near = (self.char is not None
                and math.hypot(local[0] - self.char[0], local[1] - self.char[1]) <= NEAR_KEEP)
        far_ttl = BLOCK_TTL_WORLD if self.world(local) is not None else BLOCK_TTL_LOCAL
        self._blocked.append(self._entry(local, ttl or (BLOCK_TTL_NEAR if near else far_ttl)))

    def ban(self, local, ttl=None):
        """rc12.7: wall / unreachable -> never this spot again for BAN_SEC (``ttl`` s when given), even next to us."""
        self._bans.append(self._entry(local, BAN_SEC if ttl is None else ttl))

    def _entry(self, local, ttl):
        w = self.world(local)
        if w is not None:
            return (w[0], w[1], self.clock() + ttl, self.odo.epoch)
        return (local[0], local[1], self.clock() + ttl, None)

    def _hits(self, entries, local, radius):
        now = self.clock()
        entries[:] = [b for b in entries if b[2] > now and (b[3] is None or b[3] == self.odo.epoch)]
        w = self.world(local)
        for x, y, _t, epoch in entries:
            if epoch is None:
                if math.hypot(local[0] - x, local[1] - y) < radius:
                    return True
            elif w is not None and self.minimap is not None:
                if math.hypot(w[0] - x, w[1] - y) * self.minimap.scale < radius:
                    return True
        return False

    def is_blocked(self, local):
        return self._hits(self._blocked, local, BLOCK_RADIUS) or self.is_banned(local)

    def is_banned(self, local):
        return self._hits(self._bans, local, BAN_PX) or self._hits(getattr(self, "_name_bans", []), local, BAN_PX)

    def route(self, local):
        """Minimap route to a client point: "clear" / "detour" / "blocked" (+ waypoint), or (None, None)."""
        if self.minimap is None or self.char is None:
            return None, None
        return self.minimap.route(self.char, local)

    def _rec_extra(self):
        """hp/mp [cur, max] of the last HUD read for frames.jsonl (PLAN 0.27c)."""
        hp, mp = self.ctx.state.get("hp_abs"), self.ctx.state.get("mp_abs")
        out = {"hp": list(hp) if hp else None, "mp": list(mp) if mp else None,
               "minimap": self.minimap is not None}
        zl = getattr(self, "zone_lead", None)
        lead = zl() if callable(zl) else None
        if lead is not None:  # rc13.11.30 F5: what recorder.draw_zone draws (and frames.jsonl keeps)
            w = self.ctx.rect().w
            c = lead.zone_center(w)
            lock = getattr(self, "_last_lock", None)
            out["zone"] = {"c": [round(c[0], 1), round(c[1], 1)], "r": round(lead.zone_px(w), 1),
                           "stop": round(lead.stop_px(w), 1), "crown": list(lead.point) if lead.point else None,
                           "foot_dy": round(MOB_FOOT_DY * w / 1280.0, 1), "guard": bool(lead.guard_on),
                           "lock": list(lock) if lock else None, "ky": lead.iso_k()}  # rc13.11.33: the ellipse
            out["zone"]["mobs"] = [[round(f[0]), round(f[1]), lead.in_guard(p, w)]  # rc13.11.32: the decision's feet
                                   for p in self.ctx.state.get("mobs_seen") or () for f in (mob_foot(p, None, w),)]
            # rc13.11.30 (13): the leader's view frame (pull_view_pct), the lure target, the followers, other guards
            from .pull_trip import CHASE_READS, VIEW_DOWN, VIEW_HALF_W, VIEW_UP
            k = w / 1280.0 * self.scan.pull_view_pct / 100.0
            out["zone"]["view"] = [round(VIEW_HALF_W * k), round(VIEW_UP * k), round(VIEW_DOWN * k)]
            trip = self.ctx.state.get("pull_trip_obj")
            if trip is not None:
                out["zone"]["pull_target"] = [round(v) for v in trip.target] if trip.target else None
                out["zone"]["followers"] = [[round(b[0]), round(b[1])] for b, st in trip._prev if st >= CHASE_READS]
        return out

    def note_lock(self, local_xy):
        """Remember the hover we are following (name + body drop)."""
        self._last_lock = (int(local_xy[0]), int(local_xy[1]))

    def clear_lock(self):
        self._last_lock = None

    def on_start(self):
        """Drop leftover lock from a previous run (tool left open overnight)."""
        self.clear_lock()
        self.reset_misses()
        self.leader.on_start()
        self.last_scan_points = 0
        self.last_monsters = []
        self.last_figures = []
        self.next_points = []

    def on_stop(self):
        self.clear_lock()

    def rehover_last(self, rect):
        """One hover at the last follow point. Sword keeps the mob; else scan."""
        if self._last_lock is None:
            return None
        poll_escape(self.ctx)
        if not self.ctx.running:
            return None
        local_x, local_y = self._last_lock
        screen_x, screen_y = rect.to_screen(local_x, local_y)
        t0 = time.monotonic()
        self.input.move(screen_x, screen_y)
        cursor = self._hash_after_hover()
        if time.monotonic() - t0 > getattr(self.scan, "rehover_max_sec", 1.0):
            # rc13.11.31: a hover that took longer than scan.rehover_max_sec proves nothing about the lock now (the
            # picture moved meanwhile) - the lock stays for the next beat, this one goes on to quick_next / acquire
            if self.ctx.recorder:
                self.ctx.recorder.event("rehover_slow", s=round(time.monotonic() - t0, 2))
            return None
        if self.ctx.cursors.is_attack(cursor):
            return Target(local_x, local_y, screen_x, screen_y)
        self.clear_lock()
        return None

    def preselect_next(self, dead, char):
        """rc12.2: the next monster, picked from the fight's last detection while the lock dies - in the attack /
        hunt range, not blocked, not the corpse, nearest the character first."""
        pts = [p for p in self.pick_order(self.last_monsters, char)
               if math.hypot(p[0] - dead[0], p[1] - dead[1]) > LOCK_FOLLOW_RADIUS and not in_self(p, char)]
        ok = [(int(p[0]), int(p[1])) for p in pts if not self.out_of_range(p, char) and not self.is_blocked(p)]
        self._next_oor = len(pts) - len(ok)  # rc13.11.33 B1: queue_miss why next_out_of_zone
        self.next_points = ok[:2]

    def quick_next(self, rect):
        """rc12.2: hover the preselected points with ONE cursor read each (acquire reads up to hover_reads times
        and starts from a new detection); the attack cursor -> Target. One shot: the list is emptied.
        rc13.11.10 items 2 / 6, right after a fight (``queue_after``): a point the fight confirmed under PLAN_FRESH_SEC
        (targeting.plan / the switch's own hover) is taken with no hover; with no queue the newest detection's boxes (under
        QUEUE_FRAME_SEC old) are hovered instead of waiting for a new one. Events plan_ready, queue_hit / queue_miss."""
        points, self.next_points = [p for p in self.next_points if not self.is_banned(p)], []
        after, self.queue_after = self.queue_after, None
        t0, start_t = time.perf_counter(), time.time()
        char = self.ctx.state.get("char")
        proven = []
        if after is not None:
            proven = [(p, t, c) for p, t, c in self.plan if c is not None and start_t - t <= PLAN_FRESH_SEC]
            if isinstance(self.confirmed, tuple) and start_t - self.confirmed[1] <= PLAN_FRESH_SEC:
                proven.append(self.confirmed)  # the switch / near scan hover of the fight that just ended
            dead = after[0]
            boxes = [(int(p[0]), int(p[1])) for p in (self.last_monsters or ())
                     if dead is None or math.hypot(p[0] - dead[0], p[1] - dead[1]) > LOCK_FOLLOW_RADIUS]
            if char is not None and not points and self._frame_t and start_t - self._frame_t <= QUEUE_FRAME_SEC:
                points = [p for p in self.pick_order(boxes, char) if not in_self(p, char)
                          and not self.out_of_range(p, char) and not self.is_blocked(p) and not self.is_banned(p)]
            for p, t, c in sorted(proven, key=lambda e: -e[1]):  # a proven box not in the list goes last
                box = min(boxes, key=lambda q: math.hypot(q[0] - p[0], q[1] - p[1]), default=None)
                if (box is not None and math.hypot(box[0] - p[0], box[1] - p[1]) <= PLAN_MATCH_PX
                        and not any(math.hypot(box[0] - q[0], box[1] - q[1]) <= PLAN_MATCH_PX for q in points)
                        and not self.is_banned(box)):
                    points.append(box)
            top = min(proven, key=lambda e: math.hypot(e[0][0] - char[0], e[0][1] - char[1])) if proven and char else None
            if self.ctx.recorder:
                self.ctx.recorder.event("plan_ready", n=len(proven), boxes=len(points),
                                        top_dist=round(math.hypot(top[0][0] - char[0], top[0][1] - char[1]))
                                        if top else None,
                                        confirmed_age_ms=round(1000 * (start_t - top[1])) if top else None)
        self.plan = []
        target, hovers, via = None, 0, "hover"
        # rc13.11.33 (9) / B3: a sword drags the first next box at once while its detection is under
        # scan.next_box_fresh_ms old (the drag still reads the cursor right before the press: no walk on the ground)
        fresh_s = getattr(self.scan, "next_box_fresh_ms", 0) / 1000.0
        fresh = (after is not None and fresh_s > 0 and not self.bow() and self._frame_t is not None
                 and start_t - self._frame_t <= fresh_s)
        for x, y in points:
            poll_escape(self.ctx)
            if not self.ctx.running:
                return None
            screen_x, screen_y = rect.to_screen(x, y)
            known = next((e for e in proven if math.hypot(e[0][0] - x, e[0][1] - y) <= PLAN_MATCH_PX), None)
            if known is not None:
                self.confirmed, via = ((x, y), known[1], known[2]), "plan"  # combat drags it at once (_fresh)
                target = Target(x, y, screen_x, screen_y)
                break
            if fresh and not self.on_player((x, y)):
                via = "fresh"
                target = Target(x, y, screen_x, screen_y)
                break
            if hovers >= QUEUE_HOVERS:
                continue
            hovers += 1
            self.input.move(screen_x, screen_y)
            time.sleep(self.scan.hover_settle)
            cursor = CursorProbe.current_hash()
            self._record_hover((x, y), cursor)
            if self.ctx.cursors.is_attack(cursor) and not self._not_target((x, y), rect):
                self.confirmed = ((x, y), time.time(), cursor)  # rc13.11.8 B5
                target = Target(x, y, screen_x, screen_y)
                break
        if after is not None and self.ctx.recorder:
            hit = target is not None
            # rc13.11.33 B1: why acquire has to start over - next_gone (hovered, no attack cursor), next_out_of_zone
            # (boxes there, none in range), next_stale (the newest detection too old to use), none (no box at all)
            why = None if hit else ("next_gone" if hovers else "next_out_of_zone" if getattr(self, "_next_oor", 0)
                                    else "next_stale" if self.last_monsters else "none")
            self.ctx.recorder.count("queue_hit" if hit else "queue_miss")
            self.ctx.recorder.event("queue_hit" if hit else "queue_miss", via=via if hit else None,
                                    boxes=len(points), ms=round(1000 * (time.perf_counter() - t0)), why=why)
        if target is not None:
            self.pick_trace(target, char, "next")  # rc13.11.34 A3: the queued next target too
            self.last_phase = {"detect_ms": 0, "probe_ms": round(1000 * (time.perf_counter() - t0)),
                               "frame_t": self._frame_t, "why": via if via in ("plan", "fresh") else "next",
                               "start_t": start_t, "end_t": time.time()}
            self.take_wounded(target.local, char)  # rc13.11.9 A4
        return target

    def mark_corpse(self, local_xy, ttl=None):
        """No-op: corpse despawns with the name ~1.5s. A 48px skip hid live mobs."""
        pass

    def _is_corpse_blob(self, local_xy):
        return False

    def nameplate_hints(self, rect, char, radius):
        frame = self.ctx.grabber.grab_bgr(rect)
        return self.ctx.nameplates.find(frame, char[0], char[1], rect.w, rect.h, radius=radius)

    def nameplate_near(self, rect, char, local_xy, radius=EXCLUDE_CURRENT_RADIUS):
        """True if a white nameplate is still next to this fight hover."""
        max_r = play_max_radius(rect.w, rect.h, char[0], char[1])
        hints = self.nameplate_hints(rect, char, max_r)
        ax, ay = int(local_xy[0]), int(local_xy[1])
        return any(
            math.hypot(hint.x - ax, hint.y - ay) < radius
            for hint in hints
        )

    def _hunt_map_key(self):
        return getattr(self.ctx.account, "hunt_map", None) or hunt_maps.DEFAULT_MAP_KEY

    def _detect(self, rect, char, radius, wait=0.0):
        """(frame, hits, figures, dies, detect_ms) of the newest detection, hits nearest ``char`` within radius.

        PLAN 0.31: from the detector thread when it runs (``wait`` s at most for a result newer than the last one
        used; detect_ms None = already counted by the thread), else grab + detect here. Boxes on the character
        itself are dropped. The chat / minimap are read once per new picture."""
        det = self.detector
        found = det.newest(self._seen_seq, wait) if det is not None else None
        if found is not None:
            new = found.seq != self._seen_seq
            self._seen_seq = found.seq
            self._frame_t = found.t - (found.ms or 0.0) / 1000.0  # rc13.11.8 B5: when that picture was taken
            frame, figures, dies, detect_ms = found.frame, found.figures, found.dies, None
            hits = [p for p in found.hits if math.hypot(p[0] - char[0], p[1] - char[1]) <= radius]
            near = list(getattr(found, "near", ()) or ())
        else:
            new = True
            self._frame_t = time.time()
            frame = self.ctx.grabber.grab_bgr(rect)
            map_key = self._hunt_map_key()
            t0 = time.perf_counter()
            hits = detect_centers(frame, char[0], char[1], radius=radius, map_key=map_key,
                                  conf=self.scan.conf_for(map_key))
            figures, dies = list(yolox_mobs._LAST_FIGURES), list(yolox_mobs._LAST_DIES)
            near = yolox_mobs.detect_near(frame, char[0], char[1], conf=self.scan.near_conf,
                                          map_key=map_key) if self.scan.near_conf else []
            detect_ms = 1000 * (time.perf_counter() - t0)
        hits = [p for p in hits if math.hypot(p[0] - char[0], p[1] - char[1]) > SELF_R]
        # PLAN 0.46 B2.1: low-confidence boxes from the near crop are EXTRA HOVER CANDIDATES only. They stay
        # out of mobs_near / mobs_seen / tracks / closer_than: the danger crowd rule and the wall rules must
        # never fire on them (same separation as the remembered tracks of 0.43).
        self.last_near = [p for p in near
                          if math.hypot(p[0] - char[0], p[1] - char[1]) > SELF_R
                          and not any(math.hypot(p[0] - h[0], p[1] - h[1]) < MOTION_DEDUPE for h in hits)]
        # PLAN 0.40: what HealthFeature uses to see a crowd around the character (and where to step back to).
        self.ctx.state["mobs_seen"], self.ctx.state["char"] = hits, tuple(char)  # PLAN 0.41: combat._crowd
        self.ctx.state["mobs_near"] = [p for p in hits
                                       if math.hypot(p[0] - char[0], p[1] - char[1]) <= MELEE_DIST]
        self.det_new = new  # rc13.11.34: combat reads without waiting - a box seen only on a NEW detection
        if new:
            self._det_t = (getattr(self, "_det_t", [])[-4:]) + [time.time()]  # rc13.2: combat._gone_sec
            n = sum(1 for p in hits if math.hypot(p[0] - char[0], p[1] - char[1]) <= FOLLOW_PX)
            self.ctx.state["follow_counts"] = list(self.ctx.state.get("follow_counts") or ())[-1:] + [n]
            self.tracked = self._update_tracks(hits)
            self.see(frame, char)
        return frame, hits, figures, dies, detect_ms

    def candidates(self, rect, char, max_r=None):
        """YOLOX box centers, nearest first. No spiral, no nameplates."""
        if max_r is None:
            max_r = play_max_radius(rect.w, rect.h, char[0], char[1])
        unique = []
        self.last_skipped = 0
        frame, hits, figures, dies, detect_ms = self._detect(rect, char, max_r)
        rec = self.ctx.recorder
        if rec:
            rec.begin_scan()
            rec.frame(frame, hits, char=char, detect_ms=detect_ms, extra=self._rec_extra())
        near = lambda p: math.hypot(p[0] - char[0], p[1] - char[1]) <= NEAR_KEEP  # noqa: E731
        dist = lambda p: math.hypot(p[0] - char[0], p[1] - char[1])  # noqa: E731
        self._near_hit = any(near(p) for p in hits)
        self.note_snap(hits)
        skipped_px, skipped_iso = [], []  # PLAN 1.11: how far the boxes the range dropped really were, to measure the reach later
        reasons = self.last_reasons = []  # rc13.5: (px from us, why) of every box not taken (event idle_reason)
        subs = self.last_reason_subs = []  # rc13.11.31: the same boxes' sub reason (zone / crown / wall_ban ...)
        self.last_zone = None  # rc13.11.32: (zone centre, [feet px off it]) of the boxes dropped as "zone", this decision
        self._band_pts = []
        self.last_out_points = []  # rc13.7: the boxes dropped as out of range (session._reach_step)
        for tx, ty in hits:
            # Corpse skipping is disabled (see mark_corpse); kept as a hook.
            if self._is_corpse_blob((tx, ty)):
                continue
            # A standing box on a lying ("die") box is the corpse being drawn, not a new monster.
            if any(math.hypot(tx - dx, ty - dy) < CORPSE_SKIP_RADIUS for dx, dy in dies):
                reasons.append((round(dist((tx, ty))), "corpse"))
                subs.append("corpse")
                continue
            if in_self((tx, ty), char):
                continue  # rc13.2: our own body (the crowd / danger counts in _detect still see it)
            if self.out_of_range((tx, ty), char):  # PLAN 1.2: outside the hunt range
                self.last_skipped += 1
                reasons.append((round(dist((tx, ty))), "out_of_range"))
                subs.append(self.last_range_why or "out_of_range")
                if subs[-1] == "zone":
                    self._note_zone_skip((tx, ty))
                self.last_out_points.append((tx, ty))
                if rec:
                    rec.count("out_of_range_skip")
                    skipped_px.append(round(math.hypot(tx - char[0], ty - char[1])))
                    skipped_iso.append(round(iso_dist((tx, ty), char)))
                continue
            # rc13.8 (024358: 1151 hovers that were no monster, most of them 80-90 px from us = corpses and
            # party members): the miss cache counts next to the character too (the NEAR_KEEP exception is gone).
            if self.is_banned((tx, ty)) or self._recent_miss((tx, ty)) or (
                    not near((tx, ty)) and self.is_blocked((tx, ty))):
                self.last_skipped += 1
                reasons.append((round(dist((tx, ty))), "banned" if self.is_banned((tx, ty)) else
                                "missed" if self._recent_miss((tx, ty)) else "blocked"))
                subs.append("wall_ban" if self.is_banned((tx, ty)) else reasons[-1][1])
                continue
            why = self._not_monster((tx, ty), rect)  # rc13.8: HUD column / the leader's crown
            if why:
                reasons.append((round(dist((tx, ty))), why))
                subs.append("member" if why == "leader" else why)
                if rec:
                    rec.count(f"box_skip_{why}")
                continue
            if any(math.hypot(tx - ax, ty - ay) < MOTION_DEDUPE for ax, ay in unique):
                continue
            unique.append((tx, ty))
        self._read_team(frame, char)
        if self.tank():
            # rc13.10: a knight takes what threatens the group first (features/tank.order) - kept by the sorts below
            from . import tank  # here: tank imports this module
            lead = self.zone_lead()
            unique = (sorted(unique, key=lambda p: self.protect_key(lead, p, char, unique)) if lead is not None  # rc13.11.29 D
                      else tank.order(unique, self.group(), char))
        kept = self._member_split(unique)
        for p in unique:  # rc13.11.31: a box on a member-banned member is a skip with a reason too
            if p not in kept:
                reasons.append((round(dist(p)), "member"))
                subs.append("member")
        unique = kept
        lead = self.zone_lead() if hasattr(self, "zone_lead") else None
        if lead is not None and any(not self.is_band(p) for p in unique):
            self.note_zone_busy()  # a target inside the zone: the band waits band_wait_sec from now
        # rc13.5: nearest the CHARACTER first (the Giai đoạn A "nearest the leader" order is gone), and nothing beyond
        # NEAR_FIRST_PX ahead of a box within it
        if not self.tank():
            unique.sort(key=dist)
        if self.minimap is not None and not self.tank():
            # PLAN 0.27: same side of the fence first; only ordering, the walk itself decides "unreachable".
            # Straight-line test only: a BFS per box would cost up to ~30 ms each.
            # PLAN 0.31: never ahead of a monster next to the character (rc13.5: within NEAR_FIRST_PX).
            unique.sort(key=lambda p: dist(p) > NEAR_FIRST_PX and not self.minimap.clear_to(char, p))
        if not self.tank():
            unique.sort(key=lambda p: self.pick_group(p, char))  # rc13.11.8 B2 (was: NEAR_FIRST_PX first)
        # rc12.4: no party-aware order any more (rc12.3 took a member's monster last; the whole party should hit ONE
        # target, and the bar reader can be wrong) - vision/party_bars only feeds fight_end "finisher" (combat).
        if skipped_px:
            # PLAN 1.11 (user 28/11): one line per scan, not per box - 20261128_142729 skipped 1198 boxes in
            # 905 s and nothing said how far away they were, so nobody could tell a right skip from a wrong one.
            sub_n = {}
            for (_px, r), sub in zip(reasons, subs):
                if r == "out_of_range":
                    sub_n[sub] = sub_n.get(sub, 0) + 1
            rec.event("out_of_range_skip", n=len(skipped_px), nearest=min(skipped_px), why=sub_n,
                      farthest=max(skipped_px), dists=sorted(skipped_px)[:5], steps=self.attack_steps(),
                      kept=len(unique), limit=self._limit_name(), iso_nearest=min(skipped_iso),
                      reach=round(self.reach_in_use(rect)) if self.attack_steps() > 1 else None)
        if unique:
            self._kept_t = time.monotonic()
        else:
            probe = self._reach_probe(rect, char)
            if probe is not None:
                unique = [probe]
        self.last_monsters = list(unique)  # real boxes only: closer_than / the crowd rules read this
        self.last_figures = list(figures)
        self.last_dies = list(dies)
        # PLAN 0.46 B2.1: the near crop's low-confidence boxes go AFTER the real ones, so the cut at
        # scan.max_probe_points (2 on the game PC) can never drop a normal box for a low-confidence one.
        extras = [p for p in self.last_near
                  if not in_self(p, char) and not self._is_corpse_blob(p)
                  and not any(math.hypot(p[0] - dx, p[1] - dy) < CORPSE_SKIP_RADIUS for dx, dy in dies)
                  and not self.out_of_range(p, char)
                  and not self.is_banned(p)
                  and not self._recent_miss(p) and not (not near(p) and self.is_blocked(p))
                  and not self._not_monster(p, rect)
                  and not any(math.hypot(p[0] - ax, p[1] - ay) < MOTION_DEDUPE for ax, ay in unique)]
        extras = self._member_split(extras)
        self.last_scan_points = len(unique) + len(extras)
        return (unique + extras)[:self.scan.max_probe_points], max_r

    def _not_monster(self, local_xy, rect):
        """rc13.8: a box that cannot be a monster, before any hover is spent on it -> why, or None.

        The HUD column on the left (party panel / buttons, x < HUD_LEFT_PX) and the party leader's crown, which
        is drawn over a player's head and reads as a box of its own."""
        if local_xy[0] < HUD_LEFT_PX * rect.w / 1280.0:
            return "hud"
        crown = getattr(getattr(self, "leader", None), "point", None)
        if crown is not None and math.hypot(local_xy[0] - crown[0], local_xy[1] - crown[1]) <= CROWN_PX:
            return "crown"
        who = self.on_player(local_xy)
        return who if who == "leader" else None  # rc13.11.15: a box on a member is hovered, the name decides

    def on_player(self, p):
        """rc13.11.11 B1: "leader" / "member" when p is on a player's column on screen, else None."""
        ok = getattr(self, "_name_ok", None)
        if ok and time.time() - ok[1] <= NAME_OK_SEC and math.hypot(p[0] - ok[0][0], p[1] - ok[0][1]) <= NAME_OK_PX:
            return None  # rc13.11.15: a monster's name was just read there
        char = (getattr(self.ctx, "state", None) or {}).get("char")
        cols = []
        crown = getattr(getattr(self, "leader", None), "point", None)
        if crown is not None:
            cols.append(("leader", tuple(crown), self.leader_body() or tuple(crown)))
        cols += [("member", top, feet) for top, feet in getattr(self, "_players", ())]
        for who, top, feet in cols:
            if char is not None and math.hypot(feet[0] - char[0], feet[1] - char[1]) <= PLAYER_ON_US_PX:
                continue
            if seg_dist(p, top, (top[0], top[1] + PLAYER_HEAD_PX)) <= (
                    MEMBER_COL_PX if who == "member" else PLAYER_PX):
                return who
        return None

    def _strict(self):
        cat = getattr(getattr(self, "name_reader", None), "catalog", None)
        return cat if getattr(cat, "strict_names", False) else None

    def _read_zone(self, frame):
        """rc13.10.2: the HUD zone label of each seen frame -> state["safety_zone"] after SAFETY_READS in a row
        (012315 f_00330: a blue spell behind "Normal zone" read safety once). Strict catalogs only."""
        if frame is None or self._strict() is None:
            return
        reads = (getattr(self, "_zone_reads", []) + [zone_label.read(frame)])[-SAFETY_READS:]
        self._zone_reads = reads
        safe = len(reads) == SAFETY_READS and all(r == "safety" for r in reads)
        st = self.ctx.state
        if safe != bool(st.get("safety_zone")):
            st["safety_zone"] = safe
            rec = self.ctx.recorder
            if rec:
                rec.event("zone_label", safety=safe)

    def _safe(self, frame):
        """rc13.11.8: the hunt's first drags come before two zone reads - then this frame decides."""
        return bool(self.ctx.state.get("safety_zone") or (len(getattr(self, "_zone_reads", [])) < SAFETY_READS
                                                           and zone_label.read(frame) == "safety"))

    def _wild(self, entry, frame):
        """rc13.11.15: a village animal's name (늑대 / 돼지 / 도일의 개) out of the village is a misread boar (101410 t 384:
        와일드 매직 read as 늑대): refused in a Safety zone only."""
        return bool(entry.get("village")) and not self._safe(frame)

    def name_gate(self, local_xy, rect=None, frame=None):
        """rc13.10.2: in a strict_names zone the hovered name vetoes a drag (no allow-list: an unread name is fought
        outside a Safety zone): a blue name -> "player_name" (rc13.10.3), a read name that is no monster ->
        "name_not_monster", an unread name in a Safety zone -> "safety_zone". A refusal bans the spot NAME_BAN_SEC
        and records name_reject {name, why}. -> why or None."""
        cat = self._strict()
        if cat is None:
            return None
        if frame is None:
            try:
                frame = self.ctx.grabber.grab_bgr(rect or self.ctx.rect())
            except Exception:
                return None
        reader = self.name_reader
        plate = reader.read_near(frame, (int(local_xy[0]), int(local_xy[1]))) if reader.available else None
        name, why = None, None
        # rc13.10.3: a blue name = another player / a member (0 of 550 real monster hovers); red names and [..] titles
        # are not checked (pink spell glow read as red 6 times, no player sample)
        if party_bars.name_near(frame, *local_xy):
            why = "player_name"
        elif plate:
            name = plate["name"]
            entry = cat.by_name(name)
            if entry is None or not (cat.is_monster(entry["class"]) or self._wild(entry, frame)):
                why = "name_not_monster"
        elif self._safe(frame):
            why = "safety_zone"
        if why is None:
            return None
        # shortcut: kept through reset_misses (every idle beat drops screen-point bans without the minimap: e2e i1
        # re-hovered the pet 800 times); after a walk a stale 40 px spot stays skipped up to NAME_BAN_SEC
        self._name_bans.append(self._entry(local_xy, NAME_BAN_SEC))
        rec = self.ctx.recorder
        if rec:
            rec.event("name_reject", name=name, why=why, point=[int(local_xy[0]), int(local_xy[1])])
            rec.count("name_reject")
        return why

    def _not_target(self, local_xy, rect):
        """rc13.2 (152244 f180: a member's blue name "길이" under the lock, f80-82: "슬라임"): the name the hover
        shows says it is no monster - a party member (blue name: that member is banned, else the spot) or a catalog
        entry flagged no_attack / npc (the spot is banned). -> why or None. One grab after the hover."""
        on = self.on_player(local_xy)  # rc13.11.11 B1: no ban (players walk)
        self.last_reject = None  # rc13.11.42 bosung: (why, a blue name read) for melee_guard's zone count
        try:
            frame = self.ctx.grabber.grab_bgr(rect)
        except Exception:
            return on
        if on:
            # rc13.11.15: the hover read the attack cursor - a monster's name under it = the monster on the member
            reader = self.name_reader
            plate = reader.read_near(frame, (int(local_xy[0]), int(local_xy[1]))) if (
                reader is not None and reader.available) else None
            entry = reader.catalog.by_name(plate["name"]) if plate else None
            # a 1-2 syllable name is no proof: 곰 / 늑대 are read out of plain scenery (pc03 t 75: on a member's own body)
            mob = entry is not None and reader.catalog.is_monster(entry["class"]) and len(
                entry["name"].replace(" ", "")) >= NAME_PROOF_LEN
            blue = bool(party_bars.name_near(frame, *local_xy))
            if not mob or blue:
                self._note_miss(local_xy)  # not hovered again at once, no ban
                self.last_reject = (f"player_{on}", blue)
                rec = self.ctx.recorder
                if rec:
                    rec.event("target_reject", why=f"player_{on}", point=[int(local_xy[0]), int(local_xy[1])])
                    rec.count("player_skip")
                    rec.count("near_reject_member_n")
                return on
            self._name_ok = (tuple(local_xy), time.time())
        why = None
        if self._strict() is not None:  # rc13.10.3: blue names too, under the 30 s name ban
            return self.name_gate(local_xy, rect, frame)
        if party_bars.name_near(frame, *local_xy):
            why = "member_name"
        else:
            reader = self.name_reader
            plate = reader.read_near(frame, (int(local_xy[0]), int(local_xy[1]))) if (
                reader is not None and reader.available) else None
            entry = reader.catalog.by_name(plate["name"]) if plate else None
            if entry is not None and (entry.get("no_attack") or entry.get("npc")) and not self._wild(entry, frame):
                why = f"no_attack {entry['class']}"
        if why is None:
            return None
        self.last_reject = (why, why == "member_name")
        team = getattr(self, "_team", [])
        near = [m for m in team if math.hypot(m[0] - local_xy[0], m[1] - local_xy[1]) <= MEMBER_HIT_PX]
        if why == "member_name" and near:
            self._member_bans = getattr(self, "_member_bans", []) + [(near[0], time.time() + MEMBER_BAN_SEC)]
        else:
            self.ban(local_xy)
        rec = self.ctx.recorder
        if rec:
            rec.event("target_reject", why=why, point=[int(local_xy[0]), int(local_xy[1])])
            rec.count("target_reject")
        return why

    def detect_period(self):
        """rc13.2: seconds between the last new detections (the fight's real rate), None before two."""
        t = getattr(self, "_det_t", [])
        return (t[-1] - t[0]) / (len(t) - 1) if len(t) >= 2 else None

    def _read_team(self, frame, char):
        """rc13.2: party members' anchors of this frame (melee only); banned members follow them."""
        self._team = []
        try:
            team = party_bars.members(frame, char)
        except Exception:
            self._players = []
            return
        f = (frame.shape[1] if frame is not None else party_bars.BASE_W) / party_bars.BASE_W  # rc13.11.11 B1: every class
        self._players = [((x, y - party_bars.BODY_DY * f), (x, y)) for x, y in team]
        if self.ranged():
            return
        self._team = team
        self.ctx.state["team"] = list(team)  # rc13.11.30 F6: LeaderHome sees the other melee in the zone
        now, team = time.time(), self._team
        bans = [(p, u) for p, u in getattr(self, "_member_bans", []) if u > now]
        self._member_bans = [(min(team, key=lambda m: math.hypot(m[0] - p[0], m[1] - p[1]))
                              if team and min(math.hypot(m[0] - p[0], m[1] - p[1]) for m in team)
                              <= MEMBER_FOLLOW_PX else p, u) for p, u in bans]

    def _member_split(self, points):
        """rc13.2: (points to probe - those on a member's box last, those on a banned member left out)."""
        team, bans = getattr(self, "_team", []), [p for p, _u in getattr(self, "_member_bans", [])]
        on = lambda p, ms: any(math.hypot(p[0] - mx, p[1] - my - MEMBER_DY) <= MEMBER_NEAR_PX  # noqa: E731
                               for mx, my in ms)
        banned = [p for p in points if on(p, bans)]
        if banned and self.ctx.recorder:
            self.ctx.recorder.count("member_ban_skip", len(banned))
        kept = [p for p in points if p not in banned]
        return sorted(kept, key=lambda p: on(p, team))  # stable: nearest first otherwise

    def _ban_member(self, local_xy, cursor):
        """rc13.2: a "ground" hover within MEMBER_HIT_PX of a member = we hovered the member - ban it."""
        classify = getattr(self.ctx.cursors, "classify", None)
        team = getattr(self, "_team", [])
        if not team or not callable(classify) or classify(cursor) != "ground":
            return
        m = min(team, key=lambda m: math.hypot(m[0] - local_xy[0], m[1] - local_xy[1]))
        d = math.hypot(m[0] - local_xy[0], m[1] - local_xy[1])
        if d > MEMBER_HIT_PX:
            return
        self._member_bans = getattr(self, "_member_bans", []) + [(m, time.time() + MEMBER_BAN_SEC)]
        if self.ctx.recorder:
            self.ctx.recorder.event("member_ban", member=list(m), point=[int(local_xy[0]), int(local_xy[1])],
                                    dist=round(d), sec=MEMBER_BAN_SEC)
            self.ctx.recorder.count("member_ban")

    def track_current(self, rect, last_xy, search_radius=None, char=None, follow_px=None, wait=DETECT_WAIT):
        """Follow the locked YOLOX box. None if it is gone.

        rc13.3 ``follow_px`` (a ranged fight): the nearest box within follow_px of the lock, whichever way it walks
        (the chase lane is for a lock walking TO us: 214113 kept a point 58 px off an orc walking past)."""
        radius = search_radius if search_radius is not None else CHASE_RADIUS
        origin = char if char is not None else last_xy
        scan_r = play_max_radius(rect.w, rect.h, origin[0], origin[1])
        frame, hits, figures, dies, detect_ms = self._detect(rect, origin, scan_r, wait=wait)
        if self.ctx.recorder:
            self.ctx.recorder.frame(frame, hits, char=char, detect_ms=detect_ms, extra=self._rec_extra())

        self.last_monsters = list(hits)
        if getattr(self, "det_new", True):  # rc13.11.34: the same detection read again is no new snapshot
            self.note_snap(hits)  # rc13.11.10 item 4: approaching() during a fight too
        self.last_figures = list(figures)
        self.last_dies = list(dies)
        def pick(points):
            if follow_px is None:
                return pick_chase_center(last_xy, points, char_xy=char, chase_radius=radius)
            # rc13.11.11 B3 (211703 t 240: the lock slid onto the leader's column, then a 3-step walk)
            return pick_nearest(last_xy, [p for p in points if not self.on_player(p)], follow_px)

        picked = pick(hits)
        # PLAN 0.43: a scan without the box keeps the lock on the remembered point (self.tracked), but
        # ``lock_live`` says it is not a real box: only a real one counts as melee / as progress toward it.
        if picked is not None and getattr(self, "lock_live", True) is False and self.ctx.recorder:
            self.ctx.recorder.count("lock_flicker")  # rc13.2: the lock's box came back after a scan without it
        self.lock_live = picked is not None  # shortcut: not reset between fights, lock_flicker may count one extra per fight
        if picked is None and self.tracked:
            picked = pick(self.tracked)

        if picked is None:
            return None
        tx, ty = picked
        screen_x, screen_y = rect.to_screen(tx, ty)
        return Target(tx, ty, screen_x, screen_y)

    def closer_than(self, anchor, char, hurt=False):
        """PLAN 0.31 / 0.43: a monster of the last detection within NEAR_KEEP of the character and under
        SWITCH_SHARE of the lock's distance -> its point, else None. The lock's own box does not count.

        PLAN 0.43: the reach was MELEE_DIST (70 px), so a monster at ~100 px was ignored while the bot walked to
        one 300 px away - 11 of 21 such frames in 090350 + 225217 (tests/test_near_miss.py). ``hurt`` (HP falling:
        something is hitting us) fights anything that close, whatever the lock's distance."""
        lock_d = math.hypot(anchor[0] - char[0], anchor[1] - char[1])
        for x, y in self.last_monsters:  # nearest first
            d = math.hypot(x - char[0], y - char[1])
            if d > NEAR_KEEP or (not hurt and d >= SWITCH_SHARE * lock_d):
                return None
            if self._recent_miss((x, y)):
                continue  # PLAN 0.32: hovering it already said "no monster" (own sprite / pet): no switch
            if not in_self((x, y), char) and math.hypot(x - anchor[0], y - anchor[1]) > LOCK_FOLLOW_RADIUS:
                return int(x), int(y)
        return None

    def _attack_cursor(self):
        return self.ctx.cursors.is_attack(CursorProbe.current_hash())

    def crop_gray_at(self, rect, local_xy, half=CROP_HALF):
        """Gray crop around a local client point, or None if empty."""
        frame = self.ctx.grabber.grab_bgr(rect)
        x, y = int(local_xy[0]), int(local_xy[1])
        x0, y0 = max(0, x - half), max(0, y - half)
        x1, y1 = min(rect.w, x + half), min(rect.h, y + half)
        crop = frame[y0:y1, x0:x1]
        if crop.size == 0:
            return None
        return cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)

    def is_roi_moving(self, rect, local_xy, threshold=MOVE_THRESHOLD, half=CROP_HALF):
        """True if two grabs ~MOTION_SETTLE apart differ enough at local_xy."""
        first = self.crop_gray_at(rect, local_xy, half=half)
        if first is None:
            return False
        time.sleep(MOTION_SETTLE)
        second = self.crop_gray_at(rect, local_xy, half=half)
        if second is None:
            return False
        return roi_motion_score(first, second) >= threshold

    def _hash_after_hover(self):
        """Read the cursor a few times; the sword often lands after the first."""
        scan = self.scan
        settle, retry = scan.hover_settle, scan.hover_retry
        if (getattr(self.ctx, "state", None) or {}).get("melee_guard"):
            # rc13.11.40 I (220627 hover_settle 0: the sword on 10 % of the hovers; 222257 at 40 ms: 86 %): a guarding
            # sword waits at least guard_hover_settle_ms whatever the shared setting says
            floor = getattr(scan, "guard_hover_settle_ms", 40) / 1000.0
            settle, retry = max(settle, floor), max(retry, floor)
        time.sleep(settle)
        cursor = None
        for attempt in range(min(scan.hover_reads, HOVER_READS_MAX)):
            if attempt:
                time.sleep(retry)
            cursor = CursorProbe.current_hash()
            if self.ctx.cursors.is_attack(cursor) or self.ctx.cursors.is_corpse(cursor):
                return cursor
        return cursor

    def _note_cast_stuck(self, kind):
        """PLAN 1.10: see CAST_STUCK_READS. Called with the classified cursor of every probe hover."""
        if kind != "cast" or self.clock() < self.ctx.state.get("casting_until", 0.0):
            self._cast_reads = 0
            return
        self._cast_reads += 1
        if self._cast_reads < CAST_STUCK_READS:
            return
        self._cast_reads = 0
        self.input.click_right()
        self.log(f"the aiming ellipse was on {CAST_STUCK_READS} hovers in a row with no cast of ours - "
                 f"cancelled it with a right click (nothing can be confirmed while a spell is armed)")
        rec = self.ctx.recorder
        if rec:
            rec.count("cast_stuck")
            rec.event("cast_stuck", reads=CAST_STUCK_READS)

    def _record_hover(self, local_xy, cursor):
        classify = getattr(self.ctx.cursors, "classify", None)
        kind = (classify(cursor) if callable(classify) else None) or "unknown"
        self._note_cast_stuck(kind)
        # rc13.5: which attack cursor - the sword or the arrow (weapon_mismatch after 5 in a row that do not fit)
        arm = weapon.note(self.ctx, cursor) if kind == "attack" and hasattr(self.ctx, "state") else None
        rec = self.ctx.recorder
        if rec:
            rec.hover(local_xy, kind, cursor=cursor, **({"weapon": arm} if arm else {}))
            if kind != "attack":
                # rc13.8: hover_not_monster by reason, and the box the hover disproved is a negative training
                # case for the next model (orc_v5). Never while a fight runs: the grab + write costs time.
                rec.count(f"not_monster_{kind}")
                hard = getattr(self.ctx, "hard_case", None)
                if (hard is not None and self.ctx.state.get("fight_until", 0.0) <= time.monotonic()
                        and not self._at_feet(local_xy)):
                    hard(self.ctx.rect(), local_xy, kind="negative", src=f"hover_{kind}", negative=True)
            seen = getattr(self.ctx, "seen", None)
            if seen is not None and cursor and CursorProbe.last_print == cursor:
                seen.add(cursor, CursorProbe.last_legacy, CursorProbe.last_image, local_xy,
                         record=rec.path, frame=rec._scan_frame)

    def probe(self, points, rect, spots=True):
        """Hover each point until the attack cursor shows up."""
        self.last_cursor = None  # rc13.11.38: what the last point read (melee_guard: a corpse is not hovered again)
        for local_x, local_y in points:
            poll_escape(self.ctx)
            if not self.ctx.running:
                return None
            if self._is_corpse_blob((local_x, local_y)):
                continue
            screen_x, screen_y = rect.to_screen(local_x, local_y)
            self.input.move(screen_x, screen_y)
            cursor = self._hash_after_hover()
            self._record_hover((local_x, local_y), cursor)
            self.last_cursor = cursor
            if not self.ctx.cursors.is_attack(cursor) and not getattr(self.ctx.cursors, "is_corpse", lambda c: False)(cursor):
                spot = self._near_spots((local_x, local_y)) if spots else None  # rc13.11.9 A1: a box next to us, up its body
                if spot is not None:
                    (local_x, local_y), cursor = spot
                    self.last_cursor = cursor
                    screen_x, screen_y = rect.to_screen(local_x, local_y)
                elif (self._at_feet((local_x, local_y)) and self.ctx.state.get("hp_falling")
                      and not self.bow()):  # rc13.11.15: a bow never presses without the attack cursor (101410 t 126.6: it walked)
                    edge = self._foot_spots((local_x, local_y), self.ctx.state["char"])[:1]
                    if edge:  # rc13.11.10 item 1: hit while it stands on us - drag its outer edge anyway
                        self.force_drag = (edge[0], time.time(), cursor)
                        self.confirmed = (edge[0], time.time(), cursor)  # combat's first-drag path (_fresh)
                        if self.ctx.recorder:
                            self.ctx.recorder.event("foot_force", point=list(edge[0]))
                        return Target(*edge[0], *rect.to_screen(*edge[0]))
            if self.ctx.cursors.is_attack(cursor) and self._not_target((local_x, local_y), rect):
                continue  # rc13.2: the attack cursor on a member / a summoned pet
            if self.ctx.cursors.is_attack(cursor):
                # PLAN 0.46 / 5: a monster the sword cursor proves while the detector has no box there is a
                # training case (ctx.hard_case drops it when a real box is in range).
                hard = getattr(self.ctx, "hard_case", None)  # test doubles have no recorder stack
                if hard is not None:
                    hard(rect, (local_x, local_y), kind="probe", src="probe")
                self.confirmed = ((local_x, local_y), time.time(), cursor)
                return Target(local_x, local_y, screen_x, screen_y)
            if not self._at_feet((local_x, local_y)):  # rc13.11.10: a spot at our feet is tried again next scan
                self._note_miss((local_x, local_y))
            self._ban_member((local_x, local_y), cursor)
        return None

    def _count_walk(self):
        """rc13.11.15 summary self_walk_s: how long a bow's character moved (minimap odometry) during the hunt."""
        now, pos, was = time.time(), self.odo.pos, getattr(self, "_walk_at", None)
        self._walk_at = (now, pos, self.odo.epoch)
        if was is None or pos is None or was[1] is None or was[2] != self.odo.epoch or now - was[0] > 2.0:
            return
        steps = math.hypot(pos[0] - was[1][0], pos[1] - was[1][1]) / self.step_mm()
        if steps >= WALK_STEPS and self.bow() and self.ctx.recorder:
            self.ctx.recorder.count("self_walk_s", now - was[0])

    def _at_feet(self, p):
        char = (getattr(self.ctx, "state", None) or {}).get("char")
        return char is not None and math.hypot(p[0] - char[0], p[1] - char[1]) <= NEAR_FOOT_PX

    def _foot_spots(self, p, char):
        """rc13.11.10 item 1: the side of the box away from the character - the outer edge, its two sides, then up its
        body (rc13.11.9 NEAR_SPOTS) - not on our sprite; at most FOOT_SPOTS_N points."""
        dx, dy = p[0] - char[0], p[1] - char[1]
        n = math.hypot(dx, dy) or 1.0
        ux, uy = dx / n, dy / n
        vx, vy = -uy, ux
        pts = [(ux * 18, uy * 18), (ux * 32, uy * 32), (ux * 14 + vx * 16, uy * 14 + vy * 16),
               (ux * 14 - vx * 16, uy * 14 - vy * 16), (0, -18), (0, -34)]
        out = [(int(p[0] + a), int(p[1] + b)) for a, b in pts]
        return [q for q in out if not in_self(q, char) and not self.on_player(q)][:FOOT_SPOTS_N]

    def _near_spots(self, p):
        """rc13.11.9 A1 (155800 t 2.6 / 9.4 / 10.7: an orc 54-64 px away read ground on its box centre 3 times, then
        attack): a box within NEAR_GROUP_PX of us is hovered on the other HOVER_SPOTS too (not on our own body).
        -> (point, attack cursor hash) or None."""
        char = (getattr(self.ctx, "state", None) or {}).get("char")
        if char is None or math.hypot(p[0] - char[0], p[1] - char[1]) > NEAR_GROUP_PX:
            return None
        rect = self.ctx.rect()
        foot = math.hypot(p[0] - char[0], p[1] - char[1]) <= NEAR_FOOT_PX
        spots = self._foot_spots(p, char) if foot else [(int(p[0] + dx), int(p[1] + dy)) for dx, dy in NEAR_SPOTS]
        for q in spots:
            if in_self(q, char) or self.on_player(q):
                continue
            self.input.move(*rect.to_screen(*q))
            cursor = self._hash_after_hover()
            if self.ctx.cursors.is_attack(cursor):
                self._record_hover(q, cursor)
                return q, cursor
        return None

    def probe_living(self, points, rect):
        """Like probe, but reject attack-cursor hits whose ROI is static (corpse)."""
        for local_x, local_y in points:
            poll_escape(self.ctx)
            if not self.ctx.running:
                return None
            if self._is_corpse_blob((local_x, local_y)):
                continue
            screen_x, screen_y = rect.to_screen(local_x, local_y)
            self.input.move(screen_x, screen_y)
            cursor = self._hash_after_hover()
            self._record_hover((local_x, local_y), cursor)
            if not self.ctx.cursors.is_attack(cursor):
                self._note_miss((local_x, local_y))
                continue
            if not self.is_roi_moving(rect, (local_x, local_y)):
                continue
            return Target(local_x, local_y, screen_x, screen_y)
        return None

    def tank(self):
        """rc13.10: every sword fighter (knight, prince, an elf with a sword) guards the group (features/tank.py)."""
        kind = getattr(self.ctx.account, "weapon_kind", None)
        return (callable(kind) and kind() == "sword" and getattr(self.ctx, "character", None) is not None
                and not self.ranged())

    def group(self):
        """rc13.10: the crown + the party members on screen (client px)."""
        from . import tank
        return tank.group_points(self.leader_body(), getattr(self, "_team", []))

    def zone_lead(self):
        """rc13.11.29: the LeaderHome whose guard zone rules this sword fighter (melee pull on, a zone centre known -
        the crown on screen or read within leader.ZONE_HOLD_SEC), else None."""
        lead = getattr(self, "leader", None)
        tank = getattr(self, "tank", None)
        if (not callable(tank) or not tank() or not (self.scan.melee_pull or self.ctx.state.get("melee_guard"))
                or not hasattr(lead, "zone_center")
                or (getattr(self, "lure", None) is not None and self.lure.active)):
            return None
        return lead if lead.zone_center(self.ctx.rect().w) is not None else None

    def hitting_us(self, p, char):
        """rc13.11.29: a monster hitting us = our HP falling and it within NEAR_FIRST_PX of us."""
        if char is None or not self.ctx.state.get("hp_falling"):
            return False
        return math.hypot(p[0] - char[0], p[1] - char[1]) <= NEAR_FIRST_PX * self.ctx.rect().w / 1280.0

    def protect_key(self, lead, p, char, pts=()):
        """rc13.11.29 D: the NEXT lock of a guarding sword. rc13.11.34 A (232611: the bot walked past near boxes to a pack):
        (0) hitting us, (1) at the leader's or a member's feet, (2) the rest of the zone; in each the cheapest walk from
        us (walk_cost WITHOUT the pack bonus - pick_order uses it only between boxes within scan.near_tie_px)."""
        w = self.ctx.rect().w
        hit = LEADER_HIT_PX * w / 1280.0
        rank = (0 if self.hitting_us(p, char) else 1 if lead.on_leader(p, w)
                or any(math.hypot(p[0] - mx, p[1] - my) <= hit for mx, my in getattr(self, "_team", ())) else 2)
        return (rank, self.walk_cost(p, char))

    def walk_cost(self, p, char, pts=()):
        """rc13.11.33 (8): what reaching ``p`` costs, in px at 1280 - the ground distance from us (hypot(dx, dy x
        scan.iso_y_factor)) + scan.walk_wall_penalty steps when the minimap sees a fence on the way - CLUSTER_BONUS_STEPS
        when another box stands within scan.pull_cluster_px of it (the game walks there anyway; the next one is near)."""
        k = self.ctx.rect().w / 1280.0
        cost = math.hypot(p[0] - char[0], (p[1] - char[1]) * getattr(self.scan, "iso_y_factor", 2.0)) / k
        if getattr(self, "minimap", None) is not None and self.route(p)[0] == "blocked":
            cost += getattr(self.scan, "walk_wall_penalty", 0.0) * STEP_PX
        cl = getattr(self.scan, "pull_cluster_px", 0) * k
        if cl and any(q is not p and 0 < math.hypot(q[0] - p[0], q[1] - p[1]) <= cl for q in pts):
            cost -= CLUSTER_BONUS_STEPS * STEP_PX
        return cost

    def leader_body(self):
        """rc13.10: the leader's feet on screen (the crown sits over its HP bar), or None."""
        lead = getattr(self, "leader", None)
        return lead.body(self.ctx.rect().w) if lead is not None and hasattr(lead, "body") else None

    def pick_order(self, pts, char):
        """rc13.8: always nearest the character first. The rc13.6 "a standing bow takes the FARTHEST box in reach"
        rule is gone - 20261203_024358 picked 356 px with boxes at 183 / 235 / 296 px, 40 times out of 49.
        rc13.11.8 B2: by group (pick_group), nearest first in each."""
        if char is None:
            return list(pts)
        zl = getattr(self, "zone_lead", None)
        lead = zl() if callable(zl) else None
        if lead is not None:  # rc13.11.29 D: a guarding sword - the leader's threats first
            keyed = sorted(((self.protect_key(lead, p, char), p) for p in pts), key=lambda e: e[0])
            return self._tie_pack(keyed, pts)
        return sorted(pts, key=lambda p: (self.pick_group(p, char), math.hypot(p[0] - char[0], p[1] - char[1])))

    def _tie_pack(self, keyed, pts):
        """rc13.11.34 A1: [(key, p)] in order -> the points; among the first ones of the head's rank within
        scan.near_tie_px of its walk cost, the one with the most boxes within scan.pull_cluster_px goes first."""
        tie = getattr(self.scan, "near_tie_px", 30)
        cl = getattr(self.scan, "pull_cluster_px", 0) * self.ctx.rect().w / 1280.0
        if len(keyed) > 1 and cl and tie:
            (r0, c0), _p = keyed[0]
            head = [e for e in keyed if e[0][0] == r0 and e[0][1] <= c0 + tie]

            def pack(q):
                return sum(1 for o in pts if o is not q and 0 < math.hypot(o[0] - q[0], o[1] - q[1]) <= cl)
            best = max(head, key=lambda e: (pack(e[1]), -e[0][1]))
            if best is not keyed[0]:
                keyed.remove(best)
                keyed.insert(0, best)
        return [p for _k, p in keyed]

    def pick_trace(self, target, char, via):
        """rc13.11.34 A2: event target_pick {dist, nearest_dist, skipped: [{dist, why}]} - every box of the newest
        detection nearer than the pick and why it was passed over: self / wall_ban / member / the out_of_range sub
        reason / corpse / blocked / hover_miss (hovered: no attack cursor) / priority (a lower protect rank won) /
        tie (within near_tie_px: the pack bonus) / order (nearer, takeable, ranked later = picked_not_nearest)."""
        rec = self.ctx.recorder
        if rec is None or char is None or target is None:
            return
        t = target.local if hasattr(target, "local") else target
        d = math.hypot(t[0] - char[0], t[1] - char[1])
        others = [p for p in (self.last_monsters or ()) if math.hypot(p[0] - t[0], p[1] - t[1]) > LOCK_FOLLOW_RADIUS]
        zl = getattr(self, "zone_lead", None)
        lead = zl() if callable(zl) else None
        k_t = self.protect_key(lead, t, char) if lead is not None else None
        skipped = []
        for p in sorted(others, key=lambda q: math.hypot(q[0] - char[0], q[1] - char[1])):
            dp = math.hypot(p[0] - char[0], p[1] - char[1])
            if dp >= d:
                break
            why = self.skip_why(p, char)
            if why is None:
                if self._is_corpse_blob(p):
                    why = "corpse"
                elif self.is_blocked(p):
                    why = "blocked"
                elif self._recent_miss(p):
                    why = "hover_miss"
                elif k_t is not None:
                    k_p = self.protect_key(lead, p, char)
                    why = ("priority" if k_t[0] < k_p[0] else
                           "tie" if k_t[1] - k_p[1] <= getattr(self.scan, "near_tie_px", 30) else "order")
                else:
                    why = "priority" if self.pick_group(t, char) < self.pick_group(p, char) else "order"
            skipped.append({"dist": round(dp), "why": why})
        nearest = min((math.hypot(p[0] - char[0], p[1] - char[1]) for p in others), default=None)
        rec.event("target_pick", rule="near" if not skipped else "far", via=via, dist=round(d),
                  nearest_dist=round(min(d, nearest)) if nearest is not None else round(d), skipped=skipped[:8],
                  boxes=len(others) + 1, group=self.pick_group(t, char))

    def pick_group(self, p, char):
        """rc13.11.8 B2: 0 = next to us, 1 = coming at us, 2 = the rest. rc13.11.9 A4: 0.5 = a lock we left wounded."""
        d = math.hypot(p[0] - char[0], p[1] - char[1])
        if d <= NEAR_GROUP_PX:
            return 0
        wounded = getattr(self, "wounded_at", None)  # (test doubles copy pick_group alone)
        if callable(wounded) and wounded(p) is not None:
            return 0.5
        return 1 if self.approaching(p, char) else 2

    def wound(self, p, shot_s):
        """rc13.11.9 A4: a lock left alive after we shot it (switch / out_of_reach_drop) - taken again before far boxes
        while seen within WOUNDED_PX of where it was, for WOUNDED_SEC."""
        self.ctx.state["wounded"] = [w for w in self._wounded() if math.hypot(w[0][0] - p[0], w[0][1] - p[1])
                                     > WOUNDED_PX] + [((int(p[0]), int(p[1])), time.time(), round(shot_s, 1))]

    def _wounded(self):
        """The live entries; the expired ones count as abandoned_unkilled."""
        now, live = time.time(), []
        for w in self.ctx.state.get("wounded") or ():
            if now - w[1] < WOUNDED_SEC:
                live.append(w)
            elif self.ctx.recorder:
                self.ctx.recorder.count("abandoned_unkilled")
        self.ctx.state["wounded"] = live
        return live

    def wounded_at(self, p):
        live = self._wounded()
        best = min(range(len(live)), key=lambda i: math.hypot(live[i][0][0] - p[0], live[i][0][1] - p[1]),
                   default=None)
        return best if best is not None and math.hypot(live[best][0][0] - p[0],
                                                       live[best][0][1] - p[1]) <= WOUNDED_PX else None

    def take_wounded(self, p, char=None):
        """The pick ``p`` is a wounded lock: event resume_wounded, the entry goes."""
        i = self.wounded_at(p)
        if i is None:
            return
        live = self.ctx.state["wounded"]
        w = live.pop(i)
        if self.ctx.recorder:
            self.ctx.recorder.count("resume_wounded")
            self.ctx.recorder.event("resume_wounded", point=list(p), age_s=round(time.time() - w[1], 1), shot_s=w[2],
                                    dist=round(math.hypot(p[0] - char[0], p[1] - char[1])) if char else None)

    def note_snap(self, hits):
        """rc13.11.8 B2: keep the last 3 distinct detections (approaching)."""
        snaps = getattr(self, "_snaps", [])
        key = tuple(tuple(map(int, h)) for h in hits)
        if not snaps or snaps[-1] != key:
            self._snaps = (snaps + [key])[-3:]

    def approaching(self, p, char):
        """rc13.11.8 B2: ``p`` is nearer to us than its match in the previous detection by APPROACH_PX (and its match
        before that was not nearer still)."""
        snaps = getattr(self, "_snaps", [])

        def match(snap, q):
            best = min(snap, key=lambda h: math.hypot(h[0] - q[0], h[1] - q[1]), default=None)
            return best if best is not None and math.hypot(best[0] - q[0], best[1] - q[1]) <= APPROACH_MATCH_PX else None
        if len(snaps) < 2:
            return False
        d = lambda q: math.hypot(q[0] - char[0], q[1] - char[1])  # noqa: E731
        m1 = match(snaps[-2], p)
        return m1 is not None and d(m1) - d(p) >= APPROACH_PX

    def acquire(self, rect, char):
        """Motion scan, then hover until the attack cursor shows."""
        t0, start_t = time.perf_counter(), time.time()
        points, _ = self.candidates(rect, char)
        t1 = time.perf_counter()
        target = self.probe(points, rect)
        if target and self.ctx.recorder:
            self.pick_trace(target, char, "acquire")  # rc13.11.34 A2 (was: rank in the candidate list)
        probe_ms = 1000 * (time.perf_counter() - t1)
        timing = f"detect {1000 * (t1 - t0):.0f}ms probe {probe_ms:.0f}ms"
        if target:
            self.last_phase = {"detect_ms": round(1000 * (t1 - t0)), "probe_ms": round(probe_ms),
                               "frame_t": self._frame_t, "why": "acquire", "start_t": start_t, "end_t": time.time()}
            self.take_wounded(target.local, char)  # rc13.11.9 A4
        if self.ctx.recorder:
            self.ctx.recorder.timing("probe_ms", probe_ms)
        if target:
            self.miss_streak = 0
            self.log(f"target at {target.local} ({len(points)}/{self.last_scan_points} points, {timing})")
            return target
        # Every detection was already a recent miss: same as an unconfirmed scan.
        self.miss_streak = self.miss_streak + 1 if self.last_scan_points or self.last_skipped else 0
        if points:
            stored = ""
            if hasattr(self.ctx.cursors, "get"):
                stored = self.ctx.cursors.get("attack") or ""
            live = CursorProbe.current_hash()
            kind = "unknown"
            classify = getattr(self.ctx.cursors, "classify", None)
            if callable(classify):
                kind = classify(live) or "unknown"
            self.log(
                f"yolox {len(points)}/{self.last_scan_points} points, no attack cursor "
                f"(miss {self.miss_streak}/{self.scan.misses_before_wander}, {timing}, "
                f"map={self._hunt_map_key()} class={kind} {CursorProbe.debug_pair(stored)})"
            )
        else:
            self.log(f"yolox 0 new points (miss {self.miss_streak}, {timing}, map={self._hunt_map_key()})")
        return target

    def acquire_near(self, rect, char, radius=DEFENSE_RADIUS):
        """Near scan without living filter (legacy helper)."""
        points, _ = self.candidates(rect, char, max_r=radius)
        target = self.probe(points, rect)
        if target:
            self.log(f"near target at {target.local} (r<={radius})")
        return target

    def acquire_near_living(self, rect, char, radius=DEFENSE_RADIUS):
        """Near character: attack cursor + moving ROI."""
        points, _ = self.candidates(rect, char, max_r=radius)
        target = self.probe_living(points, rect)
        if target:
            self.log(f"near living at {target.local} (r<={radius})")
        return target

    def acquire_living(self, rect, char):
        """Full window: attack cursor + moving ROI, nearest first."""
        points, _ = self.candidates(rect, char)
        target = self.probe_living(points, rect)
        if target:
            self.log(f"living at {target.local} ({self.last_scan_points} points)")
        return target

    def retarget_after_death(self, rect, char):
        """Near living first, then full living, skipping the marked corpse blob."""
        if self._corpse is not None:
            near = self.find_alternate(rect, char, self._corpse)
            if near is not None:
                return near
            return self.acquire_living(rect, char)
        near = self.acquire_near_living(rect, char)
        if near is not None:
            return near
        return self.acquire_living(rect, char)

    def find_alternate(self, rect, char, current, radius=DEFENSE_RADIUS, exclude_r=EXCLUDE_CURRENT_RADIUS):
        """One-shot near living probe, optionally skipping the current corpse blob."""
        if current is None:
            return self.acquire_near_living(rect, char, radius=radius)

        points, _ = self.candidates(rect, char, max_r=radius)
        filtered = [
            p
            for p in points
            if math.hypot(p[0] - current[0], p[1] - current[1]) >= exclude_r
        ]
        target = self.probe_living(filtered, rect)
        if target:
            self.log(f"alternate living at {target.local} (skipping {current})")
        return target

    def reacquire_near(self, rect, char, anchor, radius=None):
        """Find the nameplate closest to a previous target position."""
        max_r = radius or play_max_radius(rect.w, rect.h, char[0], char[1])
        hints = self.nameplate_hints(rect, char, max_r)
        if not hints:
            return None
        hints.sort(key=lambda h: (h.x - anchor[0]) ** 2 + (h.y - anchor[1]) ** 2)
        best = hints[0]
        screen_x, screen_y = rect.to_screen(best.x, best.y)
        return Target(best.x, best.y, screen_x, screen_y)


def _range_why(self, local, char=None, keep=False):
    """Point the bot must not take as a target -> the rule's name (None when nothing limits it).

    PLAN 1.7b: the hunt range in steps is about WALKING, so it only limits a class that walks to its
    target. A caster / archer stands on the spot and shoots everything inside its real reach
    (``shot_reach``, measured from the CHARACTER): on a group hunt, waiting for a monster to come within N
    steps of the start would leave the puller out there alone. For a melee class the limit is N steps from
    the HUNT START, measured through the accumulated walk offset, so it needs no minimap.
    """
    char = char or self.char
    if (self.ctx.state.get("home_fight") and char is not None
            and math.hypot(local[0] - char[0], local[1] - char[1]) <= HOME_FIGHT_PX):
        return None  # rc12.4: stuck on the way home - what blocks it / hits us is fought wherever the crown is
    body = self.leader_body() if self.tank() else None
    zl = getattr(self, "zone_lead", None)  # test doubles borrow this method without zone_lead
    lead = zl() if callable(zl) else None
    if lead is not None:
        # rc13.11.29 (user: "the zone is a radius from the LEADER"): a monster whose feet stand within
        # scan.pull_zone_px of the leader's feet is walked to and fought to death; one hitting us is always fought
        # back (what follows us home from a trip); the rest is lured (session._tank_pull), never fought out there.
        # No keep margin: combat gives a lock that left the zone FLED_SEC before it lets go.
        if self.hitting_us(local, char) and not self.ctx.state.get("pull_trip"):
            return None  # rc13.11.30: never out on a lure trip - it follows us into the zone
        w, h = self.ctx.rect().w, self.ctx.rect().h
        from .pull_trip import crown_kept
        if lead.in_guard(local, w):
            # rc13.11.32 (user: "every monster in the leader's zone is fought, shared with nobody"): no half split, no
            # crown_kept - standing at a monster within the zone of the leader keeps the leader within the zone of us
            return None
        band = hasattr(lead, "in_band") and lead.in_band(local, w, getattr(self.scan, "pull_min_gap_px", 0))
        # a lock is kept in the band only when it was TAKEN there (a zone lock that runs out = fled on time, e2e w2)
        if not (band and ((keep and getattr(self, "band_lock", False))
                          or (not keep and hasattr(self, "band_open") and self.band_open()))):
            return "zone"
        if not keep and hasattr(self, "_band_pts"):
            self._band_pts.append(tuple(local))  # rc13.11.31: band_wait_sec idle - fought like the zone
        if char is not None and lead.point is not None and not crown_kept(lead.point, local, char, w, h):
            return "crown"  # the band only: a fight there must not take the crown off our screen
        return None
    if standing(self) and not self.ranged():
        # rc13.11.23: a sword standing by the leader hits only what stands next to it / comes to it - never a step
        return None if self.in_hand_reach(local, char, keep=keep) else "hand_reach"
    if (self.tank() and (body is not None or not self.scan.move_range)
            and not (self.lure is not None and self.lure.active)):
        # rc13.10 (004836: 310 skips of boxes 139-293 px with a learned 91 px reach): a sword fighter picks
        # anything within scan.tank_guard_steps of the group centre (the leader on screen; with move_range 0
        # and no crown: us) and walks to it. A move_range without a crown keeps the rules below.
        from . import tank
        mid = tank.center(body, getattr(self, "_team", [])) or char
        if mid is None:
            return None
        guard = self.scan.tank_guard_steps * (REACH_KEEP if keep else 1)
        return "guard" if tank.steps(local, mid, self.ctx.rect().w) > guard else None
    if ((self.reach_melee() or (getattr(self.ctx, "character", None) is not None and self.attack_steps() > 1))
            and not (self.lure is not None and self.lure.active) and self.in_hand_reach(local, char, keep=keep)):
        # rc13.2: hit from where we stand - move_range / search_range only limit a walk to it (rc13.10: a bow
        # too - search_range 20 = 400 px would cut a 487 px measured reach)
        return None
    if self.scan.search_range and char is not None and math.hypot(local[0] - char[0], local[1] - char[1]) > (
            reach_px(self.scan.search_range, self.ctx.rect().w)):
        return "search_range"  # Giai đoạn A: search_range = a circle of steps around the character (as attack_range)
    if self.in_place():
        if not self.has_spell():  # no spell: only the hand reaches (0.44 no_spell every beat otherwise)
            return None if self.in_hand_reach(local, char, keep=keep) else "hand_reach"
        # PLAN 1.9: in reach of the spells OR of the hand attack (a bow reaches farther than a spell's 350 px)
        return ("shot_reach" if char is not None and math.hypot(local[0] - char[0], local[1] - char[1])
                > self.shot_reach() and not self.in_hand_reach(local, char, keep=keep) else None)
    steps = self.scan.move_range
    lure = self.lure.range_steps() if self.lure is not None else None
    if lure:  # PLAN 0.50: guard_steps around the start, lure_steps out on a trip
        steps = lure
        if self.lure.active and char is not None and math.hypot(
                local[0] - char[0], local[1] - char[1]) <= FOLLOW_PX:
            return "lure_follow"  # one we already gathered: it follows, it gets no more hits
    if self.scan.roam and not lure:
        return None  # the old free hunt: no limit
    if not steps:
        return None if self.in_hand_reach(local, char, keep=keep) else "hand_reach"  # Giai đoạn A: move_range 0 = never walk to a target
    if not lure and char is not None and math.hypot(local[0] - char[0], local[1] - char[1]) <= NEAR_FIRST_PX:
        return None  # rc13.5: next to us = coming into the group, always fought
    away = self.from_home(local, char)
    if self.guard_zone():
        # rc13.5 (034542: 44 % of the time fighting, every wait had 1.7-6.2 boxes 144-190 px off, all dropped by
        # "move_range 8 from leader" = 160 px): the guard zone is scan.guard_px SCREEN px around the leader
        return "guard_px" if away is not None and away > self.guard_px() else None
    return "move_range" if away is not None and away > steps * self.step_px() else None

"""Move on when the whole screen holds no monster.

PLAN 0.27 (first orc hunt: 560 wanders round 4 fixed points, 209/654 frames without a monster): with the game
minimap on, every walk is scored over the eight directions in "world" minimap coordinates (vision.minimap
odometry):
  heat     monsters seen there in the last minutes (each YOLOX box of every scan is remembered)
  frontier the walk lands where the character has not been recently
  inner    toward the middle of the walkable area on the minimap (into the hunting ground, not to its edge)
  blocked  the straight walk crosses a fence / tree on the minimap  -> skipped
  radius   beyond MAX_RADIUS_MM from where the hunt started        -> penalised (PLAN 1.2 will make it a setting)
Without the minimap (turned off in game, PLAN 0.32: all 849 frames of 092741) one direction is held for
DWELL_SEC, toward the last target first; it changes when the picture stops changing for BLOCK_SEC (the walk is
blocked) and then takes the direction blocked longest ago. v14 rotated at every walk (~0.3 s apart), which only
turned the character on the spot. Each walk logs the chosen direction and why (field log + events.jsonl).
After the walk click the session returns to the mouse scan at once — short walks, then a new scan.
PLAN 0.39 (233615: 138 direction changes in 358 walks, 10.7/min, up and down over the same ground): a direction
picked on the minimap is kept for a random HOLD_MIN..HOLD_MAX s while its straight walk stays clear (the clicks
follow one line), and a walk that ends where the character was RETURN_MIN..RETURN_SEC s ago scores W_BACK less.
Each click lands a few px off the line and the pause after it varies, like a hand.
"""
import math
import random
import time

import cv2

from ..vision import minimap, party_bars
from ..vision.drift import drift_steps
from ..vision.geometry import WALK_DIRECTIONS, direction_index, walk_point
from ..vision.motion_watch import roi_motion_score
from .base import Feature
from .home_walk import Unstick
from .leader import ARRIVE_STEPS, LEAVE_STEPS
from .targeting import MELEE_DIST, MEMBER_DY, MEMBER_PX

CLICK_SETTLE = 0.05
DIRECTION_STEP = 2
# Empty-screen walks spent heading toward the last target before rotating.
PURSUE_CLICKS = 3
NAMES = ("E", "SE", "S", "SW", "W", "NW", "N", "NE")
HEAT_TTL = 180.0  # s a seen monster counts
HEAT_HALF = 60.0  # s: weight halves every ...
VISIT_TTL = 120.0  # s a visited spot counts as explored
VISIT_R = 6.0  # minimap px around a visited spot
LOOK = (8, 16, 24)  # minimap px sampled along a direction for frontier
MAX_RADIUS_MM = 120  # ~1200 client px from the start position (PLAN 1.2: scan.move_range when set)
# PLAN 0.44: 20261127_101929_hunt walked "home" 113 times, alternating N and S, while the odometry reading of
# the distance to the start wandered between 3.3 and 7 steps - that was noise, not the character moving. So a
# dead zone of 2 walk clicks before the first step home, and then keep going until nearly home (hysteresis).
GO_HOME_START = LEAVE_STEPS  # 4 steps (2 walk clicks)
GO_HOME_STOP = ARRIVE_STEPS  # rc11.1: 2.5 - one click is 2 steps, a stop at 1 overshot back and forth
WALK_PX = 160  # client px of one walk click
# rc12.5 (mG1RN30H/20261130_021013: 160 px clicks E/W/E/W at 3.5 steps for 15 s): a home click goes exactly as
# far as home is, HOME_STOP_STEPS short of it (never on the leader's sprite), at most HOME_MAX_STEPS.
HOME_MAX_STEPS = 8
HOME_STOP_STEPS = 1.0
# rc13.10: home_mode leader with the crown unseen - never an anchor walk past this many steps (stand, read the crown)
ANCHOR_LEADER_MAX_STEPS = 5
# rc12.5: move_range 0 = stand on the spot of Start; off it by ANCHOR_STEPS on ANCHOR_READS idle reads in a row
# (minimap odometry) = one short click right onto that spot.
# rc12.6 (mSKCU724/20261130_093335: 49 anchor clicks; t=175-183 ten 1-step SW clicks onto our own sprite, pos
# unchanged; t=192-205 N/S/N/S): the minimap AND the ground (this frame vs the one taken on the spot) must both say
# ANCHOR_STEPS off; a click goes at least ANCHOR_MIN_PX; at most ANCHOR_CLICKS clicks per try, a click opposite to
# the one before ends the try; ANCHOR_FAILS tries in a row that did not get back = the spot here is the new anchor.
ANCHOR_STEPS = 1.5
ANCHOR_READS = 2
ANCHOR_MIN_PX = 60
ANCHOR_CLICKS = 2
ANCHOR_FAILS = 3
ANCHOR_RETRY_SEC = 10.0  # a failed try waits this long before the next one
HOME_CLICK_SEC = 0.7  # 3.0-L v2: m6TSP63T/r232626 clicked home every ~0.2 s, each counted 2 steps never walked
# rc13.3 (elf m6TSP63T/20261201_214113: 57 go_home walks right after fights, one leaving an orc archer next to us):
# a standing class walks home only after HOME_QUIET_SEC with no fight and no monster in reach, and only on a
# minimap position (the offset read 19 steps while the elf stood still) - else event home_skip (one per
# HOME_SKIP_LOG_SEC).
HOME_QUIET_SEC = 5.0
HOME_SKIP_LOG_SEC = 10.0
W_HEAT, W_FRONTIER, W_INNER, W_OUT = 1.5, 1.0, 0.6, 2.0
# PLAN 0.32, no minimap: hold one direction this long, call it blocked when the screen changed less than
# BLOCK_MOTION (mean gray difference of a 64x48 thumbnail) over the last BLOCK_SEC, and avoid a blocked
# direction for BLOCK_TTL. On the 092741 night frames standing still scores < 1 and walking > 1.
DWELL_SEC = 4.0  # shortest hold without the minimap (random up to HOLD_MAX)
BLOCK_SEC = 2.5
BLOCK_MOTION = 1.0
BLOCK_TTL = 30.0
SHOT_SIZE = (64, 48)
SHOT_KEEP = 0.8  # drop the bottom fifth (chat lines change on their own)
HOLD_MIN, HOLD_MAX = 4.0, 8.0  # PLAN 0.39: s one walk direction is kept
RETURN_MIN, RETURN_SEC = 8.0, 90.0  # PLAN 0.39: ground left this long ago is not walked back to
W_BACK = 2.0
JITTER_PX = 10
SETTLE_MAX = 0.15


def score_directions(pos, now, heat, visited, inner, clear, start, walk_mm, max_r=MAX_RADIUS_MM):
    """[(score, idx, parts)] best first. Pure so tests can drive it.

    pos: character world position; heat: [(x, y, t)] monsters; visited: [(x, y, t)]; inner: unit vector or None;
    clear(idx) -> straight walk free on the minimap; start: world start or None; walk_mm: walk length."""
    out = []
    for idx, (dx, dy) in enumerate(WALK_DIRECTIONS):
        n = math.hypot(dx, dy)
        ux, uy = dx / n, dy / n
        h = 0.0
        for x, y, t in heat:
            vx, vy = x - pos[0], y - pos[1]
            d = math.hypot(vx, vy)
            if d < 1:
                continue
            cos = (vx * ux + vy * uy) / d
            if cos > 0.3:
                h += cos * 0.5 ** ((now - t) / HEAT_HALF) / (1 + d / 30)
        fresh = 0
        for k in LOOK:
            px, py = pos[0] + ux * k, pos[1] + uy * k
            fresh += not any(math.hypot(px - x, py - y) < VISIT_R for x, y, _t in visited)
        frontier = fresh / len(LOOK)
        inward = (ux * inner[0] + uy * inner[1]) if inner else 0.0
        end = (pos[0] + ux * walk_mm, pos[1] + uy * walk_mm)
        out_r = start is not None and math.hypot(end[0] - start[0], end[1] - start[1]) > max_r
        back = any(RETURN_MIN <= now - t <= RETURN_SEC and math.hypot(end[0] - x, end[1] - y) < 2 * VISIT_R
                   for x, y, t in visited)
        ok = clear(idx)
        score = (W_HEAT * min(h, 2.0) + W_FRONTIER * frontier + W_INNER * inward - W_OUT * out_r - W_BACK * back
                 - 10 * (not ok))
        out.append((score, idx, {"heat": round(h, 2), "new": round(frontier, 2), "in": round(float(inward), 2),
                                 "out": out_r, "back": back, "clear": ok}))
    out.sort(key=lambda o: -o[0])
    return out


class ExplorationFeature(Feature):
    key = "exploration"

    def __init__(self, ctx, health=None, targeting=None):
        super().__init__(ctx)
        self.health = health
        self.targeting = targeting
        self.on_start()

    def on_start(self):
        self._direction = 0
        self._hunt_dir = None
        self._pursue_left = 0
        self._dir_until = 0.0
        self._blocked = {}  # direction index -> when the walk there was last blocked
        self._shot = None  # thumbnail taken when the current direction was chosen
        self._shot_t = 0.0
        self._heat = []  # (x, y, t) world minimap px
        self._visited = []
        self._start = None
        self._epoch = None
        self._keep = None  # (direction index, until) of the minimap walk being held (PLAN 0.39)
        self._homing = False  # PLAN 0.44: walking back to the start, until nearly there
        self._anchor_n = 0  # rc12.5: idle reads in a row off the Start spot (move_range 0)
        self._anchor_said = False  # rc13.10: anchor_skip said once a hunt
        # rc12.6: ground picture taken on the spot, clicks / last direction of this try, failed tries, retry time
        self._spot_frame, self._anchor_clicks, self._anchor_dir, self._anchor_fails = None, 0, None, 0
        self._anchor_wait = 0.0
        self._home_t = None  # 3.0-L v2: last homing click (one per HOME_CLICK_SEC, never stacked)
        self._reach_t = 0.0  # rc13.3: last time a monster stood in reach (monotonic)
        self._skip_t = float("-inf")  # rc13.3: last home_skip event
        self.unstick = Unstick()  # rc12.4: a melee walk home that does not get on (session._walk_home)

    def on_stop(self):
        self.on_start()

    def remember_hunt(self, char, target_xy):
        """Face the next empty-screen walks toward this target."""
        idx = direction_index(target_xy[0] - char[0], target_xy[1] - char[1])
        if idx is None:
            return
        self._hunt_dir = idx
        self._pursue_left = PURSUE_CLICKS

    def observe(self):
        """After each scan: remember where the character is and every box it saw (world coordinates)."""
        tg = self.targeting
        if tg is None or tg.odo.pos is None:
            return
        if self._epoch != tg.odo.epoch:  # minimap was off: old coordinates mean nothing now
            self._heat, self._visited, self._start, self._epoch = [], [], None, tg.odo.epoch
            self._spot_frame = None
        now = tg.clock()
        pos = tg.odo.pos
        if self._start is None:
            self._start = pos
        self.ctx.state["home"] = self._start  # PLAN 1.2: the hunt range is measured from here
        self._visited = [v for v in self._visited if now - v[2] < VISIT_TTL]
        if not self._visited or math.hypot(pos[0] - self._visited[-1][0], pos[1] - self._visited[-1][1]) >= 2:
            self._visited.append((pos[0], pos[1], now))
        self._heat = [h for h in self._heat if now - h[2] < HEAT_TTL]
        for p in tg.last_monsters:
            w = tg.world(p)
            if w is not None:
                self._heat.append((w[0], w[1], now))

    def _now(self):
        tg = self.targeting
        return tg.clock() if tg is not None else time.time()

    def _thumb(self, rect):
        """Small gray picture of the play area, or None when the grab fails."""
        try:
            frame = self.ctx.grabber.grab_bgr(rect)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            return cv2.resize(gray[:int(gray.shape[0] * SHOT_KEEP)], SHOT_SIZE, interpolation=cv2.INTER_AREA)
        except Exception:
            return None

    def _blind_dir(self, rect):
        """(direction index, why) without the minimap: hold one direction, turn when blocked (PLAN 0.32)."""
        now = self._now()
        shot = self._thumb(rect)
        blocked = (self._shot is not None and shot is not None and now - self._shot_t >= BLOCK_SEC
                   and roi_motion_score(self._shot, shot) < BLOCK_MOTION)
        if not blocked and now < self._dir_until:
            return self._direction, "hold"
        if blocked:
            self._blocked[self._direction] = now
        if self._pursue_left > 0 and self._hunt_dir is not None and not blocked:
            # Monsters were last seen that way: walk there first (PURSUE_CLICKS walks of DWELL_SEC).
            self._pursue_left -= 1
            idx, why = self._hunt_dir, "pursue"
        else:
            free = [i for i in range(8) if now - self._blocked.get(i, -BLOCK_TTL) >= BLOCK_TTL]
            order = [(self._direction + DIRECTION_STEP + k) % 8 for k in range(8)]
            idx = next((i for i in order if i in free), min(order, key=lambda i: self._blocked.get(i, 0.0)))
            why = "turn" if blocked else "rotate"
        self._direction, self._dir_until = idx, now + random.uniform(DWELL_SEC, HOLD_MAX)
        self._shot, self._shot_t = shot, now
        return idx, why

    def _smart(self, rect, char):
        """(walk point, reason) from the minimap scores, or None without the minimap."""
        tg = self.targeting
        mm = tg.minimap if tg is not None else None
        if mm is None or tg.odo.pos is None:
            return None
        walk_px = WALK_PX
        walk_mm = walk_px / mm.scale

        def clear(idx):
            p = walk_point(char[0], char[1], rect.w, rect.h, idx, walk_px)
            return mm.clear_to(char, p)

        now = tg.clock()
        if self._keep is not None and now < self._keep[1] and clear(self._keep[0]):
            idx = self._keep[0]
            return (walk_point(char[0], char[1], rect.w, rect.h, idx, walk_px), NAMES[idx], "minimap_keep",
                    f"{NAMES[idx]} kept {self._keep[1] - now:.1f}s more")
        ranked = score_directions(tg.odo.pos, now, self._heat, self._visited, mm.inner_vector(), clear,
                                  self._start, walk_mm, tg.range_mm() or MAX_RADIUS_MM)
        score, idx, parts = ranked[0]
        if not parts["clear"]:
            # Every straight walk hits something: take the minimap way toward the best-scored direction.
            p = walk_point(char[0], char[1], rect.w, rect.h, idx, walk_px)
            kind, waypoint = mm.route(char, p)
            if kind != "detour":
                return None
            self._keep = None
            return waypoint, NAMES[idx], "minimap_gap", f"{NAMES[idx]} via gap {parts}"
        self._keep = (idx, now + random.uniform(HOLD_MIN, HOLD_MAX))
        return (walk_point(char[0], char[1], rect.w, rect.h, idx, walk_px), NAMES[idx], "minimap",
                f"{NAMES[idx]} score={score:.2f} {parts}")

    def home_ok(self, away):
        """rc13.3: may a standing class walk home now? Only after HOME_QUIET_SEC with no fight and no monster in
        reach, on a minimap position (else event home_skip)."""
        now = time.monotonic()
        if self._monster_in_reach():
            self._reach_t = now
        if now - max(self._reach_t, self.ctx.state.get("fight_end_t", 0.0)) < HOME_QUIET_SEC:
            return False
        if not self._home_seen():
            self._home_skip("no_minimap", away, now)
            return False
        return True

    def _home_seen(self):
        """rc13.3: home is SEEN, not dead-reckoned: a minimap position, or the leader's crown read right now."""
        tg = self.targeting
        if getattr(tg, "minimap", None) is not None and getattr(getattr(tg, "odo", None), "pos", None) is not None:
            return True
        leader = getattr(tg, "leader", None)
        return leader is not None and bool(leader.active()) and getattr(leader, "vec", None) is not None

    def _home_skip(self, why, away, now):
        if now - self._skip_t < HOME_SKIP_LOG_SEC:
            return
        self._skip_t = now
        self.log(f"home_skip ({why}): {away:.1f} steps off, not walking")
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.event("home_skip", why=why, home_dist=round(away, 1))
            rec.count("home_skip")

    def _monster_in_reach(self):
        """PLAN 0.44: a monster of the last detection close enough to shoot / hit from where we stand."""
        tg = self.targeting
        if tg is None or tg.char is None:
            return False
        if tg.ranged() and not tg.has_spell():
            return any(tg.in_hand_reach(p) for p in (tg.last_monsters or ()))
        reach = tg.shot_reach() if tg.ranged() else MELEE_DIST
        return any(math.hypot(x - tg.char[0], y - tg.char[1]) <= reach for x, y in (tg.last_monsters or ()))

    def home_dir(self):
        """Direction index of the way home (the walk offset), None when there."""
        ox, oy = self.ctx.offset()
        return direction_index(-ox, -oy)

    def _home_walk(self, rect, char):
        """PLAN 1.7: one walk click back toward the hunt start, using the accumulated offset (no minimap).

        The start is at ``char - offset`` on screen, so walking home means walking along -offset.
        """
        ox, oy = self.ctx.offset()
        idx = direction_index(-ox, -oy)
        if idx is None:
            return None
        self._keep = None
        step = self.ctx.step_px(rect)
        d = math.hypot(ox, oy)
        px = min(max(d - HOME_STOP_STEPS * step, step), HOME_MAX_STEPS * step)  # rc12.5: as far as home is
        point = self._off_members(rect, char, (char[0] - ox * px / d, char[1] - oy * px / d))
        # rc13.8: with a crown in sight "home" is the leader, and the line must say so (024358 read
        # "back to the start" for 664 s while the offset came from the leader's crown)
        lead = getattr(self.targeting, "leader", None)
        home = "to the leader" if lead is not None and lead.active() else "back to the start"
        return (_clamp(rect, *point), NAMES[idx], "go_home",
                f"{NAMES[idx]} {home} ({d / step:.1f} steps, click {px / step:.1f})")

    def _off_members(self, rect, char, point):
        """rc13.2: a home click never lands on a party member (the leader stands on the crown): pushed out to
        MEMBER_PX from any member's body. Reads the frame session._walk_home took for the crown (no extra grab)."""
        frame = self.ctx.state.pop("home_frame", None)
        if frame is None:
            return point
        try:
            team = party_bars.members(frame, char)
        except Exception:
            return point
        x, y = point
        for mx, my in ((mx, my + MEMBER_DY) for mx, my in team):  # the member's body, not its bar anchor
            d = math.hypot(x - mx, y - my)
            if d < MEMBER_PX:
                ux, uy = (x - mx, y - my) if d else (char[0] - mx, char[1] - my)
                n = math.hypot(ux, uy) or 1.0
                x, y = mx + ux / n * MEMBER_PX, my + uy / n * MEMBER_PX
        return x, y

    def walk_home(self, rect, char, idx=None):
        """PLAN 1.11: one walk click back toward the hunt start, whatever stands around.

        ``wander`` refuses to walk home while a monster is in reach, which is right while hunting but left the
        elf of 20261128_142729 ~69 steps out with 0 go_home: after a fight the way back comes first.
        rc12.4: ``idx`` = walk this direction instead (home_walk.Unstick: a turn round an obstacle / a step back).
        """
        home = self._home_walk(rect, char)
        if home is not None and idx is not None and idx != self.home_dir():
            home = (walk_point(char[0], char[1], rect.w, rect.h, idx, WALK_PX), NAMES[idx], "go_home_detour",
                    f"{NAMES[idx]} round the way home ({home[1]} blocked)")
        if home is None:
            self.ctx.sleep(CLICK_SETTLE)
            return False
        self._walk_click(rect, char, *home)
        return True

    def anchor_vec(self):
        """rc12.5: client px from the character to the spot of Start (minimap odometry), or None."""
        tg = self.targeting
        if tg is None or tg.odo.pos is None or self._start is None or self._epoch != tg.odo.epoch:
            return None
        k = minimap.SCALE * self.ctx.rect().w / minimap.BASE_W
        return (self._start[0] - tg.odo.pos[0]) * k, (self._start[1] - tg.odo.pos[1]) * k

    def _anchor(self, rect, char):
        """rc12.5: move_range 0, nothing to fight: off the Start spot = a short click right back onto it.

        rc12.6: off = the minimap odometry AND the ground (vision/drift: this frame vs the one taken on the spot)
        both >= ANCHOR_STEPS on ANCHOR_READS reads; the click goes the odometry's way, at least ANCHOR_MIN_PX
        (shorter lands on our own sprite), at most HOME_MAX_STEPS; ANCHOR_CLICKS per try, a click opposite to the
        last one ends the try; ANCHOR_FAILS failed tries = the spot here becomes the anchor."""
        vec = self.anchor_vec()
        if vec is None:
            return False
        lead = getattr(self.targeting, "leader", None)
        if lead is not None and lead.wanted():
            if lead.active() and not self.ctx.state.get("leader_lost"):
                return False  # rc13.10: home is the leader (session._leader_return), not the spot of Start
            away = math.hypot(*vec) / self.ctx.step_px(rect)
            if away > ANCHOR_LEADER_MAX_STEPS:
                # rc13.10 (004836: 14-step anchor walks with the crown never read): stand and look for the crown
                if not self._anchor_said:
                    self._anchor_said = True
                    rec = getattr(self.ctx, "recorder", None)
                    if rec:
                        rec.event("anchor_skip", away=round(away, 1), why="leader_unseen")
                return False
        kind = getattr(self.ctx.account, "weapon_kind", None)
        if callable(kind) and kind() == "bow" and math.hypot(*vec) <= self.targeting.reach_in_use(rect):
            return False  # rc13.11.15: a bow still shoots from here what it could from the spot - it stands
        frame = self._grab(rect)
        if self._spot_frame is None:
            self._spot_frame = frame  # the first idle read: we stand on the spot of Start
        step = self.ctx.step_px(rect)
        away = math.hypot(*vec) / step
        ground = drift_steps(self._spot_frame, frame) if frame is not None and self._spot_frame is not None else None
        if ground is None:
            self._anchor_n = 0
            return False  # the pictures do not match: no second opinion, no click
        if min(away, ground) < ANCHOR_STEPS:
            self._anchor_n = 0
            if away < ANCHOR_STEPS and ground < ANCHOR_STEPS:  # back on the spot: the try worked
                self._anchor_clicks, self._anchor_dir, self._anchor_fails = 0, None, 0
            return False
        self._anchor_n += 1
        now = time.monotonic()
        if (self._anchor_n < ANCHOR_READS or now < self._anchor_wait
                or (self._home_t is not None and now - self._home_t < HOME_CLICK_SEC)):
            return False
        idx = direction_index(*vec)
        if self._anchor_clicks >= ANCHOR_CLICKS or (self._anchor_dir is not None and idx == (self._anchor_dir + 4) % 8):
            return self._anchor_failed(rect, frame, away, ground, now)
        self._home_t, self._anchor_n = now, 0
        self._anchor_clicks, self._anchor_dir = self._anchor_clicks + 1, idx
        n = math.hypot(*vec)
        k = min(max(n, ANCHOR_MIN_PX), HOME_MAX_STEPS * step) / n
        point = _clamp(rect, char[0] + vec[0] * k, char[1] + vec[1] * k)
        self._walk_click(rect, char, point, NAMES[idx], "anchor",
                         f"{away:.1f} steps off the Start spot (ground {ground:.1f})", jitter=False, away=away)
        return True

    def _anchor_failed(self, rect, frame, away, ground, now):
        """rc12.6: a try did not get back. ANCHOR_FAILS in a row = stand here: this spot is the anchor now."""
        self._anchor_fails += 1
        self._anchor_clicks, self._anchor_dir, self._anchor_wait = 0, None, now + ANCHOR_RETRY_SEC
        reset = self._anchor_fails >= ANCHOR_FAILS
        if reset:
            self._start, self._spot_frame, self._anchor_fails = self.targeting.odo.pos, frame, 0
            self.ctx.state["home"] = self._start
        self.log(f"anchor: still {away:.1f} steps off (ground {ground:.1f}) - "
                 + ("the spot here is the new anchor" if reset else f"next try in {ANCHOR_RETRY_SEC:.0f} s"))
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            rec.event("anchor_reset" if reset else "anchor_fail", away=round(away, 1), ground=round(ground, 1))
        return False

    def _grab(self, rect):
        try:
            return self.ctx.grabber.grab_bgr(rect)
        except Exception:
            return None

    def wander(self, rect, char):
        """Click a nearby walk point, then return so the loop can scan at once."""
        tg = self.targeting
        from .leader import standing  # exploration -> targeting -> leader: import at use
        if standing(tg):
            # rc13.11.23 (022942: 30 go_home / go_home_detour clicks within move_range of a standing leader): a follower
            # stands by the leader - no wander, no anchor, no walk home; session._leader_return follows it
            self._homing = False
            self.ctx.sleep(CLICK_SETTLE)
            return
        scan = self.ctx.account.scan
        steps = scan.move_range
        away = tg.steps_from_home() if tg is not None else None
        if not scan.roam and not steps:
            # Giai đoạn A: move_range 0 = never a step - no wander; keep scanning where we stand.
            # rc12.5: but pushed / walked off the spot of Start = one short click back onto it
            self._homing = False
            self._anchor(rect, char)
            self.ctx.sleep(CLICK_SETTLE)
            return
        if not scan.roam:
            # PLAN 1.7: a hunt with a range never wanders - it only walks back to the start. A stand-still
            # class simply keeps scanning for monsters that come to it.
            # PLAN 0.44: never a step home while a monster stands in reach - fight it first; and the walk
            # home only starts past GO_HOME_START steps (odometry / click noise alone read 3-7 steps).
            # A monster in reach comes first - but a melee class walking back from a pull must keep going,
            # or the monster it just pulled would hold it in the field forever (PLAN 1.7).
            ranged = self.targeting is not None and self.targeting.ranged()
            if away is None or self.ctx.state.get("leader_lost"):
                self._homing = False  # rc11: the crown gone > 3 s = stand, never walk by counted clicks
            elif self._homing:
                self._homing = away > GO_HOME_STOP
            else:
                self._homing = away > GO_HOME_START
            if self._homing and ranged and not self.home_ok(away):
                self._homing = False
            if not self._homing:
                self.ctx.sleep(CLICK_SETTLE)
                return
            now = time.monotonic()
            if self._home_t is not None and now - self._home_t < HOME_CLICK_SEC:
                self.ctx.sleep(CLICK_SETTLE)  # the last click is still being walked: scan meanwhile
                return
            home = self._home_walk(rect, char)
            if home is None:
                self.ctx.sleep(CLICK_SETTLE)  # "stay put" never wanders blindly, not even to get home
                return
            self._home_t = now
        else:
            home = None  # scan.roam: the old free hunt - wander
        smart = None if home is not None else self._smart(rect, char)
        if home is not None:
            (wx, wy), name, why, reason = home
        elif smart is not None:
            (wx, wy), name, why, reason = smart
        else:
            dir_idx, why = self._blind_dir(rect)
            wx, wy = walk_point(char[0], char[1], rect.w, rect.h, dir_idx)
            name = NAMES[dir_idx]
            reason = f"{name} {why} (no minimap, {DWELL_SEC:.0f}s per direction)"
        self._walk_click(rect, char, (wx, wy), name, why, reason)

    def _walk_click(self, rect, char, point, name, why, reason, jitter=True, away=None):
        """Jitter the point, keep it on this side of a fence, click it and remember the way back.
        ``away``: steps from home to log (rc12.6: the anchor gives its own odometry, one source for both)."""
        wx, wy = point
        if away is None:
            away = self.targeting.steps_from_home() if self.targeting is not None else None
        # PLAN 0.39: a few px off the line, never across a fence the straight point avoided
        jx, jy = wx + random.randint(-JITTER_PX, JITTER_PX), wy + random.randint(-JITTER_PX, JITTER_PX)
        mm = self.targeting.minimap if self.targeting is not None else None
        if jitter and (mm is None or why == "minimap_gap" or mm.clear_to(char, (jx, jy))):
            wx, wy = jx, jy
        self.log(f"nothing found, moving to ({wx}, {wy}): {reason}")
        rec = getattr(self.ctx, "recorder", None)
        if rec:
            tg = self.targeting
            pos = tg.odo.pos if tg is not None and tg.minimap is not None else None
            rec.event("wander", to=[wx, wy], dir=name, why=why, reason=reason,
                      pos=[round(pos[0], 1), round(pos[1], 1)] if pos is not None else None,
                      home_dist=round(away, 1) if away is not None else None)  # PLAN 1.2, steps
        self.input.click_at(*rect.to_screen(wx, wy))
        self.ctx.note_walk(char, (wx, wy), rect,  # PLAN 1.7: remember the way back to the start
                           reason={"go_home": "home", "go_home_detour": "detour", "anchor": "anchor"}.get(why, "wander"))
        self.ctx.sleep(random.uniform(CLICK_SETTLE, SETTLE_MAX))


def _clamp(rect, x, y):
    """A click point kept on the play area (as geometry.walk_point)."""
    return max(80, min(rect.w - 80, int(round(x)))), max(80, min(rect.h - 230, int(round(y))))
